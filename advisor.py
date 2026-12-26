"""Offline FGO Battle Advisor CLI powered by the lightweight ONNX (or PPO) policy.

Given the current battle state (via JSON file, built-in demo, or interactive co-pilot mode),
recommends the optimal sequence of:
  - Servant skills (and ally targets)
  - Mystic Code skills & Order Change
  - Enemy target selection
  - 3-card / Noble Phantasm command chain
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
from collections.abc import Sequence
from dataclasses import fields, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from env.fgo_sim_env import OBS_DIM, FGOSimEnv
from servant_lookup import find_servant
from simulator import (
    CardChoice,
    CardType,
    CommandCard,
    EffectType as E,
    Enemy,
    MYSTIC_CODES,
    SERVANT_POOL,
    Servant,
    TargetType as T,
    equip_ce,
    load_preset,
)
from simulator.models import FIELD_EFFECTS, INSTANT, Buff, Combatant
from simulator.quests import load_quest, load_quest_rules

CARD_MAP = {"B": CardType.BUSTER, "A": CardType.ARTS, "Q": CardType.QUICK}


class PolicyRunner:
    """Unified inference wrapper supporting ONNX Runtime (fast, <1ms) or MaskablePPO .zip."""

    def __init__(self, model_path: str | Path) -> None:
        self.model_path = Path(model_path)
        if not self.model_path.exists():
            raise FileNotFoundError(f"Model not found: {self.model_path}")

        if self.model_path.suffix.lower() == ".onnx":
            import onnxruntime as ort

            self.backend = "onnx"
            self.sess = ort.InferenceSession(str(self.model_path), providers=["CPUExecutionProvider"])
            self.ppo = None
            self.obs_dim = int(self.sess.get_inputs()[0].shape[1])
        else:
            from sb3_contrib import MaskablePPO

            self.backend = "ppo"
            self.sess = None
            self.ppo = MaskablePPO.load(
                str(self.model_path),
                device="cpu",
                custom_objects={"learning_rate": 0.0, "lr_schedule": lambda _: 0.0, "clip_range": lambda _: 0.2},
            )
            self.obs_dim = int(self.ppo.observation_space.shape[0])
        self.rich_obs = self.obs_dim > OBS_DIM  # what its env has to be made with

    def best_actions(self, obs: np.ndarray, masks: np.ndarray) -> np.ndarray:
        """The favourite action of every row of a batch."""
        if self.backend == "onnx":
            return self.sess.run(["masked_logits"], {"obs": obs.astype(np.float32), "action_mask": masks.astype(np.float32)})[0].argmax(1)
        return self.ppo.predict(obs, action_masks=masks, deterministic=True)[0]

    def action_probs(self, obs: np.ndarray, mask: np.ndarray) -> np.ndarray:
        """Return masked softmax probability distribution over all 56 actions."""
        if self.backend == "onnx":
            logits = self.sess.run(
                ["masked_logits"],
                {
                    "obs": obs.astype(np.float32)[None, :],
                    "action_mask": mask.astype(np.float32)[None, :],
                },
            )[0][0]
        else:
            import torch

            with torch.no_grad():
                obs_t = torch.as_tensor(obs, dtype=torch.float32).unsqueeze(0)
                dist = self.ppo.policy.get_distribution(obs_t, action_masks=mask[None, :])
                logits = dist.distribution.logits[0].cpu().numpy()

        valid_idx = np.flatnonzero(mask)
        probs = np.zeros_like(logits, dtype=np.float64)
        if len(valid_idx) == 0:
            return probs
        v_logits = logits[valid_idx].astype(np.float64)
        v_logits -= np.max(v_logits)
        exp = np.exp(v_logits)
        probs[valid_idx] = exp / np.sum(exp)
        return probs


def _find_servant(spec: str | int, np_level: int = 1, **growth: Any) -> Servant:
    return find_servant(spec, np_level=np_level, **growth)


def describe_action(env: FGOSimEnv, action: int) -> str:
    """Format a Discrete(56) action index into a clear Korean description."""
    eng = env.eng
    if action < 27:
        s_idx = action // 9
        rem = action % 9
        sk_idx = rem // 3
        a_slot = rem % 3
        s = eng.party[s_idx]
        sk = s.skills[sk_idx]
        needs_ally = any(ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for ef in sk.effects)
        tgt = f" -> {eng.party[a_slot].name}({a_slot})" if needs_ally else ""
        return f"[서번트 스킬] {s.name}({s_idx}) S{sk_idx + 1}「{sk.name}」{tgt}"
    if action < 36:
        rem = action - 27
        sk_idx = rem // 3
        a_slot = rem % 3
        sk = eng.mystic_code.skills[sk_idx]
        needs_ally = any(ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for ef in sk.effects)
        tgt = f" -> {eng.party[a_slot].name}({a_slot})" if needs_ally else ""
        return f"[마스터 스킬] {eng.mystic_code.name} S{sk_idx + 1}「{sk.name}」{tgt}"
    if action < 45:
        rem = action - 36
        f_idx = rem // 3
        b_idx = rem % 3
        return f"[오더 체인지] 전열 {eng.party[f_idx].name}({f_idx}) <-> 후열 {eng.reserve[b_idx].name}({b_idx})"
    if action < 48:
        e_idx = action - 45
        e = eng.enemies[e_idx]
        return f"[타겟 지정] 적#{e_idx} {e.name} ({e.class_name}, HP {e.hp:,})"
    if action < 53:
        c_idx = action - 48
        c = eng.hand[c_idx]
        s = eng.party[c.servant_idx]
        order = len(env.selected_cards) + 1
        return f"[카드 {order}장째] 핸드#{c_idx} {s.name} {c.card_type.value} (크리 {c.stars * 10}%)"
    s_idx = action - 53
    s = eng.party[s_idx]
    order = len(env.selected_cards) + 1
    return f"[카드 {order}장째] 보구! {s.name} 「{s.noble_phantasm.name}」 ({s.noble_phantasm.card_type.value}, NP {s.np:.0f}%)"


def print_board(env: FGOSimEnv) -> None:
    eng = env.eng
    print("\n" + "=" * 74)
    print(f" Turn {eng.turn} | Wave {eng.wave_idx + 1}/{len(eng.waves)} | 스타: {eng.stars} | 현재 타겟: 적#{eng.target_idx}")
    print("=" * 74)
    print("[적]")
    for i, e in enumerate(eng.enemies):
        mark = " <-- TARGET" if i == eng.target_idx and e.alive else ""
        if not e.alive:
            print(f"  #{i} {e.name} ({e.class_name}) [처치됨]")
            continue
        bars = f" | 브레이크 잔여 {e.break_bars_remaining}" if e.total_bars > 1 else ""
        print(
            f"  #{i} {e.name} ({e.class_name}) | HP {e.hp:,}/{e.max_hp:,}{bars} | "
            f"차지 {e.charge}/{e.charge_max}{mark}"
        )
    print("[아군 전열]")
    for i, s in enumerate(eng.party):
        if not s.alive:
            print(f"  #{i} {s.name} ({s.class_name}) [전투불능]")
            continue
        cds = "/".join("가능" if cd == 0 else f"CD{cd}" for cd in s.cooldowns)
        print(
            f"  #{i} {s.name} ({s.class_name}) | HP {s.hp:,}/{s.max_hp:,} | "
            f"NP {s.np:5.1f}% | 스킬 [{cds}]"
        )
    if eng.reserve:
        res_str = ", ".join(f"#{i} {s.name}({s.class_name}, NP {s.np:.0f}%)" for i, s in enumerate(eng.reserve))
        print(f"[아군 후열] {res_str}")
    if eng.mystic_code:
        mcds = "/".join("가능" if cd == 0 else f"CD{cd}" for cd in eng.master_cooldowns)
        print(f"[마술예장] {eng.mystic_code.name} [{mcds}]")
    hand_str = " | ".join(
        f"#{i}:{eng.party[c.servant_idx].name[:6]} {c.card_type.value}({c.stars * 10}%)"
        for i, c in enumerate(eng.hand)
    )
    print(f"[핸드 카드] {hand_str}")


def recommend_turn(
    env: FGOSimEnv, runner: PolicyRunner, top_k: int = 3, actions: Sequence[int] | None = None,
) -> list[dict[str, Any]]:
    """Simulate this turn's full action sequence on a deep copy without mutating `env`.

    `actions` is a turn that was already decided (by the lookahead planner): it is followed instead of the policy's
    favourites, and "prob" and "alternatives" say what the policy thinks of each step.
    """
    sim = copy.deepcopy(env)
    plan: list[dict[str, Any]] = []
    start_turn = sim.eng.turn
    guard = 0

    while sim.eng.state == "ongoing" and sim.eng.turn == start_turn and guard < max(20, len(actions or ())):
        guard += 1
        obs = sim._get_obs()
        mask = sim.action_masks()
        probs = runner.action_probs(obs, mask)
        best_action = int(np.argmax(probs)) if actions is None else int(actions[len(plan)])
        others = [int(a) for a in np.argsort(-probs) if mask[a] and a != best_action][: max(top_k - 1, 0)]

        entry = {
            "step": len(plan) + 1,
            "action": best_action,
            "label": describe_action(sim, best_action),
            "prob": float(probs[best_action]),
            "alternatives": [
                {"action": a, "label": describe_action(sim, a), "prob": float(probs[a])}
                for a in others
                if probs[a] >= 0.01
            ],
        }
        plan.append(entry)

        # Apply action on the scratch copy; stop once 3 cards have been selected (before enemy turn)
        if len(sim.selected_cards) == 2 and best_action >= 48:
            break
        sim.step(best_action)

    return plan


def print_plan(plan: list[dict[str, Any]]) -> None:
    print("\n[AI 추천 이번 턴 행동 순서]")
    for item in plan:
        print(f"  {item['step']}. {item['label']}  (확신도 {item['prob'] * 100:.1f}%)")
        for alt in item["alternatives"]:
            print(f"       └ 대안: {alt['label']} ({alt['prob'] * 100:.1f}%)")


def _party_member(p: dict[str, Any]) -> Servant:
    """Servant of a party / reserve entry.

    "skill_levels" are 10/10/10 if absent. "append2" and "append5" are append skill levels (0 or absent = locked), "ce" is
    a CRAFT_ESSENCES key.
    """
    growth = {"skill_levels": p["skill_levels"]} if p.get("skill_levels") else {}
    s = _find_servant(p.get("servant_id") or p.get("collection_no") or p["name"], np_level=int(p.get("np_level", 1)), **growth)
    s = replace(s, append2_level=int(p.get("append2") or 0), append5_level=int(p.get("append5") or 0))
    return equip_ce(s, p["ce"]) if p.get("ce") else s


def _set_stats(s: Servant, p: dict[str, Any]) -> None:
    """Bring `s` to the "max_hp" and "atk" of a party / reserve entry, both with the craft essence.

    The battle only shows HP. ATK grows with the level just like HP does, so it follows if it is absent.
    """
    if not p.get("max_hp"):
        return
    ce_hp, ce_atk = (s.ce.hp, s.ce.atk) if s.ce else (0, 0)
    growth = max(int(p["max_hp"]) - ce_hp, 1) / (s.max_hp - ce_hp)
    s.atk = int(p.get("atk") or round((s.atk - ce_atk) * growth) + ce_atk)
    s.max_hp = s.hp = int(p["max_hp"])


@lru_cache(maxsize=4)
def _quest_enemies(quest: str) -> tuple[Enemy, ...]:
    return tuple(e for wave in load_quest(quest) for e in wave)


def quest_enemy(source: str) -> Enemy:
    """The enemy behind "<quest>#<n>": the n-th one, from 0, of all enemies in the order of load_quest."""
    known = re.fullmatch(r"(\w+(?:/\d+)?)#(\d+)", str(source))  # a key, not the path of some file
    try:
        return _quest_enemies(known[1])[int(known[2])]
    except (TypeError, ValueError, LookupError, OSError) as exc:
        raise ValueError(f"no enemy {source!r}") from exc


def _enemy(e: dict[str, Any]) -> Enemy:
    """Enemy of an "enemies" / "remaining_waves" entry. With "source", see quest_enemy, it also has what no screen shows:
    ATK, traits, skills, and what its NP and its breaks do."""
    if e.get("source"):
        known, bars = quest_enemy(e["source"]), tuple(int(x) for x in e.get("break_bars", ()))
        return replace(
            known, name=e["name"], max_hp=int(e["max_hp"] if e.get("max_hp") is not None else e["hp"]),
            charge_max=int(e.get("charge_max", known.charge_max)), break_bars=bars,
            break_effects=known.break_effects[max(len(known.break_bars) - len(bars), 0):],
        )
    return Enemy(
        name=e["name"],
        class_name=e["class_name"],
        max_hp=int(e["max_hp"] if e.get("max_hp") is not None else e["hp"]),
        atk=int(e.get("atk", 10000)),
        charge_max=int(e.get("charge_max", 3)),
        np_aoe=bool(e.get("np_aoe", False)),
        break_bars=tuple(int(x) for x in e.get("break_bars", ())),
    )


def _set_cooldowns(s: Servant, cooldowns: list[int]) -> None:
    """Skills on cooldown were used, so they are taken to have spent Append 5 charges already."""
    s.cooldowns = [int(cd) for cd in cooldowns[: len(s.skills)]]
    if s.append5_uses_left:
        s.append5_used_skills = {k for k, cd in enumerate(s.cooldowns) if cd > 0}
        s.append5_uses_left = max(s.append5_uses_left - len(s.append5_used_skills), 0)


def _age_ce_buffs(s: Servant, turns: int) -> None:
    """Run timed CE effects down as if `s` had been in the front line for `turns` turns already."""
    # Right after a reset the only buffs that are not passive are those of the CE
    s.buffs = [b for b in s.buffs if b.passive or b.turns > turns]
    for b in s.buffs:
        if not b.passive:
            b.turns -= turns


# Conditions of rare buffs, next to the main fields of a "buffs" entry: trait names, numbers (how many) and flags
_BUFF_FIELDS = {f.name for f in fields(Buff)}
_BUFF_NAMES = ("versus", "states", "grants", "on", "while_field", "while_has", "per_state")
_BUFF_NUMBERS = {"while_hp": 2, "hp_scale": 4}
_BUFF_FLAGS = ("versus_all",)


def buff_to_dict(b: Buff) -> dict[str, Any]:
    """A "buffs" entry that parse_buff turns into the same buff again. Trigger buffs cannot be described."""
    out: dict[str, Any] = {"type": b.effect_type.value, "value": b.value, "turns": b.turns, "times": b.times,
                           "card": b.card and b.card.value, "versus": list(b.versus)}
    for key in (*_BUFF_NAMES[1:], *_BUFF_NUMBERS, *_BUFF_FLAGS):
        if value := getattr(b, key, None):
            out[key] = value if key in _BUFF_FLAGS else list(value)
    return out


def parse_buff(raw: Any, unit: Combatant | None = None) -> Buff:
    """Buff of a "buffs" entry; ValueError if it is unusable. `unit` is who carries it, needed to check NP_CHANGE."""
    if not isinstance(raw, dict):
        raise ValueError("not an object")
    try:
        kind = E(raw.get("type"))
    except ValueError:
        raise ValueError(f"unknown type {raw.get('type')!r}") from None
    if kind in INSTANT:
        raise ValueError(f"{kind.value} is an instant effect, not a buff")
    if kind.value.startswith("TRIGGER_"):
        raise ValueError(f"{kind.value} is not supported")

    def number(key: str, default: float) -> float:
        value = raw.get(key)
        try:
            value = float(default if value is None else value)
        except (TypeError, ValueError, OverflowError):
            value = math.nan
        if not abs(value) <= 1e6:  # NaN as well
            raise ValueError(f"{kind.value} has a bad {key} {raw[key]!r}")
        return value

    # The simulator counts in half turns and would never see any other number run out
    turns = number("turns", -1)
    turns = -1 if turns < 0 else math.ceil(turns * 2) / 2
    times = None if raw.get("times") is None else int(number("times", 0))
    if turns == 0 or times is not None and times <= 0:
        raise ValueError(f"{kind.value} is already used up")
    card = raw.get("card")
    if card is not None and card not in [c.value for c in CardType]:
        raise ValueError(f"{kind.value} has an unknown card {card!r}")
    if kind is E.CARD_CHANGE and card not in CARD_MAP:
        raise ValueError(f"{kind.value} needs a card (B, A or Q)")
    value = number("value", 0)
    if kind is E.NP_CHANGE and isinstance(unit, Servant) and value not in range(len(unit.np_variants) + 1):
        raise ValueError(f"{unit.name} has no NP {raw['value']!r} to change to")

    extra: dict[str, Any] = {key: bool(raw.get(key)) for key in _BUFF_FLAGS}
    for key in (*_BUFF_NAMES, *_BUFF_NUMBERS):
        found = raw.get(key) or ()
        fits = isinstance(found, (list, tuple)) and (
            all(isinstance(n, str) and n for n in found) if key in _BUFF_NAMES
            else not found or len(found) == _BUFF_NUMBERS[key] and all(type(n) in (int, float) and abs(n) <= 1e6 for n in found))
        if not fits or key == "hp_scale" and found and not found[2] < found[3]:
            raise ValueError(f"{kind.value} has a bad {key} {found!r}")
        if key in _BUFF_FIELDS:
            extra[key] = tuple(found)
        elif found:  # without its condition the buff would count all the time
            raise ValueError(f"{kind.value} has a {key}, which the simulator does not know")
    if kind in FIELD_EFFECTS or kind in (E.TRAIT_ADD, E.TRAIT_REMOVE):  # engine snapshots list the traits in "versus"
        extra["grants"], extra["versus"] = extra["grants"] or extra["versus"], ()
    return Buff(kind, value, turns, times, CardType(card) if card else None, **extra)


def _add_buffs(unit: Combatant, entry: dict[str, Any]) -> None:
    """Passive skills and craft essences are known already, so "buffs" only adds to them."""
    unit.buffs += [parse_buff(b, unit) for b in entry.get("buffs") or ()
                   if not (isinstance(b, dict) and b.get("passive"))]


def build_env_from_state_dict(data: dict[str, Any], rich_obs: bool = False) -> FGOSimEnv:
    """Construct an FGOSimEnv positioned at the exact battle state described in `data`.

    "buffs" of a party, reserve or enemies entry lists what skills and NPs have put on that unit so far, see parse_buff.

    "remaining_waves" lists the enemies of the waves after the current one, in the format of "enemies". Waves that
    "total_waves" counts but nobody described get a weak placeholder enemy, so a lookahead underestimates them.

    "field_traits" is what the battlefield is, by Atlas trait name.

    "quest", a key of STORY_QUESTS, brings what no screen shows: skills, traits, NP and break effects of all enemies, the
    field, and whether Order Change is allowed. "enemies" then only says what state those of the current wave are in.

    `rich_obs` is the PolicyRunner's, for the model that is going to play it.
    """
    party_specs = data["party"]
    reserve_specs = data.get("reserve", [])
    all_servants = [_party_member(p) for p in (*party_specs, *reserve_specs)]

    wave_idx = max(0, int(data.get("wave", 1)) - 1)
    known = [[_enemy(e) for e in wave] for wave in (data["enemies"], *(data.get("remaining_waves") or ()))]
    total_waves = max(wave_idx + len(known), int(data.get("total_waves") or 0))
    quest = data.get("quest")
    rules = load_quest_rules(quest) if quest else {"field_traits": None, "disable_order_change": False}
    waves = load_quest(quest) if quest else [
        known[w - wave_idx]
        if 0 <= w - wave_idx < len(known)
        else [Enemy(name="더미", class_name="saber", max_hp=10000, atk=1000)]
        for w in range(total_waves)
    ]

    mc_key = data.get("mystic_code", "combat_uniform")
    env = FGOSimEnv(
        enable_logging=True,
        custom_party=all_servants,
        custom_waves=waves,
        mystic_code_key=mc_key,
        custom_field_traits=data.get("field_traits") or rules["field_traits"],
        disable_order_change=rules["disable_order_change"],
        rich_obs=rich_obs,
    )
    env.reset(seed=int(data.get("seed", 0)))
    eng = env.eng
    eng.wave_idx = wave_idx
    eng.turn = int(data.get("turn", 1))
    eng.stars = int(data.get("stars", 0))
    eng.target_idx = int(data.get("target_idx", 0))
    if quest:
        for en, e in zip(eng.enemies, data["enemies"]):  # "break_bars" are the ones left
            en.bars_broken = max(len(en.break_bars) - len(e.get("break_bars", en.break_bars)), 0)
            if en.bars_broken:
                en.max_hp = en.break_bars[en.bars_broken - 1]
    env.wave_initial_hp = max(1.0, sum(e.max_hp + sum(e.break_bars) for e in eng.enemies))  # reset() saw wave 1

    for s in eng.party:
        _age_ce_buffs(s, eng.turn - 1)
    for i, p in enumerate(party_specs):
        s = eng.party[i]
        _set_stats(s, p)
        _add_buffs(s, p)
        if "hp" in p:
            s.hp = int(p["hp"])
        if "np" in p:
            s.np = float(p["np"])
        if "cooldowns" in p:
            _set_cooldowns(s, p["cooldowns"])

    for i, r in enumerate(reserve_specs):
        if i < len(eng.reserve):
            s = eng.reserve[i]
            _set_stats(s, r)
            _add_buffs(s, r)
            if "hp" in r:
                s.hp = int(r["hp"])
            if "np" in r:
                s.np = float(r["np"])
            if "cooldowns" in r:
                _set_cooldowns(s, r["cooldowns"])

    for i, e in enumerate(data["enemies"]):
        en = eng.enemies[i]
        _add_buffs(en, e)
        en.hp = int(e.get("hp", en.max_hp))
        en.charge = int(e.get("charge", 0))

    # What the engine does whenever buffs come or go
    for s in (*eng.party, *eng.reserve):
        s.sync_np()
    eng._field_changes = any(b.effect_type in FIELD_EFFECTS for u in (*eng.party, *eng.reserve, *eng.enemies)
                             for b in u.buffs) or eng._field_changes
    eng._sync_field()
    eng._retype_hand()  # a hand in `data` already shows the changed cards

    if "master_cooldowns" in data and eng.mystic_code:
        eng.master_cooldowns = [int(cd) for cd in data["master_cooldowns"][: len(eng.mystic_code.skills)]]

    if "hand" in data and len(data["hand"]) == 5:
        eng.hand = [
            CommandCard(
                servant_idx=int(c["servant_idx"]),
                card_type=CARD_MAP[c["card"].upper()],
                stars=int(c.get("stars", 0)),
                deck_idx=i,
            )
            for i, c in enumerate(data["hand"])
        ]

    return env


SAMPLE_STATE: dict[str, Any] = {
    "turn": 4,
    "wave": 3,
    "total_waves": 3,
    "stars": 18,
    "target_idx": 0,
    "mystic_code": "combat_uniform",
    "master_cooldowns": [0, 0, 0],
    "party": [
        {"name": "artoria", "hp": 12800, "np": 85.0, "cooldowns": [0, 2, 0]},
        {"name": "zhuge_liang", "hp": 11500, "np": 40.0, "cooldowns": [0, 0, 0]},
        {"name": "cu_chulainn", "hp": 9600, "np": 60.0, "cooldowns": [0, 0, 3]},
    ],
    "reserve": [
        {"name": "altria_caster", "hp": 13500, "np": 0.0, "cooldowns": [0, 0, 0]},
        {"name": "heracles", "hp": 10327, "np": 0.0, "cooldowns": [0, 0, 0]},
        {"name": "mash", "hp": 12877, "np": 0.0, "cooldowns": [0, 0, 0]},
    ],
    "enemies": [
        {
            "name": "Moriarty",
            "class_name": "archer",
            "hp": 165000,
            "max_hp": 218960,
            "atk": 12500,
            "charge": 2,
            "charge_max": 3,
            "np_aoe": False,
            "break_bars": [177905, 128550],
        },
        {
            "name": "Enigma",
            "class_name": "assassin",
            "hp": 92000,
            "max_hp": 126537,
            "atk": 9500,
            "charge": 3,
            "charge_max": 3,
            "np_aoe": True,
            "break_bars": [173988],
        },
    ],
    "hand": [
        {"servant_idx": 0, "card": "B", "stars": 4},
        {"servant_idx": 2, "card": "Q", "stars": 3},
        {"servant_idx": 2, "card": "B", "stars": 2},
        {"servant_idx": 1, "card": "A", "stars": 1},
        {"servant_idx": 0, "card": "A", "stars": 0},
    ],
}


def resolve_default_model(explicit: str | None) -> str:
    if explicit:
        return explicit
    for cand in (
        "models/fgo_sim_ppo_v5_best.onnx",
        "models/fgo_sim_ppo_v4_best.onnx",
        "models/fgo_sim_ppo_v3_best.onnx",
        "models/fgo_sim_ppo_v2_best.onnx",
        "models/fgo_sim_ppo_best.onnx",
        "models/fgo_sim_ppo_v5_best.zip",
        "models/fgo_sim_ppo_v4_best.zip",
        "models/fgo_sim_ppo_v3_best.zip",
        "models/fgo_sim_ppo_v2_best.zip",
        "models/fgo_sim_ppo_best.zip",
    ):
        if os.path.exists(cand):
            return cand
    raise FileNotFoundError("No ONNX or PPO model found in models/. Run export_onnx.py or train.py first.")


def run_interactive(env: FGOSimEnv, runner: PolicyRunner, top_k: int) -> None:
    print("\n[대화형 실전 전투 어시스턴트] Enter=추천대로 1턴 진행 | q=종료")
    while env.eng.state == "ongoing":
        print_board(env)
        plan = recommend_turn(env, runner, top_k=top_k)
        print_plan(plan)
        cmd = input("\n명령 (Enter=추천 실행 / q=종료): ").strip().lower()
        if cmd == "q":
            break
        for step in plan:
            if env.eng.state != "ongoing":
                break
            _, _, terminated, truncated, _ = env.step(step["action"])
            if terminated or truncated:
                break
        if env.battle_log:
            print("\n".join(env.battle_log[-12:]))
    print(f"\n[종료] 최종 상태: {env.eng.state} (턴 {env.eng.turn})")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FGO Battle Advisor CLI (ONNX / MaskablePPO)")
    parser.add_argument("--model", type=str, default=None, help="Path to .onnx (default) or .zip model")
    parser.add_argument("--state", type=str, default=None, help="Path to battle state JSON file")
    parser.add_argument("--quest", type=str, default=None, help="Start interactive advisor on an Atlas quest JSON or a story quest key")
    parser.add_argument("--dump-template", type=str, default=None, help="Write a sample state JSON template and exit")
    parser.add_argument("--interactive", action="store_true", help="Run interactive turn-by-turn co-pilot")
    parser.add_argument("--top-k", type=int, default=3, help="Number of top alternatives to display per decision")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.dump_template:
        Path(args.dump_template).write_text(json.dumps(SAMPLE_STATE, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"샘플 전투 상태 템플릿 저장 완료: {args.dump_template}")
        return

    model_path = resolve_default_model(args.model)
    runner = PolicyRunner(model_path)
    print(f"[Advisor] Loaded {runner.backend.upper()} model: {model_path}")

    if args.state:
        data = json.loads(Path(args.state).read_text(encoding="utf-8"))
        env = build_env_from_state_dict(data, runner.rich_obs)
    elif args.quest:
        waves, rules = load_quest(args.quest), load_quest_rules(args.quest)
        party = [load_preset(k) for k in ("cu_chulainn", "zhuge_liang", "altria_caster", "artoria", "heracles", "mash")]
        env = FGOSimEnv(enable_logging=True, custom_party=party, custom_waves=waves,
                        custom_field_traits=rules["field_traits"], disable_order_change=rules["disable_order_change"],
                        rich_obs=runner.rich_obs)
        env.reset(seed=2010)
    else:
        env = build_env_from_state_dict(SAMPLE_STATE, runner.rich_obs)

    if args.interactive:
        run_interactive(env, runner, top_k=args.top_k)
    else:
        print_board(env)
        plan = recommend_turn(env, runner, top_k=args.top_k)
        print_plan(plan)


if __name__ == "__main__":
    main()
