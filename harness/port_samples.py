"""Pictures of the battle screen with what this harness reads from them, to check the Kotlin port in FGA against it.

    python -m harness.port_samples OUT [--config CONFIG] PICTURE...

Every picture is made as small as FGA's screenshots (720 high) and is black outside of what is read, so no names are left
on it. `expected.tsv` has one line for each: file name, layout (see `layout`), the numbers and gauges, written as Kotlin
prints a `BattleHud`, the skill icons, the small cards over the Attack button with whose face is on them, and the battle.

For the battle, `BattleState` gets one picture after the other, as if each was the next turn of the same battle with the
party and the waves from CONFIG. The port has to come to the same results from the same pictures.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

from .battle_ocr import SLOTS, read_battle_hud
from .config import load_config
from .geometry import SCRIPT_TO_IMAGE, Region
from .locations import Locations
from .state import MINI_FACE_SIMILARITY, BattleState
from .vision import (
    ASSETS, MAX_PIPS, EnemyGauge, Frame, locations_for, mini_card_owner, read_enemy_gauge, read_mini_hand_colors, skill_look,
)

HEIGHT = 720
SUPPORT = 2  # whose face counts as the support's for the small cards


def small(bgr: np.ndarray) -> np.ndarray:
    """The game area of a screenshot at the size of FGA's."""
    area = Frame(bgr, "Kr").area
    size = round(area.shape[1] * HEIGHT / area.shape[0]), HEIGHT
    if area.shape[1::-1] == size:
        return area
    return cv2.resize(area, size, interpolation=cv2.INTER_AREA if area.shape[0] > HEIGHT else cv2.INTER_CUBIC)


def _areas(loc: Locations) -> list[Region]:
    areas = [loc.star_total, loc.wave_counter]
    for slot in range(SLOTS):
        icon = loc.enemy_icon(slot)
        gauges = Region(icon.x, 0, loc.enemy_charge_pip(slot, MAX_PIPS).x - icon.x, icon.y + icon.h + 20)
        areas += [loc.ally_hp(slot), loc.ally_np(slot), loc.enemy_hp(slot), gauges]
        areas += [loc.skill_frame(slot, skill) for skill in range(3)]
    # The small cards and the Attack button in the middle of them
    attack = loc.attack
    return [*areas, Region(attack.x - 460, attack.y - 440, 760, 500)]


def masked(bgr: np.ndarray, loc: Locations) -> np.ndarray:
    """The picture without everything that the readers do not look at."""
    out = np.zeros_like(bgr)
    for x, y, w, h in _areas(loc):
        part = tuple(slice(max(int(start * SCRIPT_TO_IMAGE) - 2, 0), int((start + size) * SCRIPT_TO_IMAGE) + 3)
                     for start, size in ((y, h), (x, w)))
        out[part] = bgr[part]
    return out


def layout(loc: Locations) -> str:
    """What the port needs to find the places: wide or not, x and y of each servant's first skill and of the Attack button,
    x of the wave counter."""
    points = [*(loc.skill(slot, 0) for slot in range(SLOTS)), loc.attack]
    return " ".join([str(int(loc.wide)), *(f"{v:.0f}" for p in points for v in p), f"{loc.stage_count.x:.0f}"])


def _kotlin(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, list):
        return f"[{', '.join(map(_kotlin, value))}]"
    if isinstance(value, EnemyGauge):
        return (f"EnemyGauge(present={_kotlin(value.present)}, targeted={_kotlin(value.targeted)}, "
                f"breaks={_kotlin(value.breaks)}, charge={_kotlin(value.charge)}, maxCharge={_kotlin(value.charge_max)})")
    return str(value)


def reading(frame: Frame, loc: Locations) -> str:
    hud = read_battle_hud(frame, loc)
    enemies = [read_enemy_gauge(frame, loc, slot) for slot in range(SLOTS)]
    wave = hud.wave and f"Wave(current={hud.wave[0]}, total={hud.wave[1]})"
    return (f"BattleHud(allyHp={_kotlin(hud.ally_hp)}, allyNp={_kotlin(hud.ally_np)}, enemyHp={_kotlin(hud.enemy_hp)}, "
            f"enemies={_kotlin(enemies)}, stars={_kotlin(hud.stars)}, wave={_kotlin(wave)})")


def sample_faces() -> dict[int, np.ndarray]:
    """The faces of three servants whose cards are on many of our pictures."""
    faces = cv2.imread(str(ASSETS / "samples" / "mini_hand_faces.png"), cv2.IMREAD_GRAYSCALE)
    return {i: faces[30 * i : 30 * i + 30] for i in range(3)}


def icons_and_cards(frame: Frame, loc: Locations) -> str:
    looks = [skill_look(frame, loc, slot, skill) or "none" for slot in range(SLOTS) for skill in range(3)]
    faces = sample_faces()
    owners = [mini_card_owner(frame, loc, i, faces, SUPPORT, MINI_FACE_SIMILARITY) for i in range(5)]
    cards = read_mini_hand_colors(frame, loc) or ["null"]
    return f"{' '.join(looks)}\t{' '.join(cards)}\t{' '.join(map(_kotlin, owners))}"


def turn(state: BattleState, frame: Frame, loc: Locations) -> str:
    """Whether the wave counter looks the same as before, and what `state` knows after another turn that looks like `frame`."""
    before = state.wave
    state.begin_turn(frame, loc)
    counter = "same" if state.wave == before else "new"
    state.read_battle(frame, loc)
    request = state.request()
    wave = state.wave + 1  # may be a guess that is higher than the last total on the screen
    total = state.outlook()[1] if state.found else max(state.total_waves, wave)
    parts = [f"turn {state.turn} wave {wave}/{total} target {state.target} stars {state.stars or 0}"]
    parts += [f"{p.get('hp', 'full')} {p.get('np', 0):.0f}% {p['cooldowns']}" for p in request["party"]]
    parts += [f"{e['class_name']} {e['hp']}/{e['max_hp']} {e['charge']}/{e['charge_max']}" for e in request["enemies"]]
    return f"{counter}\t{' | '.join(parts)}"


def write_sample(out: Path, name: str, bgr: np.ndarray, state: BattleState, loc: Locations | None = None) -> str:
    """Save the picture and return its line for `expected.tsv`. `bgr` has the size that `small` gives."""
    frame = Frame(bgr, "Kr")
    loc = loc or locations_for(frame)  # looks for the battle menu, which is not part of the sample
    text = f"{reading(frame, loc)}\t{icons_and_cards(frame, loc)}"
    picture = masked(bgr, loc)
    frame = Frame(picture, "Kr")
    if f"{reading(frame, loc)}\t{icons_and_cards(frame, loc)}" != text:
        raise ValueError(f"{name} reads differently without the rest of the screen")
    (out / name).write_bytes(cv2.imencode(".png", picture)[1].tobytes())
    return f"{name}\t{layout(loc)}\t{text}\t{turn(state, frame, loc)}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.port_samples", description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="folder for the samples; an older expected.tsv in it is replaced")
    parser.add_argument("--config", type=Path, default=Path(__file__).parent / "config.example.json",
                        help="the party and the waves; a copy goes to OUT (default: %(default)s)")
    parser.add_argument("pictures", type=Path, nargs="+", help="screenshots of the battle screen in full size")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    state = BattleState(load_config(args.config))
    (args.out / "battle.json").write_bytes(args.config.read_bytes())
    lines, names = [], [path.stem for path in args.pictures]
    if len(set(names)) < len(names):
        parser.error("two of the pictures have the same name")
    for path in args.pictures:
        bgr = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            parser.error(f"{path} is not a picture")
        lines.append(write_sample(args.out, f"{path.stem}.png", small(bgr), state))
    (args.out / "expected.tsv").write_text("".join(lines), encoding="utf-8", newline="\n")
    print(f"{len(lines)} samples in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
