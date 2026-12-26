from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np
from gymnasium import spaces

from simulator import (
    BattleEngine,
    CRAFT_ESSENCES,
    CardChoice,
    CardType,
    Effect,
    EffectType as E,
    Enemy,
    MYSTIC_CODES,
    MysticCode,
    SERVANT_POOL,
    Servant,
    TargetType as T,
    equip_ce,
    load_servants,
)
from simulator import formulas as F
from simulator.engine import TurnResult
from simulator.replay import RecordingEngine
from simulator.servant_pool import _PRESETS, parse_servant, read_servant_data
from simulator.story_quests import StoryQuestSpec, sample_story_quest

from .rich_obs import RICH_DIM, rich_features


_ATLAS_CACHE: dict[str, list[Servant]] = {}
ATLAS_DEFAULT_PATH = Path("data/atlas_servants_60.json")
ATLAS_NA_PATH = Path("data/atlas_servants_na.json")
ATLAS_TRAIN_SPLIT = 45
ATLAS_NA_TRAIN_SPLIT = 360

TRAINING_CE_KEYS: tuple[str, ...] = (
    "kaleidoscope_mlb",
    "kaleidoscope",
    "golden_sumo",
    "aerial_drive",
    "black_grail_mlb",
    "imaginary_element_mlb",
    "fragment_of_2030_mlb",
    "prisma_cosmos_mlb",
    "holy_night_supper",
    "cranking",
    "traces_of_christmases_past",
    "ocean_flyer",
    "first_sunrise",
    "devilish_bodhisattva",
    "fondant_au_chocolat",
)
# What a "3dps_relay" mostly wears: every NP has to be ready once, without the big supports
STARTING_NP_CE_KEYS: tuple[str, ...] = tuple(key for key, ce in CRAFT_ESSENCES.items() if ce.starting_np > 0)
RELAY_CE_BIAS = 0.85

# Battlefields for `field_prob`, by Atlas trait name. Waterside maps are "fieldShore"; there is no "fieldWaterside".
TRAINING_FIELD_TRAITS: tuple[str, ...] = ("fieldSunlight", "fieldShore", "fieldCity", "fieldForest", "fieldBurning")

_WAVER = {("Zhuge Liang (Lord El-Melloi II)", "caster"), ("Zhuge Liang", "caster")}  # Atlas NA and preset name
# The classic farming systems, for the "1dps_system" parties of `meta_prob`: (NP card of the damage dealer, well-known
# supports, ally buffs of which any other support needs one on top of an NP charge). Supports come with their class,
# because the Berserker "Altria Caster" is a damage dealer.
META_ARCHETYPES: dict[str, tuple[CardType, set[tuple[str, str]], set[E]]] = {
    "buster": (CardType.BUSTER, _WAVER | {
        ("Koyanskaya of Light", "assassin"), ("Oberon", "pretender"), ("Merlin", "caster"),
    }, {E.BUSTER_UP, E.COOLDOWN_DOWN}),
    "arts": (CardType.ARTS, _WAVER | {
        ("Altria Caster", "caster"), ("Tamamo-no-Mae", "caster"), ("Xu Fu", "alterEgo"), ("Lady Avalon", "pretender"),
    }, {E.ARTS_UP}),
    "quick": (CardType.QUICK, _WAVER | {
        ("Scáthach-Skadi", "caster"), ("Scáthach-Skadi (Ruler)", "ruler"), ("Oberon", "pretender"),
    }, {E.QUICK_UP}),
}
# The party types of `meta_prob`
PARTY_ARCHETYPES: tuple[str, ...] = ("1dps_system", "2dps_multicore", "3dps_relay")
# Fit any NP card
_UNIVERSAL_SUPPORTS = _WAVER | {("Oberon", "pretender"), ("Helena Blavatsky", "caster"), ("Sima Yi (Reines)", "rider")}
# Worth an Order Change on the last turn: these and the ones made for the NP card of the system
_TOP_SUPPORTS = _UNIVERSAL_SUPPORTS.union(*(known for _, known, _ in META_ARCHETYPES.values()))
_BUDGET_SUPPORTS = {(name, "caster") for name in (
    "Hans Christian Andersen", "William Shakespeare", "Asclepius", "Paracelsus von Hohenheim", "Chen Gong")}
# Low rarity servants whose NP or skills cost a life and so make room for the reserve. Chen Gong's NP takes
# another ally in front instead of himself.
_RELAY_EXITS = {("Arash", "archer"), ("Habetrot", "rider"), ("Oda Nobukatsu", "archer"), ("Chen Gong", "caster")}
RELAY_EXIT_PROB = 0.4  # chance that one is in front for certain; as batteries they can also come by themselves
RELAY_MIN_CHARGE, MULTICORE_MIN_CHARGE = 20.0, 30.0  # NP % a dealer can give itself

# `newbie_prob`: the party of an account that has just started, against quests of the first chapters
NEWBIE_MAX_RARITY = 3
NEWBIE_MAX_LEVEL = 60
NEWBIE_LEVEL_SPREAD = 8  # how far the servants of one party are from each other, up and down
NEWBIE_MAX_SKILL_LEVEL = 4
NEWBIE_MAX_NP_LEVEL = 2
NEWBIE_SKILL_UNLOCKS = (1, 30, 50)  # servant level at which skill 1, 2 and 3 are there
NEWBIE_MASH_PROB = 0.5
MASH_NUMBER = 1  # collectionNo
# A locked skill keeps its place and never comes off cooldown. harness/state.py reports it with the same number.
LOCKED_COOLDOWN = 99
NEVER_STARS = 10_000  # what a locked skill needs, as in deck_builder.py
# As in orchestrator.py: stats grow about linearly from this share of the maximum at Lv.1 to the natural maximum level
NATURAL_LEVEL = {0: 65, 1: 60, 2: 65, 3: 70, 4: 80, 5: 90}
LEVEL_1_SHARE = {0: 0.19, 1: 0.19, 2: 0.183, 3: 0.183, 4: 0.163, 5: 0.15}
# (HP, ATK) at party level 1 and at NEWBIE_MAX_LEVEL, for a party of three. Set so that a simple rule (all skills, then
# NPs, then the hardest hitting cards) wins about 80% of the battles and random play about 60%.
NEWBIE_ENEMIES: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {
    "mob": ((2_000, 800), (15_000, 4_200)),
    "midboss": ((5_000, 1_100), (37_000, 6_000)),
    "boss": ((10_000, 1_450), (81_000, 8_000)),
}
NEWBIE_ENEMY_NAMES = {"mob": "잡몹", "midboss": "중보스", "boss": "보스"}

# Enemies per wave of quests that an AoE dealer alone is a poor fit for, with this chance for "2dps_multicore" parties
IRREGULAR_WAVES: tuple[tuple[int, int, int], ...] = ((1, 2, 1), (2, 1, 1), (1, 1, 3), (2, 1, 2), (1, 3, 1))
IRREGULAR_WAVE_PROB = 0.5

# `speed_clear_mode`: extra reward for a wave that falls to the 1st or 2nd card, since the other cards are never played.
# Small on purpose: it only decides between turns that are equally good otherwise.
FAST_CLEAR_BONUS: dict[int, float] = {1: 0.30, 2: 0.15}

_ALLY_TARGETS = frozenset({T.SELF, T.ONE_ALLY, T.ALL_ALLIES, T.OTHER_ALLIES, T.NOT_ONE_ALLY})
_LETHAL = frozenset({E.FORCE_DEATH, E.INSTANT_DEATH, E.HP_LOSS_LETHAL})


def _ally_effects(s: Servant) -> set[E]:
    """What the servant's skills give to any other ally."""
    return {
        ef.effect_type for sk in s.skills for ef in sk.effects
        if ef.target in (T.ONE_ALLY, T.ALL_ALLIES, T.OTHER_ALLIES) and ef.value > 0 and not ef.needs
    }


def get_meta_rosters(pool: list[Servant]) -> dict[str, tuple[list[int], list[int]]]:
    """Pool indices of the (damage dealers, supports) of each archetype; ones the pool has nobody for are left out."""
    given = [_ally_effects(s) for s in pool]
    rosters = {}
    for key, (card, known, buffs) in META_ARCHETYPES.items():
        supports = [
            i for i, s in enumerate(pool)
            if (s.name, s.class_name) in known or (E.NP_CHARGE in given[i] and given[i] & buffs)
        ]
        dealers = [
            i for i, s in enumerate(pool)
            if s.noble_phantasm.damage_mult > 0 and s.noble_phantasm.is_aoe and s.noble_phantasm.card_type is card
            and any(k != i for k in supports)
        ]
        if dealers:
            rosters[key] = dealers, supports
    return rosters


def _charge(s: Servant, *targets: T) -> float:
    """NP % that all skills of the servant together give to these targets."""
    return sum(ef.value for sk in s.skills for ef in sk.effects
               if ef.effect_type is E.NP_CHARGE and not ef.needs and ef.target in targets)


def get_core_rosters(pool: list[Servant]) -> dict[str, list[int]]:
    """Pool indices of the roles in "2dps_multicore" and "3dps_relay" parties."""
    def named(names: set[tuple[str, str]]) -> list[int]:
        return [i for i, s in enumerate(pool) if (s.name, s.class_name) in names]

    def dealers(aoe: bool, charge: float) -> list[int]:
        return [i for i, s in enumerate(pool) if s.noble_phantasm.damage_mult > 0 and s.noble_phantasm.is_aoe is aoe
                and _charge(s, T.SELF, T.ONE_ALLY, T.ALL_ALLIES) >= charge]

    charge_and_damage = [i for i, s in enumerate(pool) if _charge(s, T.ONE_ALLY, T.ALL_ALLIES, T.OTHER_ALLIES) >= 20
                         and _ally_effects(s) & {E.ATK_UP, E.NP_DMG_UP, E.POWER_UP, E.COOLDOWN_DOWN}]
    exits = named(_RELAY_EXITS)
    return {
        "aoe": dealers(True, MULTICORE_MIN_CHARGE),
        "st": dealers(False, MULTICORE_MIN_CHARGE),
        "universal": sorted({*named(_UNIVERSAL_SUPPORTS), *charge_and_damage}),
        "top": named(_TOP_SUPPORTS),
        "relay": sorted({*dealers(True, RELAY_MIN_CHARGE), *exits}),
        "exits": exits,
        "budget": named(_BUDGET_SUPPORTS),
    }


def get_servant_pool(pool_mode: str = "atlas_train", atlas_path: str | Path = ATLAS_DEFAULT_PATH) -> list[Servant]:
    """Return a list of Servant templates for the requested pool mode."""
    if pool_mode == "preset":
        return list(SERVANT_POOL.values())

    is_na = pool_mode.startswith("atlas_na_")
    path = ATLAS_NA_PATH if is_na else Path(atlas_path)
    if not path.exists():
        return list(SERVANT_POOL.values())

    cache_key = str(path.resolve())
    if cache_key not in _ATLAS_CACHE:
        _ATLAS_CACHE[cache_key] = load_servants(path)
    return _pool_part(_ATLAS_CACHE[cache_key], pool_mode)


def _pool_part(pool: list, pool_mode: str) -> list:
    """The servants of an Atlas file that belong to the pool mode."""
    if pool_mode == "atlas_train":
        return pool[:ATLAS_TRAIN_SPLIT]
    if pool_mode == "atlas_unseen":
        return pool[ATLAS_TRAIN_SPLIT:]
    if pool_mode == "atlas_all":
        return list(pool)
    if pool_mode == "atlas_na_train":
        return pool[:ATLAS_NA_TRAIN_SPLIT]
    if pool_mode == "atlas_na_unseen":
        return pool[ATLAS_NA_TRAIN_SPLIT:]
    if pool_mode == "atlas_na_all":
        return list(pool)
    raise ValueError(f"Unknown pool_mode: {pool_mode}")


@lru_cache(maxsize=None)
def get_newbie_records(pool_mode: str) -> tuple[tuple[dict, ...], dict | None]:
    """Atlas entries, for parse_servant, of (the servants in the pool that a new account can have, Mash if she is in it).

    Those are the ones up to NEWBIE_MAX_RARITY. Where fewer than a front line of them are known, the half of the pool with
    the lowest ATK takes their place.
    """
    path = ATLAS_NA_PATH if pool_mode.startswith("atlas_na_") else ATLAS_DEFAULT_PATH
    if pool_mode == "preset" or not path.exists():
        records = list(_PRESETS.values())
    else:
        records = _pool_part(read_servant_data(path), pool_mode)
    mash = next((d for d in records if d["collectionNo"] == MASH_NUMBER), None)
    others = [d for d in records if d is not mash]
    low = [d for d in others if d.get("rarity", NEWBIE_MAX_RARITY + 1) <= NEWBIE_MAX_RARITY]
    if len(low) < FRONT_SIZE:
        low = sorted(others, key=lambda d: d["atkMax"])[:max(FRONT_SIZE, len(others) // 2)]
    return tuple(low), mash


CARD_TO_IDX = {CardType.BUSTER: 0, CardType.ARTS: 1, CardType.QUICK: 2}
ENEMY_CLASSES = ("saber", "archer", "lancer", "rider", "caster", "assassin", "berserker")
ENEMY_ATTRS = ("human", "sky", "earth")

FRONT_SIZE = 3
RESERVE_SIZE = 3
NUM_SKILLS = 3
NUM_MASTER_SKILLS = 3
NUM_HAND_CARDS = 5
NUM_ENEMY_SLOTS = 3
MAX_WAVES = 3
MAX_TURNS = 30

# Action layout (Discrete 56):
#   0..26 : Servant skill (front 0..2 x skill 0..2 x ally_target 0..2)
#   27..35: Master skill  (master_skill 0..2 x ally_target 0..2)
#   36..44: Order Change  (front 0..2 x back 0..2)
#   45..47: Set Target    (enemy 0..2)
#   48..52: Command Card  (hand 0..4)
#   53..55: Noble Phantasm(front 0..2)
NUM_ACTIONS = 56

SKILL_FEAT_DIM = 14
FRONT_BASE_DIM = 12
NP_FEAT_DIM = 5
FRONT_DIM = FRONT_BASE_DIM + NP_FEAT_DIM + NUM_SKILLS * (1 + SKILL_FEAT_DIM)  # 12 + 5 + 45 = 62
RESERVE_DIM = 10
MASTER_SKILL_DIM = 1 + SKILL_FEAT_DIM  # 15
ENEMY_DIM = 9
HAND_DIM = 8

OBS_DIM = (
    10
    + FRONT_SIZE * FRONT_DIM
    + RESERVE_SIZE * RESERVE_DIM
    + NUM_MASTER_SKILLS * MASTER_SKILL_DIM
    + NUM_ENEMY_SLOTS * ENEMY_DIM
    + NUM_HAND_CARDS * HAND_DIM
)  # 10 + 186 + 30 + 45 + 27 + 40 = 338


def _effects_on_field(effects: Collection[Effect], field_traits: Collection[str]) -> Collection[Effect]:
    """The effects that do something on this battlefield: `effects` itself, not a copy, if that is all of them."""
    def works(ef: Effect) -> bool:
        return all(not wanted or any(t in field_traits for t in wanted) for wanted in (ef.needs_field, ef.while_field))

    for ef in effects:
        if (ef.needs_field or ef.while_field) and not works(ef):
            return tuple(ef for ef in effects if works(ef))
    return effects


def _encode_effects(
    effects: tuple[Effect, ...] | list[Effect], field_traits: Collection[str] | None = None,
) -> np.ndarray:
    """Compress a skill/NP's Effect list into a 14-dim normalized [0, 1] vector.

    `field_traits`: what the battlefield is; effects locked to another field are left out. None = count them all.
    """
    if field_traits is not None:
        effects = _effects_on_field(effects, field_traits)
    v = np.zeros(SKILL_FEAT_DIM, dtype=np.float32)
    options = [ef.choice for ef in effects if ef.choice is not None]
    for ef in effects:
        if ef.choice is not None and ef.choice != min(options):  # the engine takes one option, usually the first
            continue
        et = ef.effect_type
        val = float(ef.value)
        prob = min(float(ef.probability), 1.0)
        if ef.roll:  # a random branch
            prob *= ef.roll[1] - ef.roll[0]
        if et in (E.ATK_UP, E.NP_DMG_UP) or et.name == "POWER_UP":
            v[0] += val * prob
        elif et in (E.DEF_UP, E.DAMAGE_CUT):
            v[1] += (val / 2000.0 if et is E.DAMAGE_CUT else val) * prob
        elif et in (E.BUSTER_UP, E.ARTS_UP, E.QUICK_UP, E.EXTRA_UP):
            v[2] += val * prob
        elif et in (E.CRIT_DMG_UP, E.STAR_GAIN, E.STAR_REGEN, E.STAR_WEIGHT_UP, E.STAR_DROP_UP):
            scale = 30.0 if et in (E.STAR_GAIN, E.STAR_REGEN) else (5.0 if et is E.STAR_WEIGHT_UP else 1.0)
            v[3] += (val / scale if val else 0.5) * prob
        elif et in (E.NP_CHARGE, E.NP_REGEN, E.NP_GAIN_UP):
            scale = 100.0 if et in (E.NP_CHARGE, E.NP_REGEN) else 1.0
            v[4] += (val / scale) * prob
        elif et in (E.HEAL, E.HP_REGEN, E.MAX_HP_UP):
            v[5] += (val / 4000.0) * prob
        elif et in (E.EVADE, E.INVULN, E.SPECIAL_INVULN):
            v[6] = 1.0
        elif et in (E.TAUNT, E.GUTS):
            v[7] = 1.0
        elif et in (E.DEF_DOWN, E.ATK_DOWN) or "RESIST_DOWN" in et.name:
            v[8] += (val if val else 0.25) * prob
        elif et in (E.STUN, E.CHARM, E.SKILL_SEAL, E.NP_SEAL):
            v[9] = max(v[9], prob)
        elif et is E.CHARGE_DOWN and val > 0:
            v[10] = max(v[10], prob)
        elif et is E.COOLDOWN_DOWN and val > 0:
            # Shares v[10] with CHARGE_DOWN: that one targets enemies (v[13] = 1), this one never does
            v[10] = max(v[10], val / 3.0 * prob)

        if ef.target in (T.ALL_ALLIES, T.OTHER_ALLIES):
            v[11] = 1.0
        elif ef.target is T.ONE_ALLY:
            v[12] = 1.0
        elif ef.target in (T.ONE_ENEMY, T.ALL_ENEMIES):
            v[13] = 1.0

    return np.clip(v, 0.0, 1.0)


def _buff_sum(unit, effect_types: tuple[E, ...]) -> float:
    """Sum of the buffs that count right now, at what they are worth at the unit's current HP and states."""
    return sum(unit._worth(b) for b in unit.buffs if b.effect_type in effect_types and unit.active(b))


def _has_any_buff(unit, effect_types: tuple[E, ...]) -> bool:
    return any(b.effect_type in effect_types and unit.active(b) for b in unit.buffs)


class FGOSimEnv(gym.Env):
    """Gymnasium RL environment wrapping the real `simulator.BattleEngine`.

    Supports:
      - 6-servant parties (3 frontline + 3 reserve) sampled from real Atlas Academy servants
      - Mystic Codes (Chaldea Combat Uniform with Order Change, Chaldea default)
      - Manual enemy targeting, critical stars, class/attribute affinity, Overcharge
      - Farming party archetypes (`meta_prob`): 1-DPS systems, 2-DPS multi-core and 3-DPS relays (PARTY_ARCHETYPES)
      - New accounts (`newbie_prob`): 1-3 low rarity servants at Lv.1-60 without CEs or appends, in early story quests
      - Main story bosses (`story_boss_prob`) with their own battlefield, and without Order Change where the quest forbids it
      - Recording mode (`record_replay=True`) to export interactive HTML replays
    """

    metadata = {"render_modes": ["ansi"]}

    def __init__(
        self,
        max_turns: int = MAX_TURNS,
        enable_logging: bool = False,
        record_replay: bool = False,
        fixed_total_waves: int | None = None,
        fixed_party_keys: tuple[str, ...] | None = None,
        custom_party: list[Servant] | None = None,
        custom_waves: list[list[Enemy]] | None = None,
        pool_mode: str = "atlas_train",
        mystic_code_key: str = "combat_uniform",
        party_size: int = 6,
        break_bar_prob: float = 0.0,
        include_break_obs: bool = False,
        ce_prob: float = 0.0,
        speed_clear_mode: bool = False,
        append_prob: float = 0.0,
        farming_prob: float = 0.0,
        meta_prob: float = 0.0,
        field_prob: float = 0.0,
        story_boss_prob: float = 0.0,
        custom_field_traits: Collection[str] | None = None,
        disable_order_change: bool = False,
        newbie_prob: float = 0.0,
        rich_obs: bool = False,
    ) -> None:
        """`custom_field_traits` (instead of a random field) and `disable_order_change` go with `custom_waves`: see
        quests.load_quest_rules. Quests of `story_boss_prob` bring their own; it does nothing with `custom_waves`.

        `newbie_prob` does nothing with `custom_party` or `fixed_party_keys`. Its parties meet `custom_waves` if there are
        any and otherwise early story waves, never a quest of `story_boss_prob`."""
        super().__init__()
        self.max_turns = max_turns
        self.enable_logging = enable_logging
        self.record_replay = record_replay
        self.fixed_total_waves = fixed_total_waves
        self.fixed_party_keys = fixed_party_keys
        self.custom_party = custom_party
        self.custom_waves = custom_waves
        self.pool_mode = pool_mode
        self.mystic_code_key = mystic_code_key
        self.party_size = int(np.clip(party_size, 3, 6))
        self.break_bar_prob = float(np.clip(break_bar_prob, 0.0, 1.0))
        self.include_break_obs = include_break_obs
        self.rich_obs = rich_obs  # append the block of env/rich_obs.py
        self.ce_prob = float(np.clip(ce_prob, 0.0, 1.0))
        self.speed_clear_mode = speed_clear_mode
        self.append_prob = float(np.clip(append_prob, 0.0, 1.0))
        self.farming_prob = float(np.clip(farming_prob, 0.0, 1.0))
        self.meta_prob = float(np.clip(meta_prob, 0.0, 1.0))
        self.field_prob = float(np.clip(field_prob, 0.0, 1.0))
        self.story_boss_prob = float(np.clip(story_boss_prob, 0.0, 1.0))
        self.newbie_prob = float(np.clip(newbie_prob, 0.0, 1.0))
        self.newbie_level: float | None = None  # average level of the party of this battle, if it is one of `newbie_prob`
        self.custom_field_traits = custom_field_traits
        self.disable_order_change = disable_order_change
        self.story_quest_key: str | None = None  # the story quest of this battle, if it is one of `story_boss_prob`
        self.story_disable_order_change: bool = disable_order_change  # in this battle
        self.turns_in_wave: int = 0

        self.servant_pool: list[Servant] = get_servant_pool(pool_mode)
        self.meta_rosters = get_meta_rosters(self.servant_pool) if self.meta_prob > 0.0 else {}
        self.core_rosters = get_core_rosters(self.servant_pool) if self.meta_prob > 0.0 else {}
        self.party_archetypes = self._possible_archetypes()
        self.meta_archetype: str | None = None  # one of PARTY_ARCHETYPES; None = the party was not sampled as one
        self.meta_system: str | None = None  # "1dps_system" only: which of META_ARCHETYPES
        self.obs_dim = OBS_DIM + (NUM_ENEMY_SLOTS if include_break_obs else 0)
        self.base_obs_dim = self.obs_dim
        self.obs_dim += RICH_DIM if rich_obs else 0
        self.action_space = spaces.Discrete(NUM_ACTIONS)
        self.observation_space = spaces.Box(
            low=0.0, high=1.0, shape=(self.obs_dim,), dtype=np.float32
        )

        self.eng: BattleEngine = (
            RecordingEngine()
            if record_replay
            else BattleEngine(enable_logging=enable_logging)
        )
        self.selected_cards: list[CardChoice] = []
        self.target_switched_this_turn: bool = False
        self.wave_initial_hp: float = 1.0
        self.battle_log: list[str] = []
        self.terminated: bool = False
        self.truncated: bool = False
        self.party_names: list[str] = []

    def _possible_archetypes(self) -> tuple[str, ...]:
        """The PARTY_ARCHETYPES that the servant pool has enough servants for."""
        if not self.core_rosters:
            return ()
        r = self.core_rosters
        possible = {
            "1dps_system": bool(self.meta_rosters),
            "2dps_multicore": bool(r["aoe"]) and len(r["aoe"]) + len(r["st"]) >= 2 and len(r["universal"]) >= 3,
            "3dps_relay": len(r["relay"]) >= FRONT_SIZE + 1,
        }
        return tuple(a for a in PARTY_ARCHETYPES if possible[a])

    def _sample_party(self) -> list[Servant]:
        self.meta_archetype = self.meta_system = self.newbie_level = None
        if (self.newbie_prob > 0.0 and self.custom_party is None and self.fixed_party_keys is None
                and self.np_random.random() < self.newbie_prob):
            return self._sample_newbie_party()  # without CEs and appends
        if self.custom_party is not None:
            party = list(self.custom_party)
        elif self.fixed_party_keys is not None:
            party = [SERVANT_POOL[k] for k in self.fixed_party_keys]
        elif self.party_archetypes and self.np_random.random() < self.meta_prob:
            party = self._sample_meta_party()
        else:
            k = min(self.party_size, len(self.servant_pool))
            idxs = self.np_random.choice(len(self.servant_pool), size=k, replace=False)
            party = [self.servant_pool[int(i)] for i in idxs]

        if self.ce_prob > 0.0:
            equipped: list[Servant] = []
            for slot, s in enumerate(party):
                if s.ce is None and self.np_random.random() < self.ce_prob:
                    keys = TRAINING_CE_KEYS
                    if (self.meta_archetype == "3dps_relay" and slot <= FRONT_SIZE  # the front and the first reserve
                            and self.np_random.random() < RELAY_CE_BIAS):
                        keys = STARTING_NP_CE_KEYS
                    ce_key = keys[int(self.np_random.integers(len(keys)))]
                    s = equip_ce(s, CRAFT_ESSENCES[ce_key])
                equipped.append(s)
            party = equipped

        if self.append_prob > 0.0:
            party = [self._roll_appends(s) for s in party]
        return party

    def _sample_newbie_party(self) -> list[Servant]:
        """1-3 servants of about the same level, often with Mash."""
        rng = self.np_random
        low, mash = get_newbie_records(self.pool_mode)
        size = int(rng.integers(1, FRONT_SIZE + 1))
        records = []
        if mash is not None and rng.random() < NEWBIE_MASH_PROB:
            size = max(size, 2)
            records.append(mash)
        picked = rng.choice(len(low), size=min(size - len(records), len(low)), replace=False)
        records += [low[int(i)] for i in picked]

        around, levels, party = int(rng.integers(1, NEWBIE_MAX_LEVEL + 1)), [], []
        for i in rng.permutation(len(records)):
            level = around + int(rng.integers(-NEWBIE_LEVEL_SPREAD, NEWBIE_LEVEL_SPREAD + 1))
            level = int(np.clip(level, 1, NEWBIE_MAX_LEVEL))
            levels.append(level)
            party.append(self._raise_newbie(records[int(i)], level))
        self.newbie_level = sum(levels) / len(levels)
        return party

    def _raise_newbie(self, record: dict, level: int) -> Servant:
        rng = self.np_random
        unlocked = sum(level >= needed for needed in NEWBIE_SKILL_UNLOCKS)
        skill_levels = [int(lv) for lv in rng.integers(1, NEWBIE_MAX_SKILL_LEVEL + 1, size=NUM_SKILLS)]
        rarity = record.get("rarity", NEWBIE_MAX_RARITY)
        first = LEVEL_1_SHARE[rarity]
        s = parse_servant(
            record, np_level=int(rng.integers(1, NEWBIE_MAX_NP_LEVEL + 1)),
            skill_levels=skill_levels[:unlocked] + [1] * (NUM_SKILLS - unlocked),
            level_scale=first + (1 - first) * (level - 1) / (NATURAL_LEVEL[rarity] - 1),
        )
        # No number of stars is enough for a locked skill, as in deck_builder
        return replace(s, skills=tuple(
            sk if k < unlocked else replace(sk, min_stars=NEVER_STARS) for k, sk in enumerate(s.skills)))

    def _sample_meta_party(self) -> list[Servant]:
        """One of PARTY_ARCHETYPES: its core in front and in the first reserve slot, everyone else random."""
        rng = self.np_random
        self.meta_archetype = self.party_archetypes[int(rng.integers(len(self.party_archetypes)))]
        front, first_reserve = {
            "1dps_system": self._pick_system, "2dps_multicore": self._pick_multicore, "3dps_relay": self._pick_relay,
        }[self.meta_archetype]()
        reserve = [] if first_reserve is None or self.party_size <= FRONT_SIZE else [first_reserve]
        others = [i for i in range(len(self.servant_pool)) if i not in front and i not in reserve]
        rest = rng.choice(others, size=min(self.party_size - len(front) - len(reserve), len(others)), replace=False)
        gap = FRONT_SIZE - len(front)
        # Shuffled, so that the policy does not learn to expect the damage dealer in one slot
        front = rng.permutation([*front, *rest[:gap]])
        return [self.servant_pool[int(i)] for i in (*front, *reserve, *rest[gap:])]

    def _pick(self, *rosters: Collection[int], but: Collection[int] = ()) -> int | None:
        """Somebody from the first roster that has anyone who is not in `but`; None if no roster does."""
        for roster in rosters:
            if left := [i for i in roster if i not in but]:
                return int(self.np_random.choice(left))
        return None

    def _pick_system(self) -> tuple[list[int], int | None]:
        """A Buster, Arts or Quick system: an AoE damage dealer and 1-2 supports, another one for Order Change."""
        rng = self.np_random
        self.meta_system = list(self.meta_rosters)[int(rng.integers(len(self.meta_rosters)))]
        dealers, supports = self.meta_rosters[self.meta_system]
        dealer = int(rng.choice(dealers))
        # The same support can come twice: the player's own and a friend's, as in double Koyanskaya or double Skadi
        helpers = rng.choice([i for i in supports if i != dealer], size=int(rng.integers(1, 3)))
        front = [dealer, *(int(i) for i in helpers)]
        known = META_ARCHETYPES[self.meta_system][1] | _UNIVERSAL_SUPPORTS
        top = [i for i in self.core_rosters["top"]
               if (self.servant_pool[i].name, self.servant_pool[i].class_name) in known]
        return front, self._pick(top, supports, self.core_rosters["universal"], but=front)

    def _pick_multicore(self) -> tuple[list[int], int | None]:
        """Two damage dealers that charge themselves, one of them AoE, and 1-2 supports that suit any NP card."""
        r = self.core_rosters
        front = [self._pick(r["aoe"])]
        kinds = (r["st"], r["aoe"]) if self.np_random.random() < 0.6 else (r["aoe"], r["st"])
        front.append(self._pick(*kinds, but=front))
        front.append(self._pick(r["universal"], but=front))  # there are three, so one is always left
        second = self._pick(r["universal"], but=front) if self.np_random.random() < 0.5 else None
        return front, second

    def _pick_relay(self) -> tuple[list[int], int | None]:
        """Three dealers with their own NP charge, or an NP that costs their life, and a fourth or a cheap support."""
        r = self.core_rosters
        front: list[int] = []
        if r["exits"] and self.np_random.random() < RELAY_EXIT_PROB:
            front.append(self._pick(r["exits"]))
        while len(front) < FRONT_SIZE:
            front.append(self._pick(r["relay"], but=front))
        fourth = (r["relay"],) if self.np_random.random() < 0.5 else (r["budget"], r["universal"], r["relay"])
        return front, self._pick(*fourth, but=front)

    def _roll_appends(self, s: Servant) -> Servant:
        """Unlock Append 2 (level 10) and Append 5 (level 1-10), each with chance append_prob, where still locked."""
        if s.append2_level == 0 and self.np_random.random() < self.append_prob:
            s = replace(s, append2_level=10)
        if s.append5_level == 0 and self.np_random.random() < self.append_prob:
            s = replace(s, append5_level=int(self.np_random.integers(1, 11)))
        return s

    def _make_enemy(self, kind: str, idx: int, cls: str, farming: bool = False) -> Enemy:
        attr = ENEMY_ATTRS[int(self.np_random.integers(len(ENEMY_ATTRS)))]
        if kind == "mob":
            hp = int(self.np_random.integers(18000, 32001) if farming else self.np_random.integers(32000, 48001))
            atk = int(self.np_random.integers(5500, 7501) if farming else self.np_random.integers(7200, 9201))
            return Enemy(
                name=f"잡몹{idx + 1}({cls})",
                class_name=cls,
                attribute=attr,
                max_hp=hp,
                atk=atk,
                charge_max=3,
            )
        if kind == "midboss":
            hp = int(self.np_random.integers(45000, 75001) if farming else self.np_random.integers(85000, 120001))
            atk = int(self.np_random.integers(8000, 10001) if farming else self.np_random.integers(10000, 12501))
            return Enemy(
                name=f"중보스({cls})",
                class_name=cls,
                attribute=attr,
                max_hp=hp,
                atk=atk,
                charge_max=3,
            )
        # boss
        hp = int(self.np_random.integers(90000, 145001) if farming else self.np_random.integers(170000, 240001))
        atk = int(self.np_random.integers(9500, 12001) if farming else self.np_random.integers(12500, 15501))
        break_bars: tuple[int, ...] = ()
        if not farming and self.break_bar_prob > 0.0 and self.np_random.random() < self.break_bar_prob:
            bar1 = int(hp * 0.55)
            bar2 = int(hp * 0.65)
            hp, break_bars = bar1, (bar2,)
        return Enemy(
            name=f"보스({cls})",
            class_name=cls,
            attribute=attr,
            max_hp=hp,
            atk=atk,
            charge_max=3,
            np_aoe=True,
            break_bars=break_bars,
        )

    def _generate_waves(self) -> list[list[Enemy]]:
        if self.fixed_total_waves is not None:
            total = int(np.clip(self.fixed_total_waves, 1, MAX_WAVES))
        else:
            total = int(self.np_random.integers(1, MAX_WAVES + 1))

        farming = self.farming_prob > 0.0 and self.np_random.random() < self.farming_prob

        # Pick 1-2 dominant classes per quest (authentic FGO quest feel)
        quest_classes = [
            ENEMY_CLASSES[int(i)]
            for i in self.np_random.choice(len(ENEMY_CLASSES), size=2, replace=False)
        ]

        if (farming and self.meta_archetype == "2dps_multicore" and self.fixed_total_waves in (None, MAX_WAVES)
                and self.np_random.random() < IRREGULAR_WAVE_PROB):
            counts = IRREGULAR_WAVES[int(self.np_random.integers(len(IRREGULAR_WAVES)))]
            return self._irregular_waves(counts, quest_classes)

        waves: list[list[Enemy]] = []
        for w in range(total):
            is_final = w == total - 1
            enemies: list[Enemy] = []
            if is_final:
                enemies.append(self._make_enemy("boss", 0, quest_classes[0], farming=farming))
                extra = int(self.np_random.integers(0, 3))
                for i in range(extra):
                    enemies.append(self._make_enemy("mob", i, quest_classes[i % len(quest_classes)], farming=farming))
            elif w == 0 and total == 3:
                n_mobs = int(self.np_random.integers(2, 4))
                for i in range(n_mobs):
                    enemies.append(self._make_enemy("mob", i, quest_classes[i % len(quest_classes)], farming=farming))
            else:
                if self.np_random.random() < 0.65:
                    enemies.append(self._make_enemy("midboss", 0, quest_classes[0], farming=farming))
                    extra = int(self.np_random.integers(1, 3))
                    for i in range(extra):
                        enemies.append(self._make_enemy("mob", i, quest_classes[1], farming=farming))
                else:
                    n_mobs = int(self.np_random.integers(2, 4))
                    for i in range(n_mobs):
                        enemies.append(self._make_enemy("mob", i, quest_classes[i % len(quest_classes)], farming=farming))
            waves.append(enemies)
        return waves

    def _generate_newbie_waves(self, party_size: int) -> list[list[Enemy]]:
        """1-3 waves as in the first chapters of the story, as strong as the level and size of the party allow for."""
        rng = self.np_random
        total = (int(rng.integers(1, MAX_WAVES + 1)) if self.fixed_total_waves is None
                 else int(np.clip(self.fixed_total_waves, 1, MAX_WAVES)))
        quest_classes = [ENEMY_CLASSES[int(i)] for i in rng.choice(len(ENEMY_CLASSES), size=2, replace=False)]
        progress = float(np.clip((self.newbie_level - 1) / (NEWBIE_MAX_LEVEL - 1) + rng.uniform(-0.08, 0.08), 0.0, 1.0))
        crowd = (min(party_size, FRONT_SIZE) + 2) / (FRONT_SIZE + 2)  # one servant alone still faces 60%

        def enemy(kind: str, idx: int) -> Enemy:
            low, high = NEWBIE_ENEMIES[kind]
            hp, atk = (a + (b - a) * progress for a, b in zip(low, high))
            cls = quest_classes[idx % 2]
            return Enemy(
                name=f"{NEWBIE_ENEMY_NAMES[kind]}{idx + 1}({cls})", class_name=cls,
                attribute=ENEMY_ATTRS[int(rng.integers(len(ENEMY_ATTRS)))],
                max_hp=int(hp * crowd * rng.uniform(0.8, 1.2)), atk=int(atk * crowd * rng.uniform(0.85, 1.15)),
                charge_max=int(rng.integers(3, 6)), np_aoe=kind == "boss" and rng.random() < 0.5,
            )

        waves = []
        for w in range(total):
            leader = "boss" if w == total - 1 else "midboss" if rng.random() < 0.3 else "mob"
            count = int(rng.integers(1, (3 if leader == "mob" else party_size) + 1))
            waves.append([enemy(leader if i == 0 else "mob", i) for i in range(count)])
        return waves

    def _irregular_waves(self, counts: tuple[int, ...], quest_classes: list[str]) -> list[list[Enemy]]:
        """Farming waves with this many enemies. Whoever stands alone is a midboss, and the last wave has the boss."""
        waves = []
        for w, count in enumerate(counts):
            if w == len(counts) - 1:
                leader = "boss"
            else:
                leader = "midboss" if count == 1 or self.np_random.random() < 0.5 else "mob"
            waves.append([self._make_enemy(leader if i == 0 else "mob", i, quest_classes[i % len(quest_classes)],
                                           farming=True) for i in range(count)])
        return waves

    def _sample_field(self) -> tuple[str, ...]:
        """1-2 traits of the battlefield with chance field_prob, otherwise none."""
        if self.field_prob <= 0.0 or self.np_random.random() >= self.field_prob:
            return ()
        picked = self.np_random.choice(len(TRAINING_FIELD_TRAITS), size=int(self.np_random.integers(1, 3)), replace=False)
        return tuple(TRAINING_FIELD_TRAITS[int(i)] for i in picked)

    def _sample_story_quest(self) -> StoryQuestSpec | None:
        if self.custom_waves is not None or self.newbie_level is not None or self.story_boss_prob <= 0.0 or self.np_random.random() >= self.story_boss_prob:
            return None
        return sample_story_quest(self.np_random)

    def reset(
        self,
        *,
        seed: int | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        super().reset(seed=seed)

        party = self._sample_party()
        story = self._sample_story_quest()
        self.story_quest_key = story.key if story else None
        self.story_disable_order_change = self.disable_order_change or bool(story and story.disable_order_change)
        if story:
            waves = story.build_waves()
        else:
            waves = self.custom_waves
            if waves is None:
                waves = self._generate_waves() if self.newbie_level is None else self._generate_newbie_waves(len(party))
        mc: MysticCode | None = MYSTIC_CODES.get(self.mystic_code_key)
        eng_seed = int(self.np_random.integers(0, 2**31 - 1))

        if story:
            field = story.field_traits  # the real battlefield of the boss, never a random one
        elif self.custom_field_traits is not None:
            field = self.custom_field_traits
        else:
            field = self._sample_field()  # rolled last, so that a seed gives the same party and waves with and without it
        self.eng.reset(party, waves, seed=eng_seed, mystic_code=mc, field_traits=field)
        if self.newbie_level is not None:
            for s in self.eng.party:
                for k, sk in enumerate(s.skills):
                    if sk.min_stars >= NEVER_STARS:
                        s.cooldowns[k] = LOCKED_COOLDOWN
        self.party_names = [s.name for s in party]
        self.selected_cards = []
        self.target_switched_this_turn = False
        self.turns_in_wave = 0
        self.wave_initial_hp = max(1.0, sum(e.max_hp + sum(e.break_bars) for e in self.eng.enemies))
        self.battle_log = []
        self.terminated = False
        self.truncated = False

        if self.enable_logging:
            front_str = ", ".join(f"{s.name}({s.class_name})" for s in self.eng.party)
            res_str = ", ".join(f"{s.name}({s.class_name})" for s in self.eng.reserve)
            self.battle_log.append(
                f"=== 전투 시작 (총 {len(self.eng.waves)} 웨이브) | 전열: [{front_str}] | 후열: [{res_str}] ==="
            )

        return self._get_obs(), self._get_info()

    def action_masks(self) -> np.ndarray:
        mask = np.zeros(NUM_ACTIONS, dtype=bool)
        if self.terminated or self.truncated or self.eng.state != "ongoing":
            mask[48] = True
            return mask

        valid = self.eng.get_valid_actions()

        if len(self.selected_cards) == 0:
            # Servant skills (0..26)
            for s_idx, sk_idx, ally_idx in valid["skills"]:
                if s_idx < FRONT_SIZE and sk_idx < NUM_SKILLS:
                    a_slot = 0 if ally_idx is None else ally_idx
                    if a_slot < FRONT_SIZE:
                        mask[s_idx * 9 + sk_idx * 3 + a_slot] = True

            # Master skills (27..35)
            for sk_idx, ally_idx in valid["master_skills"]:
                if sk_idx < NUM_MASTER_SKILLS:
                    a_slot = 0 if ally_idx is None else ally_idx
                    if a_slot < FRONT_SIZE:
                        mask[27 + sk_idx * 3 + a_slot] = True

            # Order changes (36..44)
            if not self.story_disable_order_change:
                for f_idx, b_idx in valid["order_changes"]:
                    if f_idx < FRONT_SIZE and b_idx < RESERVE_SIZE:
                        mask[36 + f_idx * 3 + b_idx] = True

            # Target switches (45..47)
            if not self.target_switched_this_turn:
                for (e_idx,) in valid["targets"]:
                    if e_idx < NUM_ENEMY_SLOTS and e_idx != self.eng.target_idx:
                        mask[45 + e_idx] = True

        # Cards (48..52) & NPs (53..55)
        for choice in valid["cards"]:
            if choice in self.selected_cards:
                continue
            if choice.kind == "card" and choice.index < NUM_HAND_CARDS:
                mask[48 + choice.index] = True
            elif choice.kind == "np" and choice.index < FRONT_SIZE:
                mask[53 + choice.index] = True

        if not mask.any():
            mask[48] = True
        return mask

    def _execute_cards(self) -> tuple[TurnResult, int]:
        """Play the selected cards. Also tells how many servants fell to an effect of their own side: Arash's NP, or
        Habetrot's third skill when its time is up.

        The engine only reports who is dead afterwards, and a servant with Guts can survive its sacrifice and then fall
        to an enemy, so the effects are watched while they are applied.
        """
        eng = self.eng
        apply_effects = eng._apply_effects
        sacrificed: set[int] = set()

        def watched(effects, actor, allies, *args, **kwargs):
            if allies is not eng.party or not any(
                    ef.effect_type in _LETHAL and ef.target in _ALLY_TARGETS for ef in effects):
                return apply_effects(effects, actor, allies, *args, **kwargs)
            standing = [s for s in eng.party if s.alive]
            stars = apply_effects(effects, actor, allies, *args, **kwargs)
            sacrificed.update(id(s) for s in standing if not s.alive)
            return stars

        eng._apply_effects = watched  # on this engine only, and only for this turn
        try:
            result = eng.execute_cards(self.selected_cards)
        finally:
            del eng._apply_effects
        return result, len(sacrificed)

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        action = int(action)
        mask = self.action_masks()
        if not mask[action]:
            raise ValueError(f"Invalid action {action} selected under current mask.")

        reward = 0.0
        terminated = False
        truncated = False

        if action < 27:
            s_idx = action // 9
            rem = action % 9
            sk_idx = rem // 3
            a_slot = rem % 3
            skill = self.eng.party[s_idx].skills[sk_idx]
            needs_ally = any(ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for ef in skill.effects)
            if self.speed_clear_mode:
                tgt_unit = self.eng.party[a_slot] if needs_ally else self.eng.party[s_idx]
                has_np_charge = any(ef.effect_type is E.NP_CHARGE for ef in skill.effects)
                has_cd_down = any(ef.effect_type is E.COOLDOWN_DOWN for ef in skill.effects)
                if has_np_charge and needs_ally and tgt_unit.np >= tgt_unit.max_np:
                    reward -= 0.2
                if has_cd_down and all(cd == 0 for cd in tgt_unit.cooldowns):
                    reward -= 0.2
            self.eng.use_skill(s_idx, sk_idx, a_slot if needs_ally else None)
        elif action < 36:
            rem = action - 27
            sk_idx = rem // 3
            a_slot = rem % 3
            skill = self.eng.mystic_code.skills[sk_idx]
            needs_ally = any(ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for ef in skill.effects)
            self.eng.use_master_skill(sk_idx, a_slot if needs_ally else None)
        elif action < 45:
            rem = action - 36
            f_idx = rem // 3
            b_idx = rem % 3
            self.eng.order_change(f_idx, b_idx)
        elif action < 48:
            e_idx = action - 45
            self.eng.set_target(e_idx)
            self.target_switched_this_turn = True
        elif action < 53:
            self.selected_cards.append(CardChoice("card", action - 48))
        else:
            self.selected_cards.append(CardChoice("np", action - 53))

        if len(self.selected_cards) == 3:
            allies_before = sum(1 for s in (*self.eng.party, *self.eng.reserve) if s.alive)
            enemies_before = sum(1 for e in self.eng.enemies if e.alive)
            bars_before = sum(e.break_bars_remaining for e in self.eng.enemies if e.alive)
            wave_hp_denom = self.wave_initial_hp

            res, sacrifices = self._execute_cards()
            self.selected_cards = []
            self.target_switched_this_turn = False
            self.turns_in_wave += 1

            if self.enable_logging and res.log:
                self.battle_log.append(f"\n[Turn {res.turn} | Wave {res.wave + 1}/{len(self.eng.waves)}]")
                self.battle_log.extend("  " + line for line in res.log)

            # Shaping reward
            reward += 0.6 * min(res.total_damage / wave_hp_denom, 1.5)
            if res.wave_cleared:
                kills = enemies_before
                reward += 1.0 * kills + 3.0
                if self.speed_clear_mode:
                    if self.turns_in_wave == 1:
                        reward += 2.5  # 1-turn wave clear bonus
                    reward += FAST_CLEAR_BONUS.get(res.cards_executed, 0.0)
                self.turns_in_wave = 0
                if self.eng.state == "ongoing":
                    self.wave_initial_hp = max(1.0, sum(e.max_hp + sum(e.break_bars) for e in self.eng.enemies))
            else:
                enemies_after = sum(1 for e in self.eng.enemies if e.alive)
                bars_after = sum(e.break_bars_remaining for e in self.eng.enemies if e.alive)
                kills = max(0, enemies_before - enemies_after)
                bars_broken = max(0, bars_before - bars_after)
                reward += 1.0 * kills + 0.8 * bars_broken

            allies_after = sum(1 for s in (*self.eng.party, *self.eng.reserve) if s.alive)
            deaths = max(0, allies_before - allies_after - sacrifices)  # giving up a servant on purpose is no mistake
            if deaths > 0:
                reward -= 1.5 * deaths

            if self.eng.state == "win":
                speed_bonus = max(0.0, (self.max_turns - res.turn) * (0.45 if self.speed_clear_mode else 0.25))
                if self.speed_clear_mode:
                    # A turn per wave, and one more for each break bar: damage does not carry over to the next bar
                    min_possible_turns = len(self.eng.waves) + sum(len(e.break_bars) for w in self.eng.waves for e in w)
                    if res.turn <= min_possible_turns:
                        speed_bonus += 14.0  # Perfect clear (e.g. 3W 3T, 2W 2T, a boss with 2 break bars in 3T)
                    elif res.turn == min_possible_turns + 1:
                        speed_bonus += 7.0
                reward += 18.0 + speed_bonus
                self.terminated = True
                terminated = True
            elif self.eng.state == "lose":
                reward -= 12.0
                self.terminated = True
                terminated = True
            else:
                reward -= 0.65 if self.speed_clear_mode else 0.3
                if self.eng.turn > self.max_turns:
                    reward -= 10.0
                    self.truncated = True
                    truncated = True

        return self._get_obs(), float(reward), terminated, truncated, self._get_info()

    def _get_obs(self) -> np.ndarray:
        obs = np.zeros(self.base_obs_dim, dtype=np.float32)
        eng = self.eng
        # `_encode_effects` gets the effects already filtered, and no field: lookahead.py runs this method with a version
        # of it that takes the effects alone and caches them, while the field can change during a battle.
        field_now = eng.field_traits
        idx = 0

        # Current target enemy (for class advantage features)
        tgt_enemy = eng.enemies[eng.target_idx] if (eng.enemies and 0 <= eng.target_idx < len(eng.enemies)) else None
        tgt_class = tgt_enemy.class_name if tgt_enemy is not None else "shielder"

        # 1. Global State (10 dims)
        total_w = len(eng.waves)
        rem_w = max(0, total_w - (eng.wave_idx + 1))
        obs[idx] = (eng.wave_idx + 1) / float(MAX_WAVES)
        obs[idx + 1] = total_w / float(MAX_WAVES)
        obs[idx + 2] = rem_w / float(MAX_WAVES)
        obs[idx + 3] = min(eng.turn, self.max_turns) / float(self.max_turns)
        obs[idx + 4] = np.clip(eng.stars / 50.0, 0.0, 1.0)
        obs[idx + 5] = len(self.selected_cards) / 3.0
        if len(self.selected_cards) > 0:
            c0 = self.selected_cards[0]
            ct = eng.hand[c0.index].card_type if c0.kind == "card" else eng.party[c0.index].noble_phantasm.card_type
            if ct in CARD_TO_IDX:
                obs[idx + 6 + CARD_TO_IDX[ct]] = 1.0
        obs[idx + 9] = 1.0 if not self.story_disable_order_change and eng.get_valid_order_changes() else 0.0
        idx += 10

        # 2. Frontline Servants (3 x 62 = 186 dims)
        for s_i in range(FRONT_SIZE):
            if s_i < len(eng.party) and eng.party[s_i].alive:
                s = eng.party[s_i]
                obs[idx] = 1.0
                obs[idx + 1] = np.clip(s.hp / max(1, s.max_hp), 0.0, 1.0)
                obs[idx + 2] = np.clip(s.atk / 15000.0, 0.0, 1.0)
                obs[idx + 3] = np.clip(s.np / 100.0, 0.0, 1.0)
                obs[idx + 4] = 1.0 if s.np >= F.FULL_NP else 0.0
                obs[idx + 5] = np.clip(F.class_advantage(s.class_name, tgt_class) / 2.0, 0.0, 1.0)
                obs[idx + 6] = np.clip(_buff_sum(s, (E.ATK_UP, E.NP_DMG_UP)) / 1.5, 0.0, 1.0)
                obs[idx + 7] = np.clip(_buff_sum(s, (E.DEF_UP,)) / 1.0, 0.0, 1.0)
                obs[idx + 8] = np.clip(_buff_sum(s, (E.BUSTER_UP, E.ARTS_UP, E.QUICK_UP)) / 1.5, 0.0, 1.0)
                obs[idx + 9] = 1.0 if _has_any_buff(s, (E.EVADE, E.INVULN, E.SPECIAL_INVULN)) else 0.0
                obs[idx + 10] = 1.0 if _has_any_buff(s, (E.TAUNT, E.GUTS)) else 0.0
                obs[idx + 11] = 1.0 if (s.stunned or _has_any_buff(s, (E.SKILL_SEAL, E.NP_SEAL))) else 0.0
                idx += FRONT_BASE_DIM

                # NP summary (5 dims)
                np_obj = s.noble_phantasm
                obs[idx] = 1.0 if (np_obj.damage_mult > 0 and np_obj.is_aoe) else 0.0
                obs[idx + 1] = 1.0 if (np_obj.damage_mult > 0 and not np_obj.is_aoe) else 0.0
                obs[idx + 2] = 1.0 if np_obj.damage_mult <= 0 else 0.0
                obs[idx + 3] = np.clip(np_obj.damage_mult / 12.0, 0.0, 1.0)
                obs[idx + 4] = 0.0 if np_obj.card_type is CardType.BUSTER else (0.5 if np_obj.card_type is CardType.ARTS else 1.0)
                idx += NP_FEAT_DIM

                # 3 Skills x (1 cd + 14 feat = 15)
                for sk_i in range(NUM_SKILLS):
                    if sk_i < len(s.skills):
                        sk = s.skills[sk_i]
                        cd = s.cooldowns[sk_i]
                        obs[idx] = np.clip(cd / max(1, sk.cooldown), 0.0, 1.0)
                        obs[idx + 1 : idx + 1 + SKILL_FEAT_DIM] = _encode_effects(_effects_on_field(sk.effects, field_now))
                    idx += 1 + SKILL_FEAT_DIM
            else:
                idx += FRONT_DIM

        # 3. Reserve Servants (3 x 10 = 30 dims)
        for r_i in range(RESERVE_SIZE):
            if r_i < len(eng.reserve) and eng.reserve[r_i].alive:
                r = eng.reserve[r_i]
                np_obj = r.noble_phantasm
                obs[idx] = 1.0
                obs[idx + 1] = np.clip(r.hp / max(1, r.max_hp), 0.0, 1.0)
                obs[idx + 2] = np.clip(r.atk / 15000.0, 0.0, 1.0)
                obs[idx + 3] = np.clip(r.np / 100.0, 0.0, 1.0)
                obs[idx + 4] = np.clip(F.class_advantage(r.class_name, tgt_class) / 2.0, 0.0, 1.0)
                obs[idx + 5] = 1.0 if (np_obj.damage_mult > 0 and np_obj.is_aoe) else 0.0
                obs[idx + 6] = 1.0 if (np_obj.damage_mult > 0 and not np_obj.is_aoe) else 0.0
                obs[idx + 7] = 1.0 if np_obj.damage_mult <= 0 else 0.0
                # Ready utility summary (NP charge & buffs available immediately on Order Change!)
                ready_np = 0.0
                ready_util = 0.0
                for sk_i, sk in enumerate(r.skills):
                    if r.cooldowns[sk_i] == 0:
                        fv = _encode_effects(_effects_on_field(sk.effects, field_now))
                        ready_np += fv[4]
                        ready_util += fv[0] + fv[1] + fv[2] + fv[6]
                obs[idx + 8] = np.clip(ready_np, 0.0, 1.0)
                obs[idx + 9] = np.clip(ready_util / 3.0, 0.0, 1.0)
            idx += RESERVE_DIM

        # 4. Mystic Code Skills (3 x 15 = 45 dims)
        if eng.mystic_code is not None:
            for mk_i in range(NUM_MASTER_SKILLS):
                if mk_i < len(eng.mystic_code.skills):
                    sk = eng.mystic_code.skills[mk_i]
                    cd = eng.master_cooldowns[mk_i]
                    obs[idx] = np.clip(cd / max(1, sk.cooldown), 0.0, 1.0)
                    obs[idx + 1 : idx + 1 + SKILL_FEAT_DIM] = _encode_effects(_effects_on_field(sk.effects, field_now))
                idx += MASTER_SKILL_DIM
        else:
            idx += NUM_MASTER_SKILLS * MASTER_SKILL_DIM

        # 5. Enemies (3 x 9 = 27 dims, or 3 x 10 = 30 dims with break_obs)
        enemy_stride = ENEMY_DIM + (1 if self.include_break_obs else 0)
        front0_class = eng.party[0].class_name if (eng.party and eng.party[0].alive) else "shielder"
        for e_i in range(NUM_ENEMY_SLOTS):
            if e_i < len(eng.enemies) and eng.enemies[e_i].alive:
                e = eng.enemies[e_i]
                obs[idx] = 1.0
                obs[idx + 1] = np.clip(e.hp / max(1, e.max_hp), 0.0, 1.0)
                obs[idx + 2] = np.clip(e.hp / 250000.0, 0.0, 1.0)
                obs[idx + 3] = np.clip(e.charge / max(1, e.charge_max), 0.0, 1.0)
                obs[idx + 4] = 1.0 if e.charge >= e.charge_max else 0.0
                obs[idx + 5] = 1.0 if e_i == eng.target_idx else 0.0
                obs[idx + 6] = 1.0 if e.stunned else 0.0
                obs[idx + 7] = np.clip(_buff_sum(e, (E.DEF_DOWN,)) / 1.0, 0.0, 1.0)
                obs[idx + 8] = np.clip(F.class_advantage(front0_class, e.class_name) / 2.0, 0.0, 1.0)
                if self.include_break_obs:
                    obs[idx + 9] = np.clip(e.break_bars_remaining / 3.0, 0.0, 1.0)
            idx += enemy_stride

        # 6. Hand Command Cards (5 x 8 = 40 dims)
        for c_i in range(NUM_HAND_CARDS):
            if c_i < len(eng.hand):
                c = eng.hand[c_i]
                if 0 <= c.servant_idx < FRONT_SIZE:
                    obs[idx + c.servant_idx] = 1.0
                if c.card_type in CARD_TO_IDX:
                    obs[idx + 3 + CARD_TO_IDX[c.card_type]] = 1.0
                obs[idx + 6] = np.clip(c.stars / 10.0, 0.0, 1.0)
                obs[idx + 7] = 1.0 if CardChoice("card", c_i) in self.selected_cards else 0.0
            idx += HAND_DIM

        return np.concatenate((obs, rich_features(self))) if self.rich_obs else obs

    def _get_info(self) -> dict[str, Any]:
        allies_alive = sum(1 for s in (*self.eng.party, *self.eng.reserve) if s.alive)
        return {
            "turn": self.eng.turn if self.eng.state == "ongoing" else max(1, self.eng.turn - 1),
            "current_wave": self.eng.wave_idx + 1,
            "total_waves": len(self.eng.waves),
            "win": self.eng.state == "win",
            "allies_alive": allies_alive,
            "party": self.party_names,
            "story_quest_key": self.story_quest_key,
            "action_mask": self.action_masks(),
        }

    def render(self) -> str:
        return "\n".join(self.battle_log)
