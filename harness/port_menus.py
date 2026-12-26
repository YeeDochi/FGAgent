"""The menus for the Kotlin port in FGA: the pictures that it needs, and some to check it with.

    python -m harness.port_menus faces OUT.bin
    python -m harness.port_menus letters OUT.bin
    python -m harness.port_menus pictures ASSETS/Kr
    python -m harness.port_menus samples OUT PICTURE...

`faces` packs the portraits of `face_cache` at the size at which they are compared, so the app can tell who a support is.
With new servants, make a new file and put it into the folder of the app.

`letters` packs those of the names of story quests, which `quest_row` needs to tell which one comes.

`pictures` writes the templates that FGA does not have, and the portraits of the craft essences that the simulator knows.

`samples` works like `port_samples`: every picture gets as small as FGA's screenshots and black outside of what is read, so
no names are left on it. There is one file like `support.tsv` for each kind of screen, with one line for each picture and what
this harness reads from it.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

import cv2
import numpy as np

from . import figures, quest_row, story_menu
from . import spirit_list as sl
from .geometry import SCRIPT_TO_IMAGE, Geometry, Region
from .locations import Locations
from .party_cards import CARD_TOP, CE_PORTRAIT, CE_STRIP, STAR, ce_portraits, read_members, read_mystic_code
from .party_reader import PARTY_SLOTS, party_places, party_support_slot, read_party_from_frames
from .port_samples import small
from .support_ces import support_rows
from .support_pick import PORTRAIT_DY, _guest_rows, good_tabs, read_supports
from .vision import ASSETS, Frame, has_recommended_support_tab, locations_for, screen_name, support_tabs_shown

MAGIC, LETTER_MAGIC = b"FACE", b"LTRS"
FIRST_FORM = 0x8000


def pack_faces(matcher: sl.FaceMatcher) -> bytes:
    """MAGIC, count, width, height, then for each face the collection number and its pixels (BGR), all big-endian. The highest
    bit of the number marks a servant who fights with other skills than with their other faces (`Face.spec`)."""
    width, height = sl.COMPARE
    parts = [MAGIC, struct.pack(">HBB", len(matcher.faces), width, height)]
    for face, picture in zip(matcher.faces, matcher._parts):
        number = face.collection_no | (FIRST_FORM if face.spec != str(face.collection_no) else 0)
        parts += [struct.pack(">H", number), picture.tobytes()]
    return b"".join(parts)


def pack_letters() -> bytes:
    """LETTER_MAGIC, count, height, then for each letter: itself (UTF-16), `left`, `ink` and `advance` of `quest_row.Letter`,
    width, and its pixels. All big-endian."""
    letters = quest_row.letters()
    parts = [LETTER_MAGIC, struct.pack(">HB", len(letters), quest_row.CELL_H)]
    for char, letter in letters.items():
        parts += [struct.pack(">HfffB", ord(char), letter.left, letter.ink, letter.advance, letter.picture.shape[1]),
                  letter.picture.astype(np.uint8).tobytes()]
    return b"".join(parts)


def _keep(bgr: np.ndarray, areas: list[Region]) -> np.ndarray:
    out = np.zeros_like(bgr)
    for x, y, w, h in areas:
        part = tuple(slice(max(int(start * SCRIPT_TO_IMAGE) - 2, 0), int((start + size) * SCRIPT_TO_IMAGE) + 3)
                     for start, size in ((y, h), (x, w)))
        out[part] = bgr[part]
    return out


def _support_areas(frame: Frame, loc: Locations) -> list[Region]:
    tops = [y + PORTRAIT_DY for y in support_rows(frame, loc)] + _guest_rows(frame, loc)
    return [Region(loc._header_x + 110, 170, 1420, 150), loc.support_setup_button, loc.support_guest,
            *(Region(loc._support_x - 6, top - 34, 345, 290) for top in tops)]


def _support_text(frame: Frame, loc: Locations) -> str:
    """The bar of the tabs, the good ones, and the supports: height of the tap, level, arrows, collection number."""
    rows = [f"{s.point.y:.0f} {s.level} {'up' if s.up else ''}{'down' if s.down else ''}{'' if s.up or s.down else 'none'} "
            f"{s.face.collection_no if s.face else 'unknown'}{' guest' if s.guest else ''}" for s in read_supports(frame, loc)]
    bar = ("story" if has_recommended_support_tab(frame, loc) else "usual") if support_tabs_shown(frame, loc) else "covered"
    return f"{bar}\t{' '.join(good_tabs(frame, loc))}\t{' | '.join(rows)}"


def _figure_area(x: float, y: float, window: figures.Window) -> Region:
    """What `figures.find` looks at from this place, in script units like the place."""
    side = CE_PORTRAIT * (max(window.scales) + max(figures.CLOSER))
    (left, right), (top, bottom) = window.left, window.top
    return Region(x + left / SCRIPT_TO_IMAGE, y + top / SCRIPT_TO_IMAGE,
                  (right - left + side) / SCRIPT_TO_IMAGE, (bottom - top + side) / SCRIPT_TO_IMAGE)


def _party_areas(frame: Frame, loc: Locations) -> list[Region]:
    cards = [loc._party_card(slot, 0, CARD_TOP, 0, 0) for slot in range(PARTY_SLOTS)]
    return [loc.party_mystic_code, *(_figure_area(card.x, card.y, figures.CARD) for card in cards),
            *(loc._party_card(slot, *area) for slot in range(PARTY_SLOTS) for area in (CE_STRIP, STAR)),
            *(area(slot) for slot in range(PARTY_SLOTS)
              for area in (loc.party_support_ribbon, loc.party_status_icon, loc.party_status_text))]


def _party_text(frame: Frame, loc: Locations) -> str:
    """The places with a servant, the support's, the levels where the bar shows them, who they are, and the Mystic Code."""
    levels = [f"{'/'.join(map(str, r.skill_levels)) if r.skill_levels else '?'} {r.np_level or '?'}"
              for r in read_party_from_frames([frame], loc)]
    support = party_support_slot(frame, loc)
    cards = [f"{m.face.spec if m.face else '?'} {m.ce or '-'}" for m in read_members(frame, loc)]
    return (f"{' '.join(map(str, party_places(frame, loc)))}\t{'none' if support is None else support}\t{' | '.join(levels)}\t"
            f"{' | '.join(cards)}\t{read_mystic_code(frame, loc) or '-'}")


def _menu_areas(frame: Frame, loc: Locations) -> list[Region]:
    mark = story_menu.next_quest(frame)
    if mark is None:
        return [story_menu.TOP_LEFT]
    row = [quest_row.NAME.shift(*mark), quest_row.PROGRESS.shift(*mark)] if story_menu.way_back(frame) == story_menu.CLOSE_LIST else []
    return [story_menu.TOP_LEFT, Region(mark.x - 120, mark.y - story_menu.BELOW - 60, 240, 120), *row]


def _menu_text(frame: Frame, loc: Locations) -> str:
    """Where to tap for the next quest, what the way back is, and on a quest list which battles can come next."""
    mark, back = story_menu.next_quest(frame), story_menu.way_back(frame)
    quest = quest_row.read_quest(frame, mark) if mark and back == story_menu.CLOSE_LIST else None
    return (f"{f'{mark.x:.0f} {mark.y:.0f}' if mark else 'none'}\t{back or 'none'}\t"
            + (f"{quest}: {' '.join(b.key for b in quest.battles)}" if quest else "none"))


def _battle_areas(frame: Frame, loc: Locations) -> list[Region]:
    return [_figure_area(*loc.skill(slot, 0), figures.BATTLE) for slot in range(3)]


def _battle_text(frame: Frame, loc: Locations) -> str:
    """Where the first skills are, and the servants behind them."""
    skills, names = [loc.skill(slot, 0) for slot in range(3)], []
    for skill in skills:
        seen = figures.find(sl.default_matcher(), frame.colour, skill.x * SCRIPT_TO_IMAGE, skill.y * SCRIPT_TO_IMAGE, figures.BATTLE)
        names.append(seen.face.spec if seen.sure(figures.BATTLE) else "?")
    return f"{' '.join(f'{p.x:.0f} {p.y:.0f}' for p in skills)}\t{' '.join(names)}"


SCREENS = {"support": (_support_areas, _support_text), "party": (_party_areas, _party_text),
           "menu": (_menu_areas, _menu_text), "battle": (_battle_areas, _battle_text)}


def _bars() -> dict[str, np.ndarray]:
    """Other class tabs than on whole screenshots: those of a story quest, and what a dialog leaves of the usual ones."""
    out = {}
    for name in ("story", "usual"):
        crop = cv2.imdecode(np.frombuffer((ASSETS / "samples" / f"support_tabs_{name}.png").read_bytes(), np.uint8), 1)
        out[name] = np.zeros((1080, 1920, 3), np.uint8)
        out[name][130 : 130 + crop.shape[0], : crop.shape[1]] = crop
    covered = out.pop("usual")
    covered[:, :1280] //= 3
    covered[:, 900:] = 200
    return {name: small(picture) for name, picture in (out | {"covered": covered}).items()}


def write_samples(out: Path, pictures: list[Path]) -> dict[str, int]:
    """Returns how many there are of each screen. Those that look like one before them are left out."""
    lines: dict[str, list[str]] = {name: [] for name in SCREENS}
    seen: set[bytes] = set()
    for path in pictures:
        bgr = small(cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR))
        frame = Frame(bgr, "Kr")
        loc = locations_for(frame)
        if (screen := screen_name(frame, loc)) not in SCREENS:
            print(f"{path}: none of {', '.join(SCREENS)}")
            continue
        areas, text = SCREENS[screen]
        picture = _keep(bgr, areas(frame, loc))
        if (look := picture[::8, ::8].tobytes()) in seen:
            continue
        seen.add(look)
        read, again = text(frame, loc), text(Frame(picture, "Kr"), loc)
        if read != again:
            raise ValueError(f"{path} reads differently without the rest of the screen:\n{read}\n{again}")
        name = f"{screen}-{len(lines[screen]):02d}.png"
        (out / name).write_bytes(cv2.imencode(".png", picture)[1].tobytes())
        layout = f"{loc._support_x:.0f} {loc._header_x:.0f}" if screen == "support" else f"{loc.party_dots.center.x:.0f}"
        lines[screen].append(f"{name}\t{layout}\t{read}\n")
    for name, picture in _bars().items():
        frame, loc = Frame(picture, "Kr"), Locations(Geometry(1280, 720))
        file = f"support-tabs-{name}.png"
        (out / file).write_bytes(cv2.imencode(".png", picture)[1].tobytes())
        lines["support"].append(f"{file}\t{loc._support_x:.0f} {loc._header_x:.0f}\t{_support_text(frame, loc)}\n")
    for screen, rows in lines.items():
        (out / f"{screen}.tsv").write_text("".join(rows), encoding="utf-8", newline="\n")
    return {screen: len(rows) for screen, rows in lines.items()}


def write_pictures(out: Path) -> int:
    """Into the folder of the app for the Korean server. Returns how many."""
    files = {file.relative_to(ASSETS / "Kr"): file.read_bytes()
             for file in (*(ASSETS / "Kr").glob("*_close.png"),
                          *(ASSETS / "Kr" / f"{name}.png" for name in ("start_battle", "start_question", "start_yes", "touch_screen")),
                          *(ASSETS / "Kr" / "marks").glob("*.png"), *(ASSETS / "Kr" / "mystic_codes").glob("*.png"))}
    # The name says what it is before and after all limit breaks. The simulator does not know all of them before.
    files |= {Path("ces") / f"{before or ''}+{after}.png": cv2.imencode(".png", portrait)[1].tobytes()
              for (before, after), portrait in ce_portraits().items()}
    for name, data in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
    return len(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.port_menus", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    faces = commands.add_parser("faces", help="pack the portraits for the app")
    faces.add_argument("out", type=Path)
    letters = commands.add_parser("letters", help="pack the letters of quest names for the app")
    letters.add_argument("out", type=Path)
    pictures = commands.add_parser("pictures", help="write the templates and craft essences for the app")
    pictures.add_argument("out", type=Path, help="the folder `Kr` in the assets of the app")
    samples = commands.add_parser("samples", help="pictures with what is read from them")
    samples.add_argument("out", type=Path, help="folder; older samples in it are replaced")
    samples.add_argument("pictures", type=Path, nargs="+", help="screenshots of these screens in full size")
    args = parser.parse_args(argv)
    if args.command == "faces":
        data = pack_faces(sl.default_matcher())
        args.out.write_bytes(data)
        print(f"{struct.unpack('>H', data[4:6])[0]} faces, {len(data) / 1e6:.1f} MB: {args.out}")
    elif args.command == "letters":
        data = pack_letters()
        args.out.write_bytes(data)
        print(f"{struct.unpack('>H', data[4:6])[0]} letters, {len(data) / 1e3:.0f} kB: {args.out}")
    elif args.command == "pictures":
        print(f"{write_pictures(args.out)} pictures: {args.out}")
    else:
        args.out.mkdir(parents=True, exist_ok=True)
        print(write_samples(args.out, args.pictures))
    return 0


if __name__ == "__main__":
    sys.exit(main())
