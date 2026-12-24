"""Sample battle with a simple greedy player: python -m simulator [seed] [--np artoria=5 mash=2]

Prints the log and writes replay.html next to this file.
"""
import argparse
from collections.abc import Sequence
from pathlib import Path

from . import MYSTIC_CODES, Enemy, load_preset
from .replay import RecordingEngine, write_html


PARTY = ("artoria", "zhuge_liang", "cu_chulainn", "altria_caster", "heracles", "mash")


def np_level(text: str) -> tuple[str, int]:
    key, _, level = text.partition("=")
    if key not in PARTY or level not in ("1", "2", "3", "4", "5"):
        raise argparse.ArgumentTypeError(f"{text!r} is not NAME=1..5 with a name from {', '.join(PARTY)}")
    return key, int(level)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m simulator")
    parser.add_argument("seed", nargs="?", type=int, default=0)
    parser.add_argument("--np", nargs="+", type=np_level, default=[], metavar="NAME=LEVEL", help="NP levels, 1 if not given")
    args = parser.parse_args(argv)
    levels = dict(args.np)
    eng = RecordingEngine()
    eng.reset(
        [load_preset(k, levels.get(k, 1)) for k in PARTY],
        [
            [Enemy(name="랜서 병사", class_name="lancer", attribute="human", max_hp=18000, atk=3000) for _ in range(3)],
            [Enemy(name="아처 병사", class_name="archer", attribute="sky", max_hp=60000, atk=5000),
             Enemy(name="랜서 병사", class_name="lancer", attribute="human", max_hp=40000, atk=4000)],
            [Enemy(name="세이버 보스", class_name="saber", attribute="earth", traits=frozenset({"dragon"}), max_hp=250000, atk=9000, charge_max=3, hits=3, np_aoe=True)],
        ],
        args.seed,
        MYSTIC_CODES["combat_uniform"],
    )
    while eng.state == "ongoing" and eng.turn <= 50:
        for servant, skill in eng.get_valid_skills():
            eng.use_skill(servant, skill, 0 if eng.party[0].alive else servant)
        # Once Zhuge Liang's skills are spent, bring in Altria Caster and use hers right away.
        if (1, 0) in eng.get_valid_order_changes() and eng.party[1].name == "Zhuge Liang":
            eng.order_change(1, 0)
            for servant, skill in eng.get_valid_skills():
                eng.use_skill(servant, skill, 0)
        for skill in eng.get_valid_master_skills():
            if eng.wave_idx == len(eng.waves) - 1:
                eng.use_master_skill(skill)
        print(f"\n=== Turn {eng.turn} / Wave {eng.wave_idx + 1} | "
              + " | ".join(f"{s.name} HP {s.hp:,} NP {s.np:.0f}%" for s in eng.party))
        print("Hand:", ", ".join(
            f"{eng.party[c.servant_idx].name.split()[0]} {c.card_type.value} {c.stars * 10}%" for c in eng.hand))
        choices = sorted(eng.get_valid_cards(), key=lambda c: (c.kind != "np", c.kind == "card" and -eng.hand[c.index].stars))
        result = eng.execute_cards(choices[:3])
        print("\n".join(result.log))
        print(f"--- damage {result.total_damage:,}, stars {result.stars_gained}, "
              f"NP gained {[round(x, 2) for x in result.np_gained]}, enemy NPs {result.enemy_nps}")
    print("\nResult:", eng.state)
    path = Path(__file__).with_name("replay.html")
    write_html(eng.frames, path)
    print("Replay:", path)


if __name__ == "__main__":
    main()
