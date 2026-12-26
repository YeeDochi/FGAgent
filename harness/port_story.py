"""What the model gets to see of the enemies of story battles, to check the Kotlin port in FGA against this harness.

    python -m harness.port_story OUT [--every N]

Every battle of the story database (or one of N) is looked at twice in each of its waves: before anybody was hurt, and after
every enemy has lost a break bar or some of its HP. One more battle is only in the config. `story_enemies.json` has what the screen shows then, and what that turns
into: the part of the observation of `token_v1` that is about the enemies and the waves to come.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np

from . import battle_ocr
from .config import Config, parse_config
from .geometry import Geometry
from .locations import Locations
from .state import BattleState, Hand, HandCard
from .story_battles import StoryBattle, Wave, load_battles
from .vision import EnemyGauge, Frame

CONFIG = {"party": ["artoria", "zhuge_liang", "mash"], "mystic_code": "combat_uniform",
          "waves": [[{"name": "x", "class_name": "lancer", "max_hp": 77}]]}
LISTED = [
    [{"name": "x", "class_name": "saber", "max_hp": 12345, "charge_max": 4, "break_bars": [23456, 34567], "np_aoe": True},
     {"name": "y", "class_name": "archer", "max_hp": 54321, "charge_max": 3}],
    [{"name": "z", "class_name": "rider", "max_hp": 65432, "charge_max": 5}] * 2,
    [{"name": "z", "class_name": "avenger", "max_hp": 76543, "charge_max": 3, "break_bars": [87654]}]]
"""Waves of a battle that only the config knows"""
CARDS = "B1 A2 Q3 B2 A1"
SLOTS = 3

Look = list[tuple[int, int, int] | None]
"""HP, break bars left and the length of the charge gauge of the enemy in each slot"""


def looks(wave: Wave) -> Iterator[Look]:
    """What the screen shows in the first two turns of `wave`."""
    yield [(e.max_hp, len(e.break_bars), e.charge_max) if (e := wave.front.get(s)) else None for s in range(SLOTS)]
    yield [(max((e.break_bars or [e.max_hp])[0] * 3 // 5, 1), max(len(e.break_bars) - 1, 0), e.charge_max)
           if (e := wave.front.get(s)) else None for s in range(SLOTS)]


def see(state: BattleState, counter: tuple[int, int], look: Look) -> dict[str, Any]:
    """What `state` asks the server after another turn that looks like this."""
    frame, loc = Frame(np.zeros((1080, 1920, 3), np.uint8), "Kr"), Locations(Geometry(1920, 1080))
    gauges = [EnemyGauge(True, False, e[1], *((0, e[2]) if e[2] else (None, None))) if e else EnemyGauge() for e in look]
    with (mock.patch.object(battle_ocr, "read_wave_counter", lambda *a: counter),
          mock.patch.object(battle_ocr, "read_enemy_hp", lambda *a: [e and e[0] for e in look]),
          mock.patch("harness.state.read_enemy_gauge", lambda f, l, s: gauges[s])):
        state.begin_turn(frame, loc)
        state.read_battle(frame, loc)
    cards = [HandCard(i, card, int(slot) - 1) for i, (card, slot) in enumerate(CARDS.split())]
    return state.request(Hand(cards, [False] * SLOTS))


def observation(request: dict[str, Any]) -> np.ndarray:
    from server.advisor import build_env_from_state_dict
    from server.bridge_server import _normalize_request

    return build_env_from_state_dict(_normalize_request(request)[0], rich_obs=True)._get_obs()


def enemy_part(obs: np.ndarray) -> list[float]:
    """HP of the waves to come, how many enemies the next one has, break bars; then all about each enemy."""
    from env import rich_obs as rich
    from env.fgo_sim_env import OBS_DIM

    start = OBS_DIM
    enemies = start + rich.GLOBAL_X + 3 * (rich.FRONT_X + rich.RESERVE_X + rich.MASTER_X)
    part = [*obs[start : start + 4], *obs[enemies : enemies + 3 * rich.ENEMY_X]]
    return [round(float(x), 5) for x in part]


def cases(battle: StoryBattle, cfg: Config) -> list[dict[str, Any]]:
    state, out = BattleState(cfg), []
    for i, wave in enumerate(battle.waves):
        for look in looks(wave):
            obs = observation(see(state, (i + 1, len(battle.waves)), look))
            out.append({"wave": [i + 1, len(battle.waves)], "look": look, "expected": enemy_part(obs)})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.port_story", description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="folder for story_enemies.json")
    parser.add_argument("--every", type=int, default=1, metavar="N", help="only one of N battles")
    parser.add_argument("--first", type=int, default=0, metavar="K", help="begin with the K-th battle")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    cfg, listed = parse_config(CONFIG), parse_config({**CONFIG, "waves": LISTED})
    battles = [{"key": battle.key, "looks": cases(battle, cfg)} for battle in load_battles()[args.first :: args.every]]
    battle = StoryBattle("config", "", (), tuple(Wave(dict(enumerate(wave))) for wave in listed.waves))
    battles.append({"key": battle.key, "waves": LISTED, "looks": cases(battle, listed)})
    lines = [json.dumps(battle, separators=(",", ":")) for battle in battles]
    text = (f'{{"config":{json.dumps(CONFIG)},"cards":"{CARDS}","battles":[\n' + ",\n".join(lines) + "\n]}\n")
    (args.out / "story_enemies.json").write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(lines)} battles in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
