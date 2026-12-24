"""CLI: python -m harness {check,plan,run,capture,inspect,teach}"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import cv2

from .client import BridgeClient, BridgeError, CardChain
from .config import OCR_FIELDS, Config, ConfigError, load_config
from .device import AdbDevice, DeviceError, ImageDevice
from .executor import Executor, ScreenLost
from .geometry import Point, Region
from .loop import BattleLoop
from .state import BattleState, skill_cooldowns
from .vision import DigitReader, Frame, locations_for


def _device(cfg: Config, args):
    return ImageDevice(args.screenshot) if getattr(args, "screenshot", None) else AdbDevice(cfg.adb_serial, cfg.adb_path)


def _save(path: str, img) -> None:
    ok, raw = cv2.imencode(".png", img)
    if not ok:
        raise DeviceError("Could not encode the image")
    Path(path).write_bytes(raw.tobytes())
    print(f"Saved {path}")


def cmd_check(cfg: Config, args) -> int:
    from simulator import MYSTIC_CODES

    ok = True
    for name in cfg.party:
        if skill_cooldowns(name) is None:
            print(f"[X] The server does not know servant '{name}'")
            ok = False
    if cfg.mystic_code not in MYSTIC_CODES:
        print(f"[X] Unknown mystic code '{cfg.mystic_code}' (use {', '.join(MYSTIC_CODES)})")
        ok = False
    missing = [f for f in OCR_FIELDS if f not in cfg.ocr]
    if missing:
        print(f"[!] Not calibrated, so sent as defaults: {', '.join(missing)}")
    try:
        print(f"[O] Bridge: {BridgeClient(cfg.bridge).health()}")
    except BridgeError as exc:
        print(f"[X] Bridge unreachable: {exc}")
        ok = False
    try:
        h, w = _device(cfg, args).screenshot().shape[:2]
        print(f"[O] Screen: {w}x{h}")
    except DeviceError as exc:
        print(f"[X] Device: {exc}")
        ok = False
    return 0 if ok else 1


def cmd_plan(cfg: Config, args) -> int:
    """Read one battle screen and print the skill plan. Never taps."""
    frame = Frame(_device(cfg, args).screenshot(), cfg.server)
    loc = locations_for(frame)
    if not frame.has("battle", loc.screen_check):
        print("This is not the battle screen (no Attack button found).")
        return 1
    state = BattleState(cfg)
    state.begin_turn(frame, loc)
    state.wave, state.turn = args.wave - 1, args.turn
    for slot in range(3):
        state.check_slot(slot, frame, loc)
    state.read_battle(frame, loc)
    print("[!] One still frame: skill cooldowns are unknown and assumed ready")
    request = state.request()
    if args.show_request:
        print(json.dumps(request, indent=2, ensure_ascii=False))
    actions, warnings = BridgeClient(cfg.bridge).decide(request)
    for a in actions:
        print("(cards are decided on the card screen)" if isinstance(a, CardChain) else a)
    for w in warnings:
        print(f"[!] {w}")
    return 0


def cmd_run(cfg: Config, args) -> int:
    if not args.execute:
        print("Dry run: showing the plan only. Add --execute to let the harness tap.")
        return cmd_plan(cfg, args)
    loop = BattleLoop(cfg, Executor(AdbDevice(cfg.adb_serial, cfg.adb_path), cfg))
    outcome = loop.run()
    print(f"Battle finished: {outcome} (turns: {loop.state.turn}, fallback turns: {loop.fallback_turns})")
    return 0 if outcome == "won" else 1


def cmd_capture(cfg: Config, args) -> int:
    _save(args.output, AdbDevice(cfg.adb_serial, cfg.adb_path).screenshot())
    return 0


def cmd_inspect(cfg: Config, args) -> int:
    """Draw every region and a script-coordinate grid, to check alignment and pick OCR regions."""
    img = _device(cfg, args).screenshot().copy()
    frame = Frame(img, cfg.server)
    loc, geo = locations_for(frame), frame.geo

    def box(r: Region, label: str, color) -> None:
        a = geo.to_screen(Point(r.x, r.y))
        b = geo.to_screen(Point(r.x + r.w, r.y + r.h))
        cv2.rectangle(img, a, b, color, 2)
        cv2.putText(img, label, (a[0], max(a[1] - 4, 12)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

    for x in range(0, int(geo.right), 200):
        cv2.line(img, geo.to_screen(Point(x, 0)), geo.to_screen(Point(x, 1440)), (90, 90, 90), 1)
        cv2.putText(img, str(x), geo.to_screen(Point(x + 4, 24)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
    for y in range(0, 1440, 200):
        cv2.line(img, geo.to_screen(Point(0, y)), geo.to_screen(Point(geo.right, y)), (90, 90, 90), 1)
        cv2.putText(img, str(y), geo.to_screen(Point(4, y + 24)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
    if args.screen == "battle":
        box(loc.screen_check, "attack", (0, 255, 0))
        box(loc.stage_count, "stage", (0, 255, 0))
        for s in range(3):
            box(loc.servant_present(s), f"present{s}", (0, 255, 0))
            box(loc.servant_change_check(s), f"face{s}", (0, 255, 0))
            for k in range(3):
                box(loc.skill_icon(s, k), f"s{s}{k}", (0, 255, 0))
    else:
        for i in range(5):
            box(loc.card_type(i), f"type{i}", (0, 255, 0))
            box(loc.card_affinity(i), f"aff{i}", (255, 128, 0))
            box(loc.card_face(i), f"face{i}", (255, 0, 255))
        for s in range(3):
            box(loc.np_face(s), f"np{s}", (0, 128, 255))
    for name, regions in cfg.ocr.items():
        for i, r in enumerate(regions):
            box(r, f"{name}{i}", (0, 0, 255))
    print(f"Battle screen detected: {frame.has('battle', loc.screen_check)}")
    _save(args.output, img)
    return 0


def cmd_teach(cfg: Config, args) -> int:
    regions = cfg.ocr.get(args.field)
    if not regions or not 0 <= args.index < len(regions):
        raise ConfigError(f"Add ocr.{args.field} to the config first (index {args.index})")
    frame = Frame(_device(cfg, args).screenshot(), cfg.server)
    n = DigitReader(cfg.digits_dir).teach(args.field, frame.crop_full(regions[args.index]), args.text)
    print(f"Learned {n} digit(s) for {args.field}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness", description=__doc__)
    parser.add_argument("--config", default="harness_config.json")
    sub = parser.add_subparsers(dest="cmd", required=True)
    shot = {"help": "Use this image instead of the device"}

    p = sub.add_parser("check", help="Validate config, bridge and device")
    p.add_argument("--screenshot", **shot)
    p.set_defaults(func=cmd_check)
    for name, func in (("plan", cmd_plan), ("run", cmd_run)):
        p = sub.add_parser(name)
        p.add_argument("--screenshot", **shot)
        p.add_argument("--wave", type=int, default=1)
        p.add_argument("--turn", type=int, default=1)
        p.add_argument("--show-request", action="store_true")
        if name == "run":
            p.add_argument("--execute", action="store_true", help="Actually tap the device")
        p.set_defaults(func=func)
    p = sub.add_parser("capture", help="Save a device screenshot")
    p.add_argument("output")
    p.set_defaults(func=cmd_capture)
    p = sub.add_parser("inspect", help="Draw the regions on a screenshot")
    p.add_argument("output")
    p.add_argument("--screenshot", **shot)
    p.add_argument("--screen", choices=("battle", "cards"), default="battle")
    p.set_defaults(func=cmd_inspect)
    p = sub.add_parser("teach", help="Teach digits from a screenshot")
    p.add_argument("field", choices=tuple(OCR_FIELDS))
    p.add_argument("text", help="The number shown, e.g. 12800")
    p.add_argument("--index", type=int, default=0)
    p.add_argument("--screenshot", **shot)
    p.set_defaults(func=cmd_teach)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        return args.func(load_config(args.config), args)
    except (ConfigError, DeviceError, BridgeError, ScreenLost, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
