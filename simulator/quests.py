"""Load enemy waves from an Atlas Academy quest phase (/nice/{region}/quest/{id}/{phase}).

Break bars are loaded from `enemyScript.shift` and `deck == "shift"` entries.
Not in that data, so approximated: enemy card types and hit counts (random card, 1 hit), enemy skills,
and AI scripts.
"""
from __future__ import annotations

import json
from pathlib import Path

from .formulas import CLASS_ATK_MOD
from .models import CardType, Enemy
from .servant_pool import _CARDS, _PASSIVE_TARGETS, _TARGETS, at_np_level, parse_effects, parse_identity, parse_special

FIELD_SIZE = 3


def parse_enemy(data: dict, skipped: list[str] | None = None, shifts: dict[int, dict] | None = None) -> Enemy:
    if data["svt"]["className"] not in CLASS_ATK_MOD:
        raise ValueError(f"unsupported enemy class {data['svt']['className']}")
    skipped = [] if skipped is None else skipped
    np_data = data["noblePhantasm"].get("noblePhantasm") or {"card": "1", "functions": []}
    functions = at_np_level(np_data["functions"], data["noblePhantasm"].get("noblePhantasmLv", 1))
    damage = next((f for f in functions if f["funcType"].startswith("damageNp")), None)
    special_mult, special_traits = parse_special(damage, skipped)
    mods, passives = data["serverMod"], data.get("classPassive") or {}
    shift_ids = (data.get("enemyScript") or {}).get("shift") or ()
    break_bars = tuple(int(shifts[sid]["hp"]) for sid in shift_ids if shifts and sid in shifts)
    return Enemy(
        name=data["name"], class_name=data["svt"]["className"], max_hp=data["hp"], atk=data["atk"],
        **parse_identity(data["svt"].get("attribute"), data.get("traits", [])),
        death_rate=data.get("deathRate", 0) / 1000,
        passives=tuple(e for kind in ("classPassive", "addPassive") for p in passives.get(kind) or ()
                       for e in parse_effects(p["functions"], _PASSIVE_TARGETS, skipped, caster="enemy")),
        charge_max=data["chargeTurn"], crit_rate=data["criticalRate"] / 1000,
        max_actions=max(data["ai"]["maxActNum"], 1), cards=(CardType.BUSTER, CardType.ARTS, CardType.QUICK),
        np_card=_CARDS[np_data["card"]], np_mult=damage["svals"][0]["Value"] / 1000 if damage else 0.0,
        np_aoe=bool(damage) and damage["funcTargetType"] == "enemyAll",
        np_special_mult=special_mult, np_special_traits=special_traits,
        np_effects=tuple(parse_effects([f for f in functions if f is not damage], _TARGETS, skipped, caster="enemy")),
        np_mod=mods["tdRate"] / 1000, def_np_mod=mods["tdAttackRate"] / 1000, star_mod=mods["starRate"] / 1000,
        break_bars=break_bars,
    )


def load_quest(path: str | Path, skipped: list[str] | None = None) -> list[list[Enemy]]:
    """Enemy waves of a downloaded quest phase, ready for BattleEngine.reset."""
    waves = []
    for stage in json.loads(Path(path).read_text(encoding="utf-8"))["stages"]:
        shifts = {e["npcId"]: e for e in stage["enemies"] if e.get("deck") == "shift" and "npcId" in e}
        front = sorted((e for e in stage["enemies"] if e["deck"] == "enemy"), key=lambda e: e["deckId"])
        enemies = [parse_enemy(e, skipped, shifts=shifts) for e in front]
        # shortcut: 4th+ enemies come as an extra wave, add enemy reserves when quests with replacements matter
        waves += [enemies[i:i + FIELD_SIZE] for i in range(0, len(enemies), FIELD_SIZE)]
    return waves
