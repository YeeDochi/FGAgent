"""CampaignEnv: Multi-stage FGO Story Campaign RL Environment for Trismegistus v2.

Simulates an account progressing through a sequence of story battles (early -> mid -> late/boss),
making growth, farming, Rank Up, and summon decisions using Sheba (`models/deck_net.onnx`) as a
fast battle surrogate.

Two backends are supported:
  - `mode="fast"`: Analytical Sheba-calibrated surrogate (~10,000 steps/sec on CPU) for large-scale
    MaskablePPO training.
  - `mode="sheba"`: Live `models/deck_net.onnx` + `DeckEncoder` + real `data/story_quests/` battles +
    real `data/servant_rankup_mats.json` Rank Up data for real-surrogate fine-tuning & offline benchmarking.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np
from gymnasium import spaces

from trismegistus.trismegistus_v2 import (
    ACTION_FARM_EMBER,
    ACTION_FARM_MAT,
    ACTION_FARM_QP,
    ACTION_FIGHT,
    ACTION_LEVEL_BASE,
    ACTION_RANKUP_BASE,
    ACTION_SKILL_BASE,
    ACTION_SUMMON_FP,
    ACTION_SUMMON_SQ,
    CANDIDATE_SLOTS,
    FP_SUMMON_COST,
    MEANINGFUL_GAIN_THRESHOLD,
    NUM_ACTIONS_V2,
    OBS_DIM_V2,
    RANKUP_AP_COST,
    SQ_SUMMON_COST,
    CandidateStateV2,
    GrowthStateV2,
    encode_growth_state_v2,
)

ROOT = Path(__file__).resolve().parent.parent
RANKUP_MATS_PATH = ROOT / "data" / "servant_rankup_mats.json"
SHEBA_ONNX_PATH = ROOT / "models" / "deck_net.onnx"

NAT_MAX_LEVEL = {1: 60, 2: 65, 3: 70, 4: 80, 5: 90}
ASCENSION_CAPS = {
    1: (20, 30, 40, 50, 60),
    2: (25, 35, 45, 55, 65),
    3: (30, 40, 50, 60, 70),
    4: (40, 50, 60, 70, 80),
    5: (50, 60, 70, 80, 90),
}


@dataclass
class _SimServant:
    servant_id: str
    collection_no: int
    rarity: int
    level: int
    ascension: int
    avg_skill: float
    np_level: int
    class_adv: float
    is_support: bool
    has_open_rankup: bool
    rankup_power: float  # intrinsic power boost from completing Rank Up
    base_power: float    # intrinsic kit strength (0.6..1.35)
    strengthened_skills: tuple[bool, bool, bool] = (True, True, True)
    strengthened_np: bool = True

    @property
    def natural_max(self) -> int:
        return NAT_MAX_LEVEL[self.rarity]

    @property
    def current_cap(self) -> int:
        return ASCENSION_CAPS[self.rarity][min(self.ascension, 4)]

    def power(self, quest_adv_bias: float = 0.0) -> float:
        lv_frac = self.level / max(1, self.natural_max)
        sk_frac = self.avg_skill / 10.0
        np_bonus = 1.0 + 0.05 * (self.np_level - 1)
        adv = max(0.5, min(2.0, self.class_adv + quest_adv_bias))
        ru_mult = 1.0 if not self.has_open_rankup else max(0.72, 1.0 - self.rankup_power)
        role_w = 1.12 if self.is_support else 1.0
        return self.base_power * role_w * np_bonus * ru_mult * (0.35 + 0.45 * lv_frac + 0.20 * sk_frac) * (0.65 + 0.35 * adv)


@dataclass
class _SimStage:
    quest_key: str
    total_hp: int
    waves: int
    break_bars: int
    is_boss: bool
    difficulty: float  # target party power needed for ~50% win rate
    adv_bias: float = 0.0


@lru_cache(maxsize=1)
def _load_rankup_db() -> dict[str, Any]:
    if not RANKUP_MATS_PATH.exists():
        return {"servants": {}}
    return json.loads(RANKUP_MATS_PATH.read_text(encoding="utf-8"))


class _ShebaLiveBackend:
    """Real Sheba (`models/deck_net.onnx`) + Atlas servant pool + real story battles surrogate."""

    def __init__(self) -> None:
        import onnxruntime as ort
        from sheba import deck_builder as db
        from sheba.deck_net import DeckEncoder
        from simulator import story_db
        from simulator.servant_pool import parse_servant

        self._db = db
        self._DeckEncoder = DeckEncoder
        self._parse_servant = parse_servant
        self._story_db = story_db

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        self._sess = ort.InferenceSession(str(SHEBA_ONNX_PATH), opts, providers=["CPUExecutionProvider"])
        self._in_name = self._sess.get_inputs()[0].name

        # Load rankup availability per collectionNo
        rm = _load_rankup_db().get("servants", {})
        self._rankup_nos: set[int] = set()
        for k, v in rm.items():
            if v.get("un_strengthened_skills") or v.get("un_strengthened_np"):
                self._rankup_nos.add(int(k))

        # Load Atlas servant records indexed by collectionNo
        self._records_by_no: dict[int, dict[str, Any]] = {}
        for rec in db._records():
            cno = int(rec["collectionNo"])
            rarity = int(rec.get("rarity", 3))
            if rarity in NAT_MAX_LEVEL:
                self._records_by_no[cno] = rec
        self._pool_nos = sorted(self._records_by_no.keys())
        self._high_rarity_nos = [c for c in self._pool_nos if int(self._records_by_no[c]["rarity"]) >= 4]

        # Load story battles bucketed into early / mid / late by recommend_lv
        self._battles_by_tier: dict[str, list[tuple[str, dict[str, Any]]]] = {"early": [], "mid": [], "late": []}
        for row in story_db.list_battles(story_db.DEFAULT_DB_DIR):
            if row.get("has_party_restriction"):
                continue
            qkey = row["key"]
            rlv = row.get("recommend_lv") or 30
            if rlv <= 45:
                self._battles_by_tier["early"].append((qkey, row))
            elif rlv <= 75:
                self._battles_by_tier["mid"].append((qkey, row))
            else:
                self._battles_by_tier["late"].append((qkey, row))
        self._encoder_cache: dict[str, Any] = {}
        self._quest_meta_cache: dict[str, tuple[int, int, int, bool]] = {}
        self._servant_cache: dict[tuple[int, int, int, int, bool], Any] = {}

    def _get_quest_meta(self, qkey: str) -> tuple[int, int, int, bool]:
        meta = self._quest_meta_cache.get(qkey)
        if meta is None:
            from simulator.quests import load_quest
            waves = load_quest(qkey)
            total_hp = sum(e.max_hp + sum(e.break_bars) for w in waves for e in w)
            b_bars = sum(len(e.break_bars) for w in waves for e in w)
            is_boss = bool(b_bars > 0 or total_hp >= 250_000)
            meta = (total_hp, len(waves), b_bars, is_boss)
            self._quest_meta_cache[qkey] = meta
        return meta

    def sample_campaign_quests(self, rng: np.random.Generator, tier: str, n_stages: int = 5) -> list[_SimStage]:
        tiers = {
            "fresh": ["early", "early", "early", "mid", "mid"],
            "mid": ["early", "mid", "mid", "mid", "late"],
            "late": ["mid", "mid", "late", "late", "late"],
        }[tier]
        stages: list[_SimStage] = []
        for idx in range(n_stages):
            t = tiers[min(idx, len(tiers) - 1)]
            bucket = self._battles_by_tier[t] or self._battles_by_tier["early"]
            qkey, _row = bucket[int(rng.integers(0, len(bucket)))]
            hp, n_waves, b_bars, is_boss = self._get_quest_meta(qkey)
            stages.append(_SimStage(qkey, hp, n_waves, b_bars, is_boss or (idx == n_stages - 1), difficulty=0.0))
        return stages

    def _get_encoder(self, qkey: str) -> Any:
        enc = self._encoder_cache.get(qkey)
        if enc is None:
            from simulator.quests import load_quest, load_quest_rules
            waves = load_quest(qkey)
            rules = load_quest_rules(qkey)
            enc = self._DeckEncoder(waves, field_traits=rules["field_traits"])
            self._encoder_cache[qkey] = enc
        return enc

    def _build_servant(self, sv: _SimServant, *, lv_override: int | None = None, sk_override: int | None = None,
                       rankup_done: bool | None = None) -> Any:
        from trismegistus.orchestrator import level_to_scale

        lv = lv_override if lv_override is not None else sv.level
        sk = sk_override if sk_override is not None else max(1, min(10, int(round(sv.avg_skill))))
        done = (not sv.has_open_rankup) if rankup_done is None else rankup_done
        cache_key = (sv.collection_no, lv, sk, sv.np_level, done)
        cached = self._servant_cache.get(cache_key)
        if cached is not None:
            return cached

        rec = self._records_by_no[sv.collection_no]
        scale = level_to_scale(lv, sv.rarity)
        st_sk = (True, True, True) if done else (False, False, False)
        parsed = self._parse_servant(
            rec,
            level_scale=scale,
            np_level=sv.np_level,
            skill_levels=(sk, sk, sk),
            strengthened_skills=st_sk,
            strengthened_np=done,
        )
        res = self._db.rated(parsed)
        self._servant_cache[cache_key] = res
        return res

    def evaluate_state(
        self,
        qkey: str,
        roster: list[_SimServant],
        pickup_no: int | None,
    ) -> tuple[float, float, list[int], list[tuple[float, float, float, float]], float]:
        """Batch-evaluate current party + all candidate What-Ifs using real Sheba ONNX.

        Returns:
          (win_rate, strength, party_indices, per_candidate[(dlv_win, dlv_score, dsk_win, dru_win)], pickup_dwin)
        """
        enc = self._get_encoder(qkey)
        # Pick top-6 by power as current best party
        ranked = sorted(range(len(roster)), key=lambda i: roster[i].power(), reverse=True)
        party_idx = ranked[: min(6, len(roster))]
        base_servants = [self._build_servant(sv) for sv in roster]
        base_party = [base_servants[i] for i in party_idx]
        no_ces = [None] * len(base_party)

        decks: list[tuple[list[Any], list[Any]]] = [(base_party, no_ces)]
        slot_map: list[tuple[str, int]] = [("base", -1)]

        cands = roster[:CANDIDATE_SLOTS]
        for i, sv in enumerate(cands):
            def _make_party_with(replacement: Any) -> list[Any]:
                if i in party_idx:
                    p = list(base_party)
                    p[party_idx.index(i)] = replacement
                    return p
                if len(base_party) < 6:
                    return base_party + [replacement]
                return base_party[:-1] + [replacement]

            # Level-up What-If (natural max)
            if sv.level < sv.natural_max:
                rep_lv = self._build_servant(sv, lv_override=sv.natural_max)
                p = _make_party_with(rep_lv)
                decks.append((p, [None] * len(p)))
                slot_map.append(("lv", i))
            # Skill-up What-If (10/10/10)
            if sv.avg_skill < 10.0:
                rep_sk = self._build_servant(sv, sk_override=10)
                p = _make_party_with(rep_sk)
                decks.append((p, [None] * len(p)))
                slot_map.append(("sk", i))
            # Rank-up What-If
            if sv.has_open_rankup:
                rep_ru = self._build_servant(sv, rankup_done=True)
                p = _make_party_with(rep_ru)
                decks.append((p, [None] * len(p)))
                slot_map.append(("ru", i))

        # Pickup What-If
        if pickup_no is not None and pickup_no in self._records_by_no:
            p_rec = self._records_by_no[pickup_no]
            p_rar = int(p_rec.get("rarity", 5))
            dummy_pk = _SimServant(
                servant_id=f"pk_{pickup_no}",
                collection_no=pickup_no,
                rarity=p_rar,
                level=NAT_MAX_LEVEL[p_rar],
                ascension=4,
                avg_skill=8.0,
                np_level=1,
                class_adv=1.2,
                is_support=False,
                has_open_rankup=False,
                rankup_power=0.0,
                base_power=1.15,
            )
            rep_pk = self._build_servant(dummy_pk)
            p = (base_party[:-1] + [rep_pk]) if len(base_party) >= 6 else (base_party + [rep_pk])
            decks.append((p, [None] * len(p)))
            slot_map.append(("pk", -1))

        feats = enc.encode(decks)
        preds = self._sess.run(None, {self._in_name: feats})[0]
        base_win = float(np.clip(preds[0, 0], 0.0, 1.0))
        base_score = float(np.clip(preds[0, 1], 0.0, 1.0))

        deltas = [[0.0, 0.0, 0.0, 0.0] for _ in range(len(cands))]
        pickup_dwin = 0.0
        for row_idx, (kind, slot) in enumerate(slot_map[1:], start=1):
            w = float(np.clip(preds[row_idx, 0], 0.0, 1.0))
            s = float(np.clip(preds[row_idx, 1], 0.0, 1.0))
            dw = max(0.0, w - base_win)
            ds = max(0.0, s - base_score)
            if kind == "lv":
                deltas[slot][0] = dw
                deltas[slot][1] = ds
            elif kind == "sk":
                deltas[slot][2] = dw
            elif kind == "ru":
                deltas[slot][3] = dw
            elif kind == "pk":
                pickup_dwin = dw

        return base_win, base_score, party_idx, [tuple(d) for d in deltas], pickup_dwin


_LIVE_SHEBA_SINGLETON: _ShebaLiveBackend | None = None


def get_live_sheba() -> _ShebaLiveBackend:
    global _LIVE_SHEBA_SINGLETON
    if _LIVE_SHEBA_SINGLETON is None:
        _LIVE_SHEBA_SINGLETON = _ShebaLiveBackend()
    return _LIVE_SHEBA_SINGLETON


class CampaignEnv(gym.Env):
    """Multi-stage FGO Story Campaign Environment for Trismegistus v2 RL & Benchmarking."""

    metadata = {"render_modes": []}

    def __init__(
        self,
        mode: str = "fast",
        n_stages: int = 5,
        max_steps: int = 50,
        seed: int = 42,
    ) -> None:
        super().__init__()
        if mode not in ("fast", "sheba"):
            raise ValueError(f"mode must be 'fast' or 'sheba', got {mode!r}")
        self.mode = mode
        self.n_stages = n_stages
        self.max_steps = max_steps
        self._rng = np.random.default_rng(seed)
        self._sheba: _ShebaLiveBackend | None = get_live_sheba() if mode == "sheba" else None

        self.observation_space = spaces.Box(low=0.0, high=1.0, shape=(OBS_DIM_V2,), dtype=np.float32)
        self.action_space = spaces.Discrete(NUM_ACTIONS_V2)

        # Episode state
        self._roster: list[_SimServant] = []
        self._stages: list[_SimStage] = []
        self._stage_idx: int = 0
        self._step_count: int = 0
        self._qp: int = 0
        self._embers: int = 0
        self._mats: int = 0
        self._ap: int = 120
        self._apples: int = 10
        self._sq: int = 0
        self._tickets: int = 0
        self._fp: int = 0
        self._pickup_known: bool = False
        self._pickup_owned: bool = False
        self._pickup_power: float = 1.15
        self._pickup_no: int | None = None
        self._allow_fp: bool = True
        self._allow_sq: bool = False
        self._losses: int = 0

        self._last_state: GrowthStateV2 | None = None
        self._last_obs: np.ndarray = np.zeros(OBS_DIM_V2, dtype=np.float32)
        self._last_mask: np.ndarray = np.ones(NUM_ACTIONS_V2, dtype=np.float32)

        # Episode stats
        self._stats: dict[str, Any] = {}

    def action_masks(self) -> np.ndarray:
        return self._last_mask.astype(bool)

    @property
    def current_growth_state(self) -> GrowthStateV2:
        assert self._last_state is not None
        return self._last_state

    def _fast_party_win_strength(
        self,
        roster: list[_SimServant],
        stage: _SimStage,
    ) -> tuple[float, float, list[int]]:
        ranked = sorted(range(len(roster)), key=lambda i: roster[i].power(stage.adv_bias), reverse=True)
        party_idx = ranked[: min(6, len(roster))]
        # Front 3 carry 75% weight, backline 3 carry 25%
        weights = [0.30, 0.25, 0.20, 0.10, 0.08, 0.07]
        total_p = sum(roster[idx].power(stage.adv_bias) * weights[k] for k, idx in enumerate(party_idx))
        # Logistic mapping calibrated to Sheba's win-rate curve
        margin = (total_p - stage.difficulty) * 6.5
        win = 1.0 / (1.0 + math.exp(-max(-15.0, min(15.0, margin))))
        strength = 1.0 / (1.0 + math.exp(-max(-15.0, min(15.0, (total_p - stage.difficulty) * 3.8))))
        return float(win), float(strength), party_idx

    def _compute_state(self) -> tuple[GrowthStateV2, np.ndarray, np.ndarray]:
        stage = self._stages[min(self._stage_idx, len(self._stages) - 1)]

        if self.mode == "sheba" and self._sheba is not None:
            win, strength, party_idx, deltas, pk_dwin = self._sheba.evaluate_state(
                stage.quest_key, self._roster, self._pickup_no if self._pickup_known else None
            )
            party_set = set(party_idx)
        else:
            win, strength, party_idx = self._fast_party_win_strength(self._roster, stage)
            party_set = set(party_idx)
            deltas = []
            for i, sv in enumerate(self._roster[:CANDIDATE_SLOTS]):
                # Level-up What-If (to natural max)
                dlv_w, dlv_s = 0.0, 0.0
                if sv.level < sv.natural_max:
                    orig_lv, orig_asc = sv.level, sv.ascension
                    sv.level, sv.ascension = sv.natural_max, 4
                    w2, s2, _ = self._fast_party_win_strength(self._roster, stage)
                    sv.level, sv.ascension = orig_lv, orig_asc
                    dlv_w = max(0.0, w2 - win)
                    dlv_s = max(0.0, s2 - strength)
                # Skill-up What-If (to 10)
                dsk_w = 0.0
                if sv.avg_skill < 10.0:
                    orig_sk = sv.avg_skill
                    sv.avg_skill = 10.0
                    w2, _, _ = self._fast_party_win_strength(self._roster, stage)
                    sv.avg_skill = orig_sk
                    dsk_w = max(0.0, w2 - win)
                # Rank-up What-If
                dru_w = 0.0
                if sv.has_open_rankup:
                    sv.has_open_rankup = False
                    w2, _, _ = self._fast_party_win_strength(self._roster, stage)
                    sv.has_open_rankup = True
                    dru_w = max(0.0, w2 - win)
                deltas.append((dlv_w, dlv_s, dsk_w, dru_w))

            pk_dwin = 0.0
            if self._pickup_known:
                pk_sv = _SimServant(
                    servant_id="pickup",
                    collection_no=0,
                    rarity=5,
                    level=90,
                    ascension=4,
                    avg_skill=8.0,
                    np_level=1,
                    class_adv=1.35,
                    is_support=False,
                    has_open_rankup=False,
                    rankup_power=0.0,
                    base_power=self._pickup_power,
                )
                w2, _, _ = self._fast_party_win_strength(self._roster + [pk_sv], stage)
                pk_dwin = max(0.0, w2 - win)

        cands: list[CandidateStateV2] = []
        for i, sv in enumerate(self._roster[:CANDIDATE_SLOTS]):
            dlv_w, dlv_s, dsk_w, dru_w = deltas[i]
            at_cap = sv.level >= sv.current_cap and sv.level < sv.natural_max
            can_lv = (sv.level < sv.current_cap) and (self._embers >= 10) and (self._qp >= 100_000)
            can_asc = at_cap and (self._qp >= 300_000) and (self._mats >= 1)
            can_sk = (sv.avg_skill < 10.0) and (self._qp >= 500_000) and (self._mats >= 1)
            cands.append(
                CandidateStateV2(
                    servant_id=sv.servant_id,
                    in_current_party=(i in party_set),
                    rarity=sv.rarity,
                    level=sv.level,
                    natural_max_level=sv.natural_max,
                    ascension=sv.ascension,
                    avg_skill_level=sv.avg_skill,
                    np_level=sv.np_level,
                    class_advantage=sv.class_adv,
                    delta_win_level=dlv_w,
                    delta_score_level=dlv_s,
                    delta_win_skill=dsk_w,
                    can_level_now=can_lv,
                    can_ascend_now=can_asc,
                    can_skill_now=can_sk,
                    is_support_role=sv.is_support,
                    has_open_rankup=sv.has_open_rankup,
                    delta_win_rankup=dru_w,
                )
            )

        top6 = [self._roster[idx] for idx in party_idx]
        avg_top6 = float(np.mean([s.level / s.natural_max for s in top6])) if top6 else 0.0
        has_qp_short = self._qp < 500_000
        has_ember_short = self._embers < 10 and any(s.level < s.current_cap for s in self._roster[:CANDIDATE_SLOTS])
        has_mat_short = (self._mats < 1) and any(
            (s.level >= s.current_cap and s.level < s.natural_max) or s.avg_skill < 10.0
            for s in self._roster[:CANDIDATE_SLOTS]
        )

        st = GrowthStateV2(
            current_win_rate=win,
            current_strength=strength,
            quest_total_hp=stage.total_hp,
            quest_waves=stage.waves,
            quest_break_bars=stage.break_bars,
            quest_is_boss=stage.is_boss,
            qp=self._qp,
            embers=self._embers,
            ap=self._ap,
            usable_apples=self._apples,
            roster_size=len(self._roster),
            avg_top6_lv_ratio=avg_top6,
            has_ember_shortage=has_ember_short,
            has_qp_shortage=has_qp_short,
            has_mat_shortage=has_mat_short,
            consecutive_losses=self._losses,
            candidates=tuple(cands),
            saint_quartz=self._sq,
            summon_tickets=self._tickets,
            friend_points=self._fp,
            pickup_known=self._pickup_known,
            pickup_delta_win=pk_dwin,
            pickup_already_owned=self._pickup_owned,
            allow_fp_summon=self._allow_fp,
            allow_sq_summon=self._allow_sq,
        )
        obs, mask = encode_growth_state_v2(st)
        return st, obs, mask

    def _spend_ap(self, cost: int) -> bool:
        if self._ap >= cost:
            self._ap -= cost
            return True
        if self._apples > 0:
            self._apples -= 1
            self._ap = max(0, 140 - cost)
            return True
        return False

    def reset(self, *, seed: int | None = None, options: dict[str, Any] | None = None) -> tuple[np.ndarray, dict[str, Any]]:
        if seed is not None:
            self._rng = np.random.default_rng(seed)
        rng = self._rng

        tier = str(rng.choice(["fresh", "mid", "late"], p=[0.40, 0.35, 0.25]))
        n_svts = int(rng.integers(5, 11)) if tier == "fresh" else int(rng.integers(7, 13))

        self._roster = []
        if self.mode == "sheba" and self._sheba is not None:
            chosen_nos = rng.choice(self._sheba._pool_nos, size=min(n_svts, len(self._sheba._pool_nos)), replace=False)
            for i, cno in enumerate(chosen_nos):
                cno_int = int(cno)
                rec = self._sheba._records_by_no[cno_int]
                rarity = int(rec.get("rarity", 3))
                nat_max = NAT_MAX_LEVEL[rarity]
                lv_frac = float(rng.uniform(0.18, 0.58) if tier == "fresh" else rng.uniform(0.45, 0.85) if tier == "mid" else rng.uniform(0.65, 0.96))
                lv = max(1, min(nat_max, int(round(nat_max * lv_frac))))
                # Ascension consistent with level
                caps = ASCENSION_CAPS[rarity]
                asc = 0
                for a_idx, cap in enumerate(caps):
                    if lv > cap:
                        asc = min(4, a_idx + 1)
                if rng.random() < 0.25 and lv < nat_max:
                    lv = caps[asc]
                has_ru = (cno_int in self._sheba._rankup_nos) and (rng.random() < 0.55)
                self._roster.append(
                    _SimServant(
                        servant_id=str(cno_int),
                        collection_no=cno_int,
                        rarity=rarity,
                        level=lv,
                        ascension=asc,
                        avg_skill=float(rng.uniform(1.0, 4.5) if tier == "fresh" else rng.uniform(3.0, 8.5)),
                        np_level=int(rng.integers(1, 4 if rarity >= 4 else 6)),
                        class_adv=float(rng.choice([0.5, 1.0, 1.5, 2.0], p=[0.1, 0.45, 0.2, 0.25])),
                        is_support=bool(rng.random() < 0.28),
                        has_open_rankup=has_ru,
                        rankup_power=float(rng.uniform(0.04, 0.22)) if has_ru else 0.0,
                        base_power=float(rng.uniform(0.80, 1.25)),
                    )
                )
            self._stages = self._sheba.sample_campaign_quests(rng, tier, self.n_stages)
            self._pickup_no = int(rng.choice(self._sheba._high_rarity_nos)) if self._sheba._high_rarity_nos else None
            self._pickup_owned = self._pickup_no in {s.collection_no for s in self._roster}
        else:
            for i in range(n_svts):
                rarity = int(rng.choice([1, 2, 3, 4, 5], p=[0.12, 0.15, 0.35, 0.23, 0.15]))
                nat_max = NAT_MAX_LEVEL[rarity]
                lv_frac = float(rng.uniform(0.15, 0.55) if tier == "fresh" else rng.uniform(0.40, 0.82) if tier == "mid" else rng.uniform(0.60, 0.95))
                lv = max(1, min(nat_max, int(round(nat_max * lv_frac))))
                caps = ASCENSION_CAPS[rarity]
                asc = 0
                for a_idx, cap in enumerate(caps):
                    if lv > cap:
                        asc = min(4, a_idx + 1)
                if rng.random() < 0.28 and lv < nat_max:
                    lv = caps[asc]
                has_ru = bool(rng.random() < 0.45)
                # Mix of high-impact rankups (0.14..0.28) and low-impact rankups (0.02..0.06)
                ru_pow = float(rng.uniform(0.14, 0.28) if rng.random() < 0.4 else rng.uniform(0.02, 0.06)) if has_ru else 0.0
                self._roster.append(
                    _SimServant(
                        servant_id=f"svt_{i}",
                        collection_no=i + 1,
                        rarity=rarity,
                        level=lv,
                        ascension=asc,
                        avg_skill=float(rng.uniform(1.0, 4.5) if tier == "fresh" else rng.uniform(3.0, 8.5)),
                        np_level=int(rng.integers(1, 4 if rarity >= 4 else 6)),
                        class_adv=float(rng.choice([0.5, 1.0, 1.5, 2.0], p=[0.1, 0.45, 0.2, 0.25])),
                        is_support=bool(rng.random() < 0.28),
                        has_open_rankup=has_ru,
                        rankup_power=ru_pow,
                        base_power=float(rng.uniform(0.78, 1.28)),
                    )
                )

            # Build progressive 5-stage campaign calibrated around roster's current & potential power
            base_diff = float(np.mean([s.power() for s in self._roster[: min(6, len(self._roster))]]))
            self._stages = []
            for st_idx in range(self.n_stages):
                is_boss = st_idx >= self.n_stages - 2
                # Early stages slightly easier, later stages demand growth/rankup/farming
                mult = 0.88 + 0.12 * st_idx + (0.08 if is_boss else 0.0)
                hp = int(10 ** (4.4 + 0.35 * st_idx + (0.3 if tier != "fresh" else 0.0)))
                self._stages.append(
                    _SimStage(
                        quest_key=f"sim_{tier}_{st_idx}",
                        total_hp=hp,
                        waves=int(rng.integers(1, 4)),
                        break_bars=int(rng.integers(1, 4)) if is_boss and tier != "fresh" else 0,
                        is_boss=is_boss,
                        difficulty=base_diff * mult,
                        adv_bias=float(rng.uniform(-0.15, 0.15)),
                    )
                )
            self._pickup_no = None
            self._pickup_power = float(rng.uniform(1.05, 1.50))
            self._pickup_owned = bool(rng.random() < 0.35)

        self._stage_idx = 0
        self._step_count = 0
        self._qp = int(10 ** rng.uniform(4.5, 7.5))
        self._embers = int(rng.integers(0, 60)) if rng.random() < 0.6 else int(rng.integers(0, 12))
        self._mats = int(rng.integers(0, 5)) if rng.random() < 0.65 else 0
        self._ap = int(rng.integers(40, 141))
        self._apples = int(rng.integers(2, 16))
        self._sq = int(rng.choice([0, 15, 30, 60, 120, 300], p=[0.2, 0.15, 0.2, 0.2, 0.15, 0.1]))
        self._tickets = int(rng.integers(0, 12))
        self._fp = int(rng.choice([0, 2000, 10000, 50000, 200000], p=[0.15, 0.2, 0.25, 0.25, 0.15]))
        # Req 33: explicitly include pickup_known=False (50%) and True (50%)
        self._pickup_known = bool(rng.random() < 0.50)
        self._allow_fp = bool(rng.random() < 0.80)
        self._allow_sq = bool(rng.random() < 0.45)
        self._losses = 0

        self._stats = {
            "tier": tier,
            "stages_cleared": 0,
            "fights": 0,
            "wins": 0,
            "losses": 0,
            "level_ups": 0,
            "skill_ups": 0,
            "rank_ups": 0,
            "farm_ember": 0,
            "farm_qp": 0,
            "farm_mat": 0,
            "summon_fp": 0,
            "summon_sq": 0,
            "wasted_upgrades": 0,
            "ap_spent": 0,
        }

        self._last_state, self._last_obs, self._last_mask = self._compute_state()
        return self._last_obs.copy(), {"action_mask": self._last_mask.copy()}

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        action = int(action)
        prev = self._last_state
        assert prev is not None
        rng = self._rng

        reward = -0.01  # mild step cost to prefer efficient trajectories
        terminated = False
        truncated = False
        self._step_count += 1

        # If an illegal action is somehow passed, penalize and fallback to first legal
        if self._last_mask[action] < 0.5:
            reward -= 1.0
            action = int(np.argmax(self._last_mask))

        if action == ACTION_FIGHT:
            self._stats["fights"] += 1
            self._spend_ap(20)
            self._stats["ap_spent"] += 20
            won = bool(rng.random() < prev.current_win_rate)
            if won:
                self._stats["wins"] += 1
                self._stats["stages_cleared"] += 1
                self._losses = 0
                reward += 3.5 if prev.quest_is_boss else 2.2
                # Story clear rewards
                self._qp += 150_000
                self._embers += 4
                self._sq += 1
                self._stage_idx += 1
                if self._stage_idx >= len(self._stages):
                    reward += 5.0  # full campaign clear bonus!
                    terminated = True
            else:
                self._stats["losses"] += 1
                self._losses += 1
                # Discourage reckless low-win-rate spam fights
                reward -= 1.40 + (0.60 if prev.current_win_rate < 0.45 else 0.0)

        elif ACTION_LEVEL_BASE <= action < ACTION_SKILL_BASE:
            slot = action - ACTION_LEVEL_BASE
            sv = self._roster[slot]
            self._stats["level_ups"] += 1
            at_cap = sv.level >= sv.current_cap and sv.level < sv.natural_max
            if at_cap:
                self._qp = max(0, self._qp - 300_000)
                self._mats = max(0, self._mats - 1)
                sv.ascension = min(4, sv.ascension + 1)
                sv.level = min(sv.current_cap, sv.level + 5)
            else:
                self._qp = max(0, self._qp - 100_000)
                self._embers = max(0, self._embers - 15)
                sv.level = min(sv.current_cap, sv.level + 10)
            self._losses = 0
            cand = prev.candidates[slot]
            if cand.delta_win_level < MEANINGFUL_GAIN_THRESHOLD:
                self._stats["wasted_upgrades"] += 1
                reward -= 0.85
            else:
                reward += 1.3 * min(cand.delta_win_level, 0.35)

        elif ACTION_SKILL_BASE <= action < ACTION_FARM_EMBER:
            slot = action - ACTION_SKILL_BASE
            sv = self._roster[slot]
            self._stats["skill_ups"] += 1
            self._qp = max(0, self._qp - 500_000)
            self._mats = max(0, self._mats - 1)
            sv.avg_skill = min(10.0, sv.avg_skill + 1.5)
            self._losses = 0
            cand = prev.candidates[slot]
            if cand.delta_win_skill < MEANINGFUL_GAIN_THRESHOLD:
                self._stats["wasted_upgrades"] += 1
                reward -= 0.85
            else:
                reward += 1.3 * min(cand.delta_win_skill, 0.35)

        elif ACTION_RANKUP_BASE <= action < ACTION_SUMMON_FP:
            slot = action - ACTION_RANKUP_BASE
            sv = self._roster[slot]
            self._stats["rank_ups"] += 1
            self._spend_ap(RANKUP_AP_COST)
            self._stats["ap_spent"] += RANKUP_AP_COST
            sv.has_open_rankup = False
            self._losses = 0
            cand = prev.candidates[slot]
            # Rank Up costs ~80 AP (3-5 fights): only net-positive when Δwin is substantial
            reward += 1.9 * cand.delta_win_rankup - 0.16
            if cand.delta_win_rankup < 0.03:
                self._stats["wasted_upgrades"] += 1

        elif action == ACTION_FARM_EMBER:
            self._stats["farm_ember"] += 1
            self._spend_ap(40)
            self._stats["ap_spent"] += 40
            self._embers += 25
            reward += -0.04 if (prev.has_ember_shortage or (prev.current_win_rate < 0.70 and prev.avg_top6_lv_ratio < 0.92)) else -0.25

        elif action == ACTION_FARM_QP:
            self._stats["farm_qp"] += 1
            self._spend_ap(40)
            self._stats["ap_spent"] += 40
            self._qp += 1_500_000
            reward += -0.04 if prev.has_qp_shortage else -0.25

        elif action == ACTION_FARM_MAT:
            self._stats["farm_mat"] += 1
            self._spend_ap(40)
            self._stats["ap_spent"] += 40
            self._mats += 2
            reward += -0.04 if prev.has_mat_shortage else -0.25

        elif action == ACTION_SUMMON_FP:
            self._stats["summon_fp"] += 1
            self._fp = max(0, self._fp - FP_SUMMON_COST)
            self._embers += 8
            # Boost NP level of a low-rarity servant or add a new 3-star if roster is small
            low_svts = [s for s in self._roster if s.rarity <= 3 and s.np_level < 5]
            if low_svts:
                target = low_svts[int(rng.integers(0, len(low_svts)))]
                target.np_level = min(5, target.np_level + 1)
            elif len(self._roster) < CANDIDATE_SLOTS:
                cno = int(rng.choice(self._sheba._pool_nos)) if (self.mode == "sheba" and self._sheba) else len(self._roster) + 100
                rar = int(self._sheba._records_by_no[cno]["rarity"]) if (self.mode == "sheba" and self._sheba) else 3
                self._roster.append(
                    _SimServant(
                        servant_id=f"fp_{cno}_{self._step_count}",
                        collection_no=cno,
                        rarity=min(3, rar),
                        level=20,
                        ascension=1,
                        avg_skill=2.0,
                        np_level=2,
                        class_adv=float(rng.choice([1.0, 1.5, 2.0])),
                        is_support=bool(rng.random() < 0.3),
                        has_open_rankup=False,
                        rankup_power=0.0,
                        base_power=float(rng.uniform(0.90, 1.15)),
                    )
                )
            reward += -0.05 if (prev.current_win_rate < 0.65 or prev.roster_size < 10) else -0.22

        elif action == ACTION_SUMMON_SQ:
            self._stats["summon_sq"] += 1
            self._sq = max(0, self._sq - SQ_SUMMON_COST)
            # 11-roll chance to improve roster (rate-up 4/5-star)
            hit_prob = 0.24 if (prev.pickup_known and not prev.pickup_already_owned) else 0.14
            got_pickup = bool(rng.random() < hit_prob)
            if got_pickup:
                if self.mode == "sheba" and self._sheba and self._pickup_no is not None:
                    p_rar = int(self._sheba._records_by_no[self._pickup_no].get("rarity", 5))
                    new_sv = _SimServant(
                        servant_id=f"sq_{self._pickup_no}_{self._step_count}",
                        collection_no=self._pickup_no,
                        rarity=p_rar,
                        level=50,
                        ascension=2,
                        avg_skill=4.0,
                        np_level=1,
                        class_adv=1.5,
                        is_support=False,
                        has_open_rankup=False,
                        rankup_power=0.0,
                        base_power=1.25,
                    )
                else:
                    new_sv = _SimServant(
                        servant_id=f"sq_pk_{self._step_count}",
                        collection_no=999,
                        rarity=5,
                        level=50,
                        ascension=2,
                        avg_skill=4.0,
                        np_level=1,
                        class_adv=1.5,
                        is_support=False,
                        has_open_rankup=False,
                        rankup_power=0.0,
                        base_power=self._pickup_power,
                    )
                if len(self._roster) < CANDIDATE_SLOTS:
                    self._roster.append(new_sv)
                else:
                    weakest = min(range(len(self._roster)), key=lambda i: self._roster[i].power())
                    self._roster[weakest] = new_sv
                self._pickup_owned = True
            # SQ is precious: only net-positive when stuck AND pickup is known/valuable
            if prev.current_win_rate < 0.55 and prev.pickup_known and (not prev.pickup_already_owned) and prev.pickup_delta_win >= 0.10:
                reward += 0.15 if got_pickup else -0.18
            else:
                reward -= 0.45

        # Passive natural AP regen every 3 steps
        if self._step_count % 3 == 0:
            self._ap = min(140, self._ap + 20)

        if not terminated and self._step_count >= self.max_steps:
            truncated = True

        if not terminated:
            self._last_state, self._last_obs, self._last_mask = self._compute_state()

        info: dict[str, Any] = {"action_mask": self._last_mask.copy()}
        if terminated or truncated:
            info["campaign_stats"] = dict(self._stats)
            info["campaign_cleared"] = terminated
        return self._last_obs.copy(), float(reward), terminated, truncated, info
