"""CLI: python -m harness {check,plan,run,capture,inspect,teach}"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import cv2

from .client import BridgeClient, BridgeError, CardChain
from .choices import resolve_choices
from .config import OCR_FIELDS, Config, ConfigError, load_config
from .device import Device, DeviceError, ImageDevice, find_adb, list_devices, open_device
from .executor import Executor, ScreenLost
from .geometry import Point, Region
from .loop import BattleLoop
from .recorder import FrameRecorder
from .state import BattleState, skill_cooldowns
from .vision import Box, DigitReader, Frame, draw_boxes, locations_for, read_enemy_gauge


def _device(cfg: Config, args, still: bool = True) -> Device:
    if still and getattr(args, "screenshot", None):
        return ImageDevice(args.screenshot)
    return open_device(cfg.adb_serial, cfg.adb_path, getattr(args, "auto_connect", False))


def _recorder(args) -> FrameRecorder | None:
    return FrameRecorder(args.save_frames) if args.save_frames else None


def _save(path: str, img) -> None:
    ok, raw = cv2.imencode(".png", img)
    if not ok:
        raise DeviceError("Could not encode the image")
    Path(path).write_bytes(raw.tobytes())
    print(f"Saved {path}")


def _check_device(cfg: Config, args) -> bool:
    """Report each step from adb to the battle screen, so that the first problem is the last line."""
    try:
        if not args.screenshot:
            adb = find_adb(cfg.adb_path)
            print(f"[O] ADB: {adb}")
            listed = ", ".join(f"{s}({state})" for s, state in list_devices(adb).items())
            print(f"[O] ADB 기기 목록: {listed or '비어 있음 - 에뮬레이터 포트를 확인합니다'}")
        device = _device(cfg, args)
        if not args.screenshot:
            print(f"[O] 사용할 기기: {device.serial}")
        img = device.screenshot()
    except (DeviceError, OSError) as exc:
        print(f"[X] 기기: {exc}")
        return False
    h, w = img.shape[:2]
    if w <= h:
        print(f"[X] 화면: {w}x{h} 세로 화면입니다. FGO를 켜서 가로 화면이 된 뒤 다시 실행하세요.")
        return False
    print(f"[O] 화면: {w}x{h}")
    if h < 720:
        print("[!] 해상도가 낮아 인식이 불안정할 수 있습니다. 에뮬레이터를 1280x720 이상으로 설정하세요.")
    frame = Frame(img, cfg.server)
    loc = locations_for(frame)
    if not frame.has("battle", loc.screen_check):
        print("[!] 지금은 전투 화면이 아닙니다. 전투 1턴 시작 화면(Attack 버튼이 보일 때)에서 plan을 실행하세요.")
        return True
    gauges = [read_enemy_gauge(frame, loc, s) for s in range(3)]
    print(f"[O] 전투 화면 인식됨, 화면에 보이는 적: {sum(g.present for g in gauges)}명")
    for s, g in enumerate(gauges):
        if g.present:
            charge = "?" if g.charge is None else f"{g.charge}/{g.charge_max}"
            breaks = "?" if g.breaks is None else g.breaks
            print(f"    적 {s + 1}: 남은 브레이크 {breaks}, 차지 {charge}{' (현재 타겟)' if g.targeted else ''}")
    return True


def cmd_check(cfg: Config, args) -> int:
    from simulator import MYSTIC_CODES

    ok = True
    for name in cfg.party:
        if skill_cooldowns(name) is None:
            print(f"[X] 서버가 모르는 서번트입니다: '{name}' (영문 이름이나 도감 번호로 적으세요)")
            ok = False
    if cfg.mystic_code not in MYSTIC_CODES:
        print(f"[X] 알 수 없는 마술예장 '{cfg.mystic_code}' (사용 가능: {', '.join(MYSTIC_CODES)})")
        ok = False
    try:
        for (member, skill), c in resolve_choices(cfg).items():
            what = "변신" if c.kind == "transform" else f"{c.kind} 선택지 {c.option}번"
            print(f"[O] 선택지 스킬: {cfg.party[member]} S{skill + 1} -> {what}")
    except ConfigError as exc:
        print(f"[X] 설정: {exc}")
        ok = False
    missing = [f for f in OCR_FIELDS if f not in cfg.ocr]
    if missing:
        print(f"[!] 숫자 영역 미설정, 기본값으로 전송: {', '.join(missing)}")
    try:
        print(f"[O] 브리지 서버: {BridgeClient(cfg.bridge).health()}")
    except BridgeError as exc:
        print(f"[X] 브리지 서버({cfg.bridge.url})에 연결할 수 없습니다. 별도 터미널에서 bridge_server.py를 실행하세요.")
        print(f"    원인: {exc}")
        ok = False
    ok = _check_device(cfg, args) and ok
    print("모든 준비가 끝났습니다." if ok else "[X] 표시된 항목을 먼저 해결하세요.")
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
    recorder = _recorder(args)
    if recorder:
        recorder.begin_turn(state)
        recorder.battle(frame, state, loc)
    print("[!] One still frame: skill cooldowns are unknown and assumed ready")
    request = state.request()
    if args.show_request:
        print(json.dumps(request, indent=2, ensure_ascii=False))
    client, error = BridgeClient(cfg.bridge), None
    try:
        actions, warnings = client.decide(request)
    except BridgeError as exc:
        error = str(exc)
        raise
    finally:
        if recorder:
            recorder.exchange("plan", request, client.last_response, error)
            print(f"Saved the frames and turn_{state.turn:02d}.json to {recorder.root}")
    for a in actions:
        print("(cards are decided on the card screen)" if isinstance(a, CardChain) else a)
    for w in warnings:
        print(f"[!] {w}")
    return 0


def cmd_run(cfg: Config, args) -> int:
    if not args.execute:
        print("Dry run: showing the plan only. Add --execute to let the harness tap.")
        return cmd_plan(cfg, args)
    loop = BattleLoop(cfg, Executor(_device(cfg, args, still=False), cfg), recorder=_recorder(args))
    outcome = loop.run()
    print(f"Battle finished: {outcome} (turns: {loop.state.turn}, fallback turns: {loop.fallback_turns})")
    return 0 if outcome == "won" else 1


def cmd_capture(cfg: Config, args) -> int:
    _save(args.output, _device(cfg, args).screenshot())
    return 0


def cmd_inspect(cfg: Config, args) -> int:
    """Draw every region and a script-coordinate grid, to check alignment and pick OCR regions."""
    raw = _device(cfg, args).screenshot()
    img, frame = raw.copy(), Frame(raw, cfg.server)  # draw on a copy: the frame reads colours later
    loc, geo = locations_for(frame), frame.geo

    def box(r: Region, label: str, color) -> None:
        draw_boxes(img, geo, [Box(r, label, color)])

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
            box(loc.enemy_icon(s), f"enemy{s}", (0, 255, 255))
            box(loc.enemy_hp_bar(s), "", (0, 255, 255))
            box(loc.enemy_breaks(s), f"break{s}", (255, 0, 255))
            for k in range(4):
                box(loc.enemy_charge_pip(s, k), "", (255, 128, 0))
            print(f"Enemy slot {s}: {read_enemy_gauge(frame, loc, s)}")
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
    auto = {"action": "store_true", "help": "Look for a running emulator on the usual ADB ports"}

    p = sub.add_parser("check", help="Validate config, bridge and device")
    p.add_argument("--screenshot", **shot)
    p.add_argument("--auto-connect", **auto)
    p.set_defaults(func=cmd_check)
    for name, func in (("plan", cmd_plan), ("run", cmd_run)):
        p = sub.add_parser(name)
        p.add_argument("--screenshot", **shot)
        p.add_argument("--wave", type=int, default=1)
        p.add_argument("--turn", type=int, default=1)
        p.add_argument("--show-request", action="store_true")
        p.add_argument("--auto-connect", **auto)
        p.add_argument("--save-frames", metavar="DIR", help="Save screenshots, overlays and bridge JSON per turn")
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
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # consoles without Korean must not crash the harness
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        return args.func(load_config(args.config), args)
    except (ConfigError, DeviceError, BridgeError, ScreenLost, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
