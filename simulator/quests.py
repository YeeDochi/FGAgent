"""Load enemy waves from an Atlas Academy quest phase (/nice/{region}/quest/{id}/{phase}).

Break bars are loaded from `enemyScript.shift` and `deck == "shift"` entries.
Not in that data, so approximated: enemy card types and hit counts (random card, 1 hit) and AI scripts
(an enemy's skills are known, but when it uses them is random).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .formulas import CLASS_ATK_MOD
from .models import CardType, Enemy, Skill
from .servant_pool import _CARDS, _PASSIVE_TARGETS, _TARGETS, BLANK, FIELD_TRAITS, _names, at_level, merge_damage, parse_effects, parse_identity, parse_special
from .story_quests import STORY_QUESTS, StoryQuestSpec, get_story_quest, list_story_quests, sample_story_quest  # noqa: F401

FIELD_SIZE = 3


def _parse_skills(data: dict | list | None, skipped: list[str]) -> tuple[Skill, ...]:
    """Enemy skills: Atlas gives {"skill1": {...}, "skillLv1": 10, ...}; a plain list of skills is read at max level.

    A skill nothing is left of is dropped, because using it would only waste the enemy's action.
    """
    if isinstance(data, dict):
        found = [(data.get(f"skill{n}"), data.get(f"skillLv{n}") or 1) for n in (1, 2, 3)]
    else:
        found = [(s, 10) for s in data or ()]
    skills = []
    for s, level in found:
        if s and (effects := parse_effects(at_level(s["functions"], level), _TARGETS, skipped, caster="enemy", live_conditions=True)):
            cooldowns = s.get("coolDown") or [0]
            skills.append(Skill(s["name"], cooldowns[min(level, len(cooldowns)) - 1], tuple(effects)))
    return tuple(skills)


def parse_enemy(data: dict, skipped: list[str] | None = None, shifts: dict[int, dict] | None = None) -> Enemy:
    if data["svt"]["className"] not in CLASS_ATK_MOD:
        raise ValueError(f"unsupported enemy class {data['svt']['className']}")
    skipped = [] if skipped is None else skipped
    np_data = data["noblePhantasm"].get("noblePhantasm") or {"card": "1", "functions": []}
    functions = merge_damage(at_level(np_data["functions"], data["noblePhantasm"].get("noblePhantasmLv", 1)))
    damage = next((f for f in functions if f["funcType"].startswith("damageNp")), None)
    mods, passives = data["serverMod"], data.get("classPassive") or {}
    shift_ids = (data.get("enemyScript") or {}).get("shift") or ()
    break_bars = tuple(int(shifts[sid]["hp"]) for sid in shift_ids if shifts and sid in shifts)
    return Enemy(
        name=data["name"], class_name=data["svt"]["className"], max_hp=data["hp"], atk=data["atk"],
        **parse_identity(data["svt"].get("attribute"), data.get("traits", [])),
        death_rate=data.get("deathRate", 0) / 1000,
        passives=tuple(e for kind in ("classPassive", "addPassive") for p in passives.get(kind) or ()
                       for e in parse_effects(p["functions"], _PASSIVE_TARGETS, skipped, caster="enemy", live_conditions=True)),
        charge_max=data["chargeTurn"], crit_rate=data["criticalRate"] / 1000,
        max_actions=max(data["ai"]["maxActNum"], 1), cards=(CardType.BUSTER, CardType.ARTS, CardType.QUICK),
        np_card=_CARDS[np_data["card"]], np_mult=damage["svals"][0]["Value"] / 1000 if damage else 0.0,
        np_aoe=bool(damage) and damage["funcTargetType"] == "enemyAll",
        **{f"np_{name}": value for name, value in parse_special(damage, skipped).items()},
        np_effects=tuple(parse_effects([BLANK if f is damage else f for f in functions], _TARGETS, skipped, caster="enemy", live_conditions=True)),
        np_mod=mods["tdRate"] / 1000, def_np_mod=mods["tdAttackRate"] / 1000, star_mod=mods["starRate"] / 1000,
        break_bars=break_bars, skills=_parse_skills(data.get("skills"), skipped),
    )


def load_quest_field(path: str | Path) -> tuple[str, ...]:
    """What the battlefield of a downloaded quest phase is, for the `field_traits` of BattleEngine.reset.

    `path` can also be a key of STORY_QUESTS.
    """
    if str(path) in STORY_QUESTS:
        return get_story_quest(str(path)).field_traits
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    names = _names(data.get("phaseIndividuality") or data.get("individuality") or [])  # a phase can have its own
    return tuple(n for n in names if n in FIELD_TRAITS)


def load_quest_rules(path: str | Path) -> dict[str, Any]:
    """What holds for the whole battle: `field_traits`, and `disable_order_change` where a story quest takes it away."""
    spec = STORY_QUESTS.get(str(path))
    return {"field_traits": load_quest_field(path), "disable_order_change": spec is not None and spec.disable_order_change}


def load_quest(path: str | Path, skipped: list[str] | None = None) -> list[list[Enemy]]:
    """Enemy waves of a downloaded quest phase or of a key of STORY_QUESTS, ready for BattleEngine.reset."""
    if str(path) in STORY_QUESTS:
        return get_story_quest(str(path)).build_waves()
    waves = []
    for stage in json.loads(Path(path).read_text(encoding="utf-8"))["stages"]:
        shifts = {e["npcId"]: e for e in stage["enemies"] if e.get("deck") == "shift" and "npcId" in e}
        front = sorted((e for e in stage["enemies"] if e["deck"] == "enemy"), key=lambda e: e["deckId"])
        enemies = [parse_enemy(e, skipped, shifts=shifts) for e in front]
        # shortcut: 4th+ enemies come as an extra wave, add enemy reserves when quests with replacements matter
        waves += [enemies[i:i + FIELD_SIZE] for i in range(0, len(enemies), FIELD_SIZE)]
    return waves
