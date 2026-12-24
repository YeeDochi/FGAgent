"""Craft Essence presets and the helper that equips them.

BattleEngine.reset adds the stats, starting NP and effects to its own battle copy, so a Servant with a CE
keeps its bare max_hp / atk. Effects with a turn limit count down like skill buffs; all others are passive.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .models import Effect, EffectType as E, Servant


@dataclass(frozen=True)
class CraftEssence:
    name: str
    atk: int = 0
    hp: int = 0
    starting_np: float = 0.0  # % points, capped by the servant's own gauge limit
    effects: tuple[Effect, ...] = ()  # buffs only; turns > 0 = timed, otherwise permanent


def _black_grail(np_dmg: float) -> tuple[Effect, ...]:
    return Effect(E.NP_DMG_UP, np_dmg, -1), Effect(E.HP_DRAIN, 500, -1)


# Checked against the Atlas Academy NA data (nice_equip.json, 2026-12). ATK and HP are those of the CE's max level (100, or
# 80 for 4 stars) with or without "(MLB)". Golden Sumo and Aerial Drive are the MLB versions, Poster Girl and Volumen
# Hydrargyrum the ones without (MLB: 80% ATK, 500 Damage Plus).
CRAFT_ESSENCES: dict[str, CraftEssence] = {
    "kaleidoscope": CraftEssence("Kaleidoscope", atk=2000, starting_np=80.0),
    "kaleidoscope_mlb": CraftEssence("Kaleidoscope (MLB)", atk=2000, starting_np=100.0),
    "black_grail": CraftEssence("The Black Grail", atk=2400, effects=_black_grail(0.6)),
    "black_grail_mlb": CraftEssence("The Black Grail (MLB)", atk=2400, effects=_black_grail(0.8)),
    "imaginary_element": CraftEssence("Imaginary Element", atk=750, hp=1125, starting_np=60.0),
    "imaginary_element_mlb": CraftEssence("Imaginary Element (MLB)", atk=750, hp=1125, starting_np=75.0),
    "fragment_of_2030": CraftEssence("A Fragment of 2030", hp=3000, effects=(Effect(E.STAR_REGEN, 8, -1),)),
    "fragment_of_2030_mlb": CraftEssence("A Fragment of 2030 (MLB)", hp=3000, effects=(Effect(E.STAR_REGEN, 10, -1),)),
    "golden_sumo": CraftEssence("Golden Sumo", atk=2000, starting_np=50.0, effects=(Effect(E.ATK_UP, 0.15, -1),)),
    "aerial_drive": CraftEssence("Aerial Drive", atk=2000, starting_np=50.0, effects=(
        Effect(E.BUSTER_UP, 0.1, -1), Effect(E.NP_DMG_UP, 0.1, -1))),
    "prisma_cosmos": CraftEssence("Prisma Cosmos", atk=1000, hp=1500, effects=(Effect(E.NP_REGEN, 8, -1),)),
    "prisma_cosmos_mlb": CraftEssence("Prisma Cosmos (MLB)", atk=1000, hp=1500, effects=(Effect(E.NP_REGEN, 10, -1),)),
    "poster_girl": CraftEssence("Poster Girl", hp=3000, effects=(Effect(E.TAUNT, 0, 3), Effect(E.ATK_UP, 0.6, 3))),
    "volumen_hydrargyrum": CraftEssence("Volumen Hydrargyrum", hp=3000, effects=(
        Effect(E.INVULN, 0, -1, times=3), Effect(E.DAMAGE_PLUS, 200, -1))),
}


def equip_ce(servant: Servant, ce: CraftEssence | str) -> Servant:
    """Copy of `servant` with `ce` (a CraftEssence or a CRAFT_ESSENCES key) equipped, replacing any previous one."""
    if isinstance(ce, str):
        if ce not in CRAFT_ESSENCES:
            raise ValueError(f"unknown craft essence {ce!r}, choose from {', '.join(CRAFT_ESSENCES)}")
        ce = CRAFT_ESSENCES[ce]
    return replace(servant, ce=ce)
