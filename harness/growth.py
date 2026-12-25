"""Trismegistus' part: fight the next battle now, raise somebody first, or farm for it.

`trismegistus.py` has the model and says what its 212 inputs mean. This fills them in from the roster file and a battle, with
Sheba (`models/deck_net.onnx`) for the chances to win, and turns the answer into calls of the tools in `tools.py`. Nothing
here touches the game. The FGAgent app does the same in `fgagent/growth`, and both have to decide the same.

What it does not know, because no file of ours has it: which materials an ascension or a skill takes. Both are only offered
for servants whom the caller has seen to have everything (`ascendable`, `skillable`).
"""
from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .daily_quests import CLASSES, LEVELS
from .party_setup import cost_limit
from .roster_scanner import load_roster

MODELS = Path(__file__).resolve().parent.parent / "models"
PARTY_NET, GROWTH_NET = MODELS / "deck_net.onnx", MODELS / "trismegistus_mlp_v1.onnx"

# From when on the model has learned that there is enough of something (`sample_synthetic_state` in trismegistus.py)
MIN_EMBERS, LEVEL_QP, ASCENSION_QP, SKILL_QP = 10, 100_000, 300_000, 500_000
AP_UNKNOWN = 70  # half of what the model takes for full. It only matters whether that is enough for a quest
STEP, ASCENSIONS = 10, 4  # levels that an ascension adds, and how many there are
MAX_SKILL = 10
MIN_GAIN = 0.01  # raising somebody is worth it if the battle is won at least this much more often

Party = tuple[list[Any], list[str | None]]  # servants as orchestrator.Owned, and what they wear


@dataclass(frozen=True)
class GrowthStep:
    """What to do next, and with which tools."""
    action: str  # FIGHT, LEVEL_UP, SKILL_UP, FARM_EMBER, FARM_QP or FARM_MAT
    action_id: int
    servant: str | None  # name in the roster
    level: int | None  # of that servant now
    ascend: bool  # LEVEL_UP, but the level is at its limit
    win: float  # what Sheba expects of the best party now, 0..1
    strength: float
    gain: float  # how much more often it wins with that servant raised as far as possible
    calls: tuple[tuple[str, dict[str, Any]], ...]  # tools in this order
    by_hand: bool  # the last thing to press has no tool
    helps: bool  # False: raising that one hardly changes the battle, or there is enough of what would be farmed
    spends: tuple[str, ...]  # what the player has to allow in policy.spend
    classes: tuple[str, ...] = ()  # training grounds worth a visit, the best first. Not all are open every day

    def to_json(self) -> dict[str, Any]:
        return asdict(self) | {"calls": [{"tool": tool, "arguments": arguments} for tool, arguments in self.calls]}


@dataclass(frozen=True)
class Summon:
    """Something else that could be done before the next try. Trismegistus v1 has no action for it, so it never comes from
    `next_step`: whoever knows more than the model can choose it (`choose` of StoryRun, or an agent with the tools)."""
    action: str  # SUMMON_FP or SUMMON_SQ
    calls: tuple[tuple[str, dict[str, Any]], ...]
    spends: tuple[str, ...]
    pickup: tuple[int, ...] | None = None  # collection numbers of the servants with a higher chance. None: not known

    def to_json(self) -> dict[str, Any]:
        return asdict(self) | {"calls": [{"tool": tool, "arguments": arguments} for tool, arguments in self.calls]}


SUMMONS = (Summon("SUMMON_FP", (("open_summon", {}), ("roll_fp_summon", {"multis": 1})), ("friend_points",)),)


def summons(spend: Collection[str]) -> tuple[Summon, ...]:
    """The ones that the player allows with `policy.spend`."""
    return tuple(s for s in SUMMONS if set(s.spends) <= set(spend))


@lru_cache(maxsize=None)
def _session(path: Path) -> Any:
    from onnxruntime import InferenceSession, SessionOptions

    options = SessionOptions()
    options.intra_op_num_threads = 1
    return InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def decide(obs: np.ndarray, mask: np.ndarray) -> int:
    logits = _session(GROWTH_NET).run(["masked_logits"], {"obs": obs[None], "action_mask": mask[None]})[0][0]
    return int(np.argmax(logits))


def _rate(encoder: Any, parties: Sequence[Party]) -> np.ndarray:
    """(chance to win, strength) of each party."""
    from deck_builder import rated

    features = encoder.encode([([rated(o.servant) for o in who], ces) for who, ces in parties])
    net = _session(PARTY_NET)
    return net.run(None, {net.get_inputs()[0].name: features})[0]


def _best(ratings: np.ndarray) -> int:
    """As in `DeckPlanner.kt`: easy battles are all won and hard ones all lost, so the strength comes first."""
    return max(range(len(ratings)), key=lambda i: (ratings[i][1], ratings[i][0]))


def _with(party: Party, who: Any, raised: Any) -> list[Party]:
    """Ways to use a raised servant: where it stands already, and in every place of the front line. Craft essences stay."""
    import deck_builder as db

    members, ces = party
    old = next((i for i, o in enumerate(members) if o is who), None)
    ways = []
    for slot in ([] if old is None else [old]) + [i for i in range(min(db.FRONT_SIZE, len(members))) if i != old]:
        new = list(members)
        if old is not None:
            new[old] = members[slot]  # they change places
        new[slot] = raised
        ways.append((new, ces))
    return ways


def _level_limit(owned: Any, natural: int) -> int:
    """Up to which level it can be raised without another ascension."""
    limit = owned.spec.get("_max_level")
    if limit is None:  # not read from the game
        limit = next(cap for n in range(ASCENSIONS, -1, -1) if (cap := natural - n * STEP) >= min(owned.level, natural))
    return limit


def growth_state(roster: str | Path, quest_key: str, *, losses: int = 0, ap: int | None = None, apples: int = 0,
                 ascendable: Collection[int] = (), skillable: Collection[int] = (), materials_short: bool = False) -> Any:
    """What Trismegistus gets to see: a `trismegistus.GrowthState`. The arguments are those of `next_step`."""
    import deck_builder as db
    import deck_net
    import orchestrator as orc
    import trismegistus as tm
    from simulator import formulas as F
    from simulator.quests import load_quest, load_quest_rules

    try:
        waves, field = load_quest(quest_key), load_quest_rules(quest_key).get("field_traits", ())
    except (KeyError, OSError) as exc:
        raise ValueError(f"The simulator does not know the battle {quest_key}: {exc}") from exc
    data = load_roster(roster)
    account, ce_pool = orc.load_account(roster)
    if not account:
        raise ValueError("The account has no servant that the simulator knows")
    qp = (data.get("_resources") or {}).get("qp") or 0
    embers = sum(((data.get("_materials") or {}).get("embers") or {}).values())

    limit = cost_limit(known, without_last=True) if (known := data.get("_party_limit")) else None
    entries = [o.entry for o in account]
    genomes = db._seed_genomes(entries, ce_pool, [db._dps_score(o.servant, waves) for o in account],
                               [db._support_score(o.servant) for o in account])
    if limit:
        genomes = list(dict.fromkeys(g for genome in genomes if (g := db._affordable(genome, entries, limit))))
    if not genomes:
        raise ValueError(f"No party of this account fits the cost of {limit.limit}")
    parties: list[Party] = [([account[i] for i in who], list(ces)) for who, ces in genomes]
    encoder = deck_net.DeckEncoder(waves, field)
    ratings = _rate(encoder, parties)
    best = _best(ratings)
    party, (win, strength) = parties[best], map(float, ratings[best])

    # The party comes first, as in the lessons of the model, then those who gain the most
    others = [u.before for u in orc._candidates(account, waves, len(account)) if not any(u.before is o for o in party[0])]
    chosen = [*party[0], *others][: tm.CANDIDATE_SLOTS]

    def fits(way: Party) -> bool:
        return not limit or limit.fits([o.entry.key for o in way[0]], way[1])

    ways: list[Party] = []
    spans: list[tuple[range, range]] = []  # of each servant with more levels, and with better skills
    for owned in chosen:
        natural, skills = orc.NATURAL_LEVEL[owned.rarity], owned.servant.skill_levels
        found = []
        for raised in (
            replace(orc._grown(owned, level_scale=orc.level_to_scale(natural, owned.rarity), **{db.LOCKED: []}), level=natural)
            if owned.level < natural else None,  # ascending unlocks the skills
            orc._grown(owned, skill_levels=[MAX_SKILL] * 3) if min(skills) < MAX_SKILL else None,
        ):
            new = [way for way in _with(party, owned, raised) if fits(way)] if raised else []
            found.append(range(len(ways), len(ways) + len(new)))
            ways += new
        spans.append(tuple(found))
    raised_ratings = _rate(encoder, ways) if ways else np.zeros((0, 2))

    def gain(span: range) -> tuple[float, float]:
        """Of the chance to win and the strength. Nobody gets worse by it, and the model has never seen that."""
        if not span:
            return 0.0, 0.0
        now = raised_ratings[span.start + _best(raised_ratings[span.start : span.stop])]
        return max(float(now[0]) - win, 0.0), max(float(now[1]) - strength, 0.0)

    boss = max((e for wave in waves for e in wave), key=lambda e: e.max_hp + sum(e.break_bars))
    candidates = []
    for i, (owned, (by_level, by_skill)) in enumerate(zip(chosen, spans)):
        number, natural = db._source(owned.spec["name"])[1], orc.NATURAL_LEVEL[owned.rarity]
        cap, skills = _level_limit(owned, natural), owned.servant.skill_levels
        level_win, level_strength = gain(by_level)
        candidates.append(tm.CandidateState(
            servant_id=str(owned.spec["name"]), in_current_party=i < len(party[0]), rarity=owned.rarity, level=owned.level,
            natural_max_level=natural, ascension=min(max(ASCENSIONS - (natural - cap) // STEP, 0), ASCENSIONS),
            avg_skill_level=sum(skills) / len(skills), np_level=owned.servant.np_level,
            class_advantage=F.class_advantage(owned.servant.class_name, boss.class_name),
            delta_win_level=level_win, delta_score_level=level_strength, delta_win_skill=gain(by_skill)[0],
            can_level_now=owned.level < min(cap, natural) and embers >= MIN_EMBERS and qp >= LEVEL_QP,
            can_ascend_now=cap <= owned.level < natural and number in ascendable and qp >= ASCENSION_QP,
            can_skill_now=min(skills) < MAX_SKILL and number in skillable and qp >= SKILL_QP,
            is_support_role=owned.servant.noble_phantasm.damage_mult == 0))
    top = candidates[:6]
    return tm.GrowthState(
        current_win_rate=win, current_strength=strength, quest_total_hp=sum(e.max_hp + sum(e.break_bars) for w in waves for e in w),
        quest_waves=len(waves), quest_break_bars=sum(len(e.break_bars) for w in waves for e in w),
        quest_is_boss=bool(boss.break_bars) or "/" not in quest_key, qp=qp, embers=embers, ap=AP_UNKNOWN if ap is None else ap,
        usable_apples=apples, roster_size=len(account),
        avg_top6_lv_ratio=sum(min(c.level / c.natural_max_level, 1.0) for c in top) / len(top),
        has_ember_shortage=embers < MIN_EMBERS and any(c.level < c.natural_max_level for c in candidates),
        has_qp_shortage=qp < ASCENSION_QP, has_mat_shortage=materials_short, consecutive_losses=losses, candidates=tuple(candidates))


def next_step(roster: str | Path, quest_key: str, **known: Any) -> GrowthStep:
    """What to do for this battle. Raises ValueError if the battle or the account cannot be used.

    `losses`: how often it was lost since somebody was raised. `ap`: None = not known. `apples`: how many may be eaten.
    `ascendable`, `skillable`: collection numbers of servants who have the materials for it. `materials_short`: whether
    somebody of the party was seen to need more of them.
    """
    import trismegistus as tm

    state = growth_state(roster, quest_key, **known)
    return as_step(state, decide(*tm.encode_growth_state(state)))


def farm_level(state: Any) -> int:
    """The hardest daily quest for the party of this battle: at most as high as its servants are on average."""
    levels = [c.level for c in state.candidates if c.in_current_party] or [0]
    return max((n for n in LEVELS if n <= sum(levels) / len(levels)), default=LEVELS[0])


def as_step(state: Any, action: int) -> GrowthStep:
    import trismegistus as tm
    from servant_lookup import find_servant

    told = tm.decode_action(action, state.candidates)
    name = told["action"]
    who = state.candidates[told["slot"]] if "slot" in told else None
    ascend = name == "LEVEL_UP" and not who.can_level_now
    calls: list[tuple[str, dict[str, Any]]] = []
    classes: tuple[str, ...] = ()
    spends: tuple[str, ...] = ("ap",)
    if name == "FIGHT":
        calls = [("advance_story", {})]
    elif who:
        screen = "servant_skill" if name == "SKILL_UP" else "servant_ascension" if ascend else "servant_level"
        calls, spends = [("open_screen", {"screen": screen, "servant": who.servant_id, "level": who.level})], ("qp",)
        if screen == "servant_level":
            calls, spends = [*calls, ("enhance_servant_embers", {"rounds": 1})], ("embers", "qp")
    else:
        kind = {"FARM_EMBER": "embers", "FARM_QP": "qp", "FARM_MAT": "training"}[name]
        where: dict[str, Any] = {"kind": kind, "level": farm_level(state), "or_easier": True}
        if kind == "training":
            wanting = sorted((c for c in state.candidates if c.avg_skill_level < MAX_SKILL), key=lambda c: -c.delta_win_skill)
            found = dict.fromkeys(find_servant(c.servant_id).class_name for c in wanting)
            # The other classes have no training ground
            classes = tuple(c for c in found if c in CLASSES) or CLASSES[:1]
            where["class_name"] = classes[0]
        calls = [("open_daily_quest", where), ("run_farm", {"runs": 1})]
    gain = 0.0 if not who else who.delta_win_skill if name == "SKILL_UP" else who.delta_win_level
    # The model farms embers for a hard battle even if there are plenty, because nobody it could raise has levels left
    short = {"FARM_EMBER": state.has_ember_shortage, "FARM_QP": state.has_qp_shortage, "FARM_MAT": state.has_mat_shortage}
    return GrowthStep(
        action=name, action_id=action, servant=who and who.servant_id, level=who and who.level, ascend=ascend, win=state.current_win_rate,
        strength=state.current_strength, gain=gain, calls=tuple(calls), by_hand=ascend or name == "SKILL_UP",
        helps=gain >= MIN_GAIN if who else short.get(name, True), spends=spends, classes=classes)
