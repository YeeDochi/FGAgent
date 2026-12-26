"""CLI: python -m harness {check,plan,run,farm,story,menu,formation,tap,swipe,back,screen,capture,inspect,teach,roster}"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import replace
from pathlib import Path

import cv2

from .account_walk import EMBERS, PARTS as ACCOUNT_PARTS, UPDATE
from .battle_ocr import read_battle_hud
from .client import BridgeClient, BridgeError
from .choices import resolve_choices
from .config import LOG_LEVELS, OCR_FIELDS, STOPS, Config, ConfigError, load_config
from .device import Device, DeviceError, ImageDevice, find_adb, list_devices, open_device
from .executor import Executor, ScreenLost
from .formation import PARTIES, FormationAction, apply_formation_preset
from .geometry import NORM, Geometry, Point, Region, norm_to_screen
from .locations import PARTY_COUNT, Locations
from .logging_fmt import emit, emit_plan, emit_turn, output
from .loop import BattleLoop
from .menus import SECTIONS, MenuStep, go_to_menu
from .navigator import NavResult, Navigator
from .party_setup import Member, PartyWalk, cost_limit, own_members, planned_members
from .policy import guarded
from .recorder import FrameRecorder
from .roster_scanner import (
    bootstrap_from_config, format_roster, load_roster, parse_servant_spec, remember_party_limit, save_roster, upsert_servant,
)
from .state import BattleState, skill_cooldowns
from .story_run import StoryRun
from .vision import (
    Box, DigitReader, Frame, draw_boxes, locations_for, party_dot, read_enemy_gauge, screen_name,
)


def _device(cfg: Config, args, still: bool = True) -> Device:
    if still and getattr(args, "screenshot", None):
        return ImageDevice(args.screenshot)
    return guarded(open_device(cfg.adb_serial, cfg.adb_path, getattr(args, "auto_connect", False)), cfg)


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
    hud = read_battle_hud(frame, loc)

    def show(values: list) -> str:
        return ", ".join("?" if v is None else f"{v:,}" for v in values)

    wave = "?" if hud.wave is None else "{}/{}".format(*hud.wave)
    print(f"    아군 HP {show(hud.ally_hp)} | NP% {show(hud.ally_np)} | 적 HP {show(hud.enemy_hp)} | "
          f"스타 {show([hud.stars])} | 웨이브 {wave}")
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
    # The built-in digits are those of the Korean game.
    missing = [f for f in OCR_FIELDS if f not in cfg.ocr and (f == "crit" or cfg.server != "Kr")]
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
    state.turn = args.turn
    if args.wave is not None:
        state.wave = args.wave - 1
    for slot in range(3):
        state.check_slot(slot, frame, loc)
    state.read_battle(frame, loc)
    recorder = _recorder(args)
    if recorder:
        recorder.begin_turn(state)
        recorder.battle(frame, state, loc)
    emit_turn(state)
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
    emit_plan(state, "preview", actions, client.last_response)
    for w in warnings:
        print(f"[!] {w}")
    return 0


def cmd_run(cfg: Config, args) -> int:
    if not args.execute:
        print("Dry run: showing the plan only. Add --execute to let the harness tap.")
        return cmd_plan(cfg, args)
    loop = BattleLoop(cfg, Executor(_device(cfg, args, still=False), cfg), recorder=_recorder(args))
    return 0 if loop.run() == "won" else 1


# -- outside battle ----------------------------------------------------------------------------
OUTCOMES = {
    "done": "정한 횟수를 모두 마쳤습니다.",
    "bond10": "인연 10에 도달한 서번트가 있어 멈췄습니다(policy.stop_on).",
    "new_ce": "처음 얻은 개념예장이 있어 멈췄습니다(policy.stop_on).",
    "first_reward": "퀘스트 첫 클리어 보상을 받아 멈췄습니다(policy.stop_on).",
    "out_of_ap": "AP가 부족합니다. 사과는 farm.refill_apple과 farm.max_refills를 둘 다 설정해야 사용합니다.",
    "defeated": "전투에서 패배했습니다. 성정석과 영주는 쓰지 않으므로 화면에서 직접 선택하세요.",
    "too_hard": "전투에서 졌고, 지금 할 수 있는 강화로는 이기기 어려워 멈췄습니다. 철수까지 마쳤습니다.",
    "not_allowed": "전투에서 졌고, 서번트를 키우면 나아지지만 종화, QP나 재료를 쓰도록 허락되어 있지 않아 멈췄습니다(policy.spend).",
    "raise_failed": "서번트를 강화하려 했는데 그대로라 멈췄습니다. 게임의 강화 화면을 확인하세요.",
    "no_daily_quest": "종화, QP나 재료를 모을 요일 퀘스트를 찾지 못해 멈췄습니다.",
    "max_turns": "max_turns에 도달했습니다. 전투가 아직 끝나지 않았습니다.",
    "max_steps": "story.max_steps에 도달했습니다. 다시 실행하면 이어서 진행합니다.",
    "inventory_full": "소지품이 가득 찼습니다. 정리한 뒤 다시 실행하세요.",
    "support": "서포트를 직접 고른 뒤 다시 실행하세요(story.auto_pick_support가 꺼져 있음).",
    "support_not_found": "조건에 맞는 서포트를 찾지 못했습니다.",
    "friend_request": "친구 신청 화면입니다. 직접 선택하세요(farm.decline_friend_request가 꺼져 있음).",
    "refill_failed": "AP 회복 화면이 예상과 달라 아무것도 쓰지 않고 멈췄습니다. 사과가 남아 있는지 확인하세요.",
    "apples_kept": "남겨 두기로 한 수(policy.keep_apples)까지 사과를 썼거나, 남은 수를 읽지 못해 멈췄습니다.",
    "quest_list": "연속 출격 없이 퀘스트 목록으로 돌아왔습니다. 목록에서 시작하면 맨 위 퀘스트를 반복합니다.",
    "no_story_quest": "NEXT 표시가 있는 스토리 퀘스트를 찾지 못했습니다. 다음 스토리 퀘스트를 직접 열어 주세요.",
}


def _seen(img, server: str) -> str:
    """Name of the screen, for people and agents that decide what to tap next."""
    if img.shape[1] <= img.shape[0]:
        return "portrait"
    frame = Frame(img, server)
    loc = locations_for(frame)
    return screen_name(frame, loc) or ("party" if party_dot(frame, loc) is not None else "unknown")


def _navigate(cfg: Config, args, mode: str) -> NavResult | None:
    if not args.execute:
        print(f"Screen: {_seen(_device(cfg, args).screenshot(), cfg.server)}")
        print("Dry run: nothing was tapped. Add --execute to start.")
        return None
    executor = Executor(_device(cfg, args, still=False), cfg)
    options = {"save_frames": args.save_frames, "roster": _party_roster(cfg, args)}
    result = (StoryRun(cfg, executor, **options) if mode == "story" else Navigator(cfg, executor, mode, **options)).run()
    print(f"Stopped: {result.outcome} (battles: {result.runs}, apples: {result.refills}, "
          f"fallback turns: {result.fallback_turns})")
    if result.defeats:
        print(f"진 전투 {result.defeats}번, 키운 서번트: {', '.join(result.raised) or '없음'}, 요일 퀘스트 {result.farmed}번")
    if result.summons or result.quartz_summons:
        print(f"소환: 프렌드 포인트 10회씩 {result.summons}번, 성정석 11회씩 {result.quartz_summons}번")
    print(OUTCOMES.get(result.outcome, ""))
    return result


def cmd_farm(cfg: Config, args) -> int:
    if args.runs is not None:
        cfg.farm = replace(cfg.farm, runs=args.runs)
    result = _navigate(cfg, args, "farm")
    # Without a limit, running out of AP is the normal way to end.
    return 0 if result is None or result.outcome in ("done", *STOPS) or (
        cfg.farm.runs == 0 and result.outcome in ("out_of_ap", "apples_kept")) else 1


def cmd_story(cfg: Config, args) -> int:
    if args.no_skip:
        cfg.story = replace(cfg.story, skip_cutscenes=False)
    result = _navigate(cfg, args, "story")
    return 0 if result is None or result.outcome in ("max_steps", "out_of_ap", "apples_kept", *STOPS) else 1


# -- menus -------------------------------------------------------------------------------------
def _menu_device(cfg: Config, args) -> tuple[Device | None, Locations]:
    """A dry run opens no device: it shows the points for --screenshot, or for a 1920x1080 screen."""
    device, w, h = None, 1920, 1080
    if args.execute or args.screenshot:
        device = _device(cfg, args, still=not args.execute)
        h, w = device.screenshot().shape[:2]
    return device, Locations(Geometry(w, h), cfg.server)


def _show_steps(steps: list[MenuStep], loc: Locations, args) -> int:
    for i, step in enumerate(steps, start=1):
        end = "" if step.end is None else " -> ({}, {})".format(*loc.geo.to_screen(step.end))
        print("{}. {} ({}, {}){} {}".format(i, step.action, *loc.geo.to_screen(step.point), end, step.label))
    if not steps:
        print("Nothing to do.")
    elif not args.execute:
        print(f"Dry run for {loc.geo.screen_w}x{loc.geo.screen_h}: nothing was tapped. Add --execute to start.")
    return 0


def cmd_menu(cfg: Config, args) -> int:
    device, loc = _menu_device(cfg, args)
    return _show_steps(go_to_menu(device, loc, args.section, args.sub, dry_run=not args.execute), loc, args)


def cmd_formation(cfg: Config, args) -> int:
    if (args.mc_from is None) != (args.mc_to is None):
        raise ValueError("--mc-from (equipped now) and --mc-to (wanted) have to be given together")
    device, loc = _menu_device(cfg, args)
    steps = apply_formation_preset(device, loc, FormationAction(args.party_index, args.mc_to),
                                   current_mystic_code=args.mc_from or 0, confirm=args.confirm, dry_run=not args.execute)
    return _show_steps(steps, loc, args)


def cmd_party(cfg: Config, args) -> int:
    """Let the simulator choose the best party for a quest, and put it into a saved party."""
    from trismegistus import orchestrator

    walk = PartyWalk(_device(cfg, args), say=lambda text: print(f"[편성] {text}", flush=True)) if args.execute else None
    if args.members:
        return _place_party(cfg, args, walk, own_members(json.loads(args.members)))
    if not (args.quest and args.friend):
        raise ValueError("Give a --quest with a --friend, or the --members of a party")
    limit = args.max_cost or (walk.limit() if walk else None)
    if limit is None:
        raise ValueError("Without --execute the cost limit is not read from the game, so give it with --max-cost")
    plan = orchestrator.plan_quest_attempt(_party_roster(cfg, args), args.quest,
                                           friends=[args.friend], cost_limit=cost_limit(limit), must_borrow=True)
    print(f"예상 승률 {plan.get('win_rate', plan.get('current_win_rate')):.0%} (코스트 한도 {limit})")
    for m in plan["best_party"]:
        what = "서포트" if m["friend"] else f"Lv.{m['level']}"
        print(f"  {'앞' if m['position'] == 'front' else '뒤'} {m['name']} ({what}){' + ' + m['ce'] if m['ce'] else ''}")
    return _place_party(cfg, args, walk, planned_members(plan["best_party"]))


def _party_roster(cfg: Config, args) -> Path:
    return Path(getattr(args, "roster", None) or cfg.roster_path or Path(args.config).parent / "roster.json")


def _place_party(cfg: Config, args, walk: PartyWalk | None, members: list[Member]) -> int:
    """The party for recommendations of the config is there to be replaced. All others only are with --overwrite."""
    usual = cfg.recommended_party - 1
    party = usual if args.party_index is None else args.party_index
    if walk is None:
        print("Dry run: nothing was tapped. Add --execute to put it into the party.")
        return 0
    try:
        done = walk.set_party(members, party, overwrite=args.overwrite or party == usual)
    finally:
        if walk.seen_limit:  # the next recommendation keeps to it
            remember_party_limit(_party_roster(cfg, args), walk.seen_limit)
    print(f"[저장] 파티 {party + 1}, 코스트 {done['cost']}/{done['limit']}")
    return 0


# -- freeform control --------------------------------------------------------------------------
def _pixels(device: Device, values: list[float], norm: bool) -> list[int]:
    """Turn x, y, x, y, ... into device pixels, checking that every point is on the screen."""
    h, w = device.screenshot().shape[:2]
    out: list[int] = []
    for x, y in zip(values[::2], values[1::2]):
        if norm:
            out += norm_to_screen(x, y, w, h)
        elif 0 <= x < w and 0 <= y < h:
            out += (int(x), int(y))
        else:
            raise ValueError(f"({x:g}, {y:g}) is outside the {w}x{h} screen")
    return out


def cmd_tap(cfg: Config, args) -> int:
    device = _device(cfg, args)
    x, y = _pixels(device, [args.x, args.y], args.norm)
    device.tap(x, y)
    print(f"Tapped ({x}, {y})")
    return 0


def cmd_swipe(cfg: Config, args) -> int:
    device = _device(cfg, args)
    x1, y1, x2, y2 = _pixels(device, [args.x1, args.y1, args.x2, args.y2], args.norm)
    device.swipe(x1, y1, x2, y2, args.ms)
    print(f"Swiped ({x1}, {y1}) -> ({x2}, {y2}) in {args.ms} ms")
    return 0


def cmd_back(cfg: Config, args) -> int:
    _device(cfg, args).back()
    print("Pressed Back")
    return 0


def cmd_screen(cfg: Config, args) -> int:
    """Save the screen with a 0..1000 grid, whose labels can be passed to `tap --norm`."""
    raw = _device(cfg, args).screenshot()
    h, w = raw.shape[:2]
    print(f"Size: {w}x{h}, screen: {_seen(raw, cfg.server)}")
    img = raw.copy()
    if not args.no_grid:
        for v in range(0, NORM + 1, 100):
            x, y = norm_to_screen(v, v, w, h)
            cv2.line(img, (x, 0), (x, h - 1), (90, 90, 90), 1)
            cv2.line(img, (0, y), (w - 1, y), (90, 90, 90), 1)
            # The last labels would be cut off at the edge.
            for org in ((min(x + 3, w - 40), 14), (3, min(y + 14, h - 4))):
                cv2.putText(img, str(v), org, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
                cv2.putText(img, str(v), org, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
    _save(args.output, img)
    return 0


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
            box(loc.ally_hp(s), f"party_hp{s}", (0, 0, 255))
            box(loc.ally_np(s), f"party_np{s}", (0, 0, 255))
            box(loc.enemy_hp(s), f"enemy_hp{s}", (0, 0, 255))
        box(loc.star_total, "stars", (0, 0, 255))
        box(loc.wave_counter, "wave", (0, 0, 255))
        print(read_battle_hud(frame, loc))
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


WIN_THRESHOLD = 0.8  # expected win rate from which `roster --check-quest` says FIGHT


def _scan_account(cfg: Config, args, path: Path) -> bool:
    """Whether the roster was updated from the game's lists."""
    from .account_scan import ScanError, changes, is_scanned
    from .account_walk import scan_into_roster

    parts = ACCOUNT_PARTS if args.scan == "all" else (args.scan,)
    if UPDATE in parts and not is_scanned(load_roster(path)):
        raise ValueError("서번트를 한 번은 전부 읽어야 바뀐 것만 읽을 수 있습니다: roster --scan servants --execute")
    if not args.execute:
        print("[드라이런] 목록을 차례로 열어 끝까지 스크롤하며 읽습니다. 강화·매각은 누르지 않습니다.")
        for part, text in ((UPDATE, "바뀐 서번트만: 새로 생긴 서번트와 레벨이나 보구가 1보다 높은 서번트 (약 2분)"),
                           ("servants", "서번트: 영기일람(레벨·보구), 스킬 강화, 어펜드 스킬 강화 (약 9분)"),
                           ("ces", "개념예장: 영기일람 (약 4분)"),
                           (EMBERS, "강화 재료만: 영기일람의 종화와 포우 (약 1분)"),
                           ("resources", "자원: 스킬 강화 화면의 QP, 마이룸의 소지 아이템 목록 (약 2분)")):
            if part in parts:
                print(f"  - {text}")
        print("터미널, 편성, 강화, 마이룸 중 하나를 띄우고 --execute를 붙이면 실행합니다.")
        return False
    try:
        for part, old, roster in scan_into_roster(path, _device(cfg, args), parts, save_frames=args.save_frames,
                                                  sleep=cfg.delays.stretch(time.sleep),
                                                  say=lambda text: print(f"[스캔] {text}", flush=True)):
            if part == "resources":
                apples = roster["_resources"]["apples"]
                print(f"[저장] {path}: QP {roster['_resources']['qp']:,}, 아이템 {len(roster['_items'])}종, "
                      f"사과 {' '.join(f'{k} {n}' for k, n in apples.items())}", flush=True)
                if unknown := sum(not i["key"] for i in roster["_items"]):
                    print(f"[!] 이름을 모르는 아이템 {unknown}종")
                continue
            if part == EMBERS:
                print(f"[저장] {path}: 종화 {sum(roster['_materials']['embers'].values())}장", flush=True)
                continue
            if part == "ces":
                own = roster["_ces"]
                print(f"[저장] {path}: 개념예장 {len(own)}종 {sum(c['copies'] for c in own)}장, "
                      f"풀돌 {sum(c['limit_breaks'] == 4 for c in own)}종, 모의전에서 쓸 수 있는 것 {len(roster['ces'])}장", flush=True)
                continue
            lines = changes(old, roster)
            print(f"[저장] {path}: 서번트 {len(roster['servants'])}기, 바뀐 서번트 {len(lines)}기")
            print("\n".join(lines[:40] + [f"  ... {len(lines) - 40} more"] * (len(lines) > 40)), flush=True)
            for key, text in (("_unsupported_servants", "시뮬레이터가 모르는 서번트"), ("_not_in_last_scan", "목록에 없던 서번트")):
                if roster[key]:
                    print(f"[!] {text}: {', '.join(e if isinstance(e, str) else e['_name_kr'] for e in roster[key])}")
    except ScanError as exc:
        raise ValueError(f"The part that was being read was not saved: {exc}") from exc
    return True


def cmd_roster(cfg: Config | None, args) -> int:
    """Edit and show the roster. `cfg` is None if --file makes it unnecessary."""
    if not (args.init or args.add or args.show or args.check_quest or args.scan):
        raise ValueError("roster needs --init, --scan, --add, --show or --check-quest")
    added = [parse_servant_spec(text) for text in args.add]  # a typo in the last one must not leave half of them saved
    path = Path(args.file or cfg.roster_path or Path(args.config).parent / "roster.json")
    if args.init:
        roster = bootstrap_from_config(cfg, path)
        print(f"[저장] {path}: 서번트 {len(roster['servants'])}기, 예장 {len(roster['ces'])}장")
        print("[!] 설정에는 레벨과 스킬 레벨이 없고 누가 서포트인지도 알 수 없습니다. --show로 확인한 뒤 레벨은 --add로 채우고, "
              "빌린 서번트는 파일에서 지우세요.")
    if args.scan and not _scan_account(cfg, args, path):
        return 0
    if added:
        roster = load_roster(path)
        for spec in added:
            upsert_servant(roster, **spec)
        save_roster(path, roster)
        print(f"[저장] {path}: {', '.join(spec['name'] for spec in added)}")
    if (args.show or args.check_quest) and not path.is_file():
        raise ValueError(f"There is no roster at {path}; create it with --init or --add")
    if args.show:
        print(format_roster(load_roster(path)))
    if args.check_quest:
        from trismegistus import orchestrator  # slow to load, and nothing else here needs it

        print(f"[퀘스트] {args.check_quest} | 로스터 {path}", flush=True)
        result = orchestrator.plan_quest_attempt(path, args.check_quest, win_threshold=WIN_THRESHOLD)
        orchestrator.print_report(result, WIN_THRESHOLD)
    return 0


def _log_flags(parser: argparse.ArgumentParser, **default) -> None:
    parser.add_argument("--log-level", choices=LOG_LEVELS, help="Default: log_level of the config", **default)
    parser.add_argument("--json-log", action="store_true", help="Print one JSON object per line, for other programs",
                        **default)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="harness", description=__doc__)
    parser.add_argument("--config", default="harness_config.json")
    _log_flags(parser)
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
        p.add_argument("--wave", type=int, help="Default: what the screen shows, or 1")
        p.add_argument("--turn", type=int, default=1)
        p.add_argument("--show-request", action="store_true")
        p.add_argument("--auto-connect", **auto)
        p.add_argument("--save-frames", metavar="DIR", help="Save screenshots, overlays and bridge JSON per turn")
        if name == "run":
            p.add_argument("--execute", action="store_true", help="Actually tap the device")
        p.set_defaults(func=func)
    for name, func, text in (("farm", cmd_farm, "Repeat a quest: support, battle, results, repeat"),
                             ("story", cmd_story, "Play through story quests and scenes")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--execute", action="store_true", help="Actually tap the device")
        p.add_argument("--screenshot", **shot)
        p.add_argument("--auto-connect", **auto)
        p.add_argument("--save-frames", metavar="DIR", help="Save every screen, and one folder per battle")
        if name == "farm":
            p.add_argument("--runs", type=int, help="Number of battles, 0 = no limit (default: farm.runs)")
        else:
            p.add_argument("--no-skip", action="store_true", help="Tap through the dialogue instead of skipping it")
            p.add_argument("--roster", help="Account that the parties are made of (default: the one of the config, or "
                           "roster.json next to it)")
        p.set_defaults(func=func)
    p = sub.add_parser("menu", help="Open a menu from the Terminal")
    p.add_argument("section", help=", ".join(SECTIONS))
    p.add_argument("--sub", metavar="ITEM",
                   help="; ".join(f"{name}: {', '.join(items)}" for name, items in SECTIONS.items() if items))
    p.set_defaults(func=cmd_menu)
    p = sub.add_parser("formation", help="Switch the party and the Mystic Code on a party screen")
    p.add_argument("--party-index", type=int, required=True, help=f"0 to {PARTIES - 1}, 0 = party 1")
    p.add_argument("--mc-from", type=int, metavar="N", help="Place of the equipped Mystic Code in the list, from 0")
    p.add_argument("--mc-to", type=int, metavar="N", help="Place of the wanted Mystic Code")
    p.add_argument("--confirm", action="store_true",
                   help="Also press OK. Before a quest that button is Start Quest, which spends AP!")
    p.set_defaults(func=cmd_formation)
    p = sub.add_parser("party", help="Let the AI choose a party for a quest, and put it into a saved party. Start on the party "
                       "screen before a battle, with the support chosen, or in the menus. Does not start the quest")
    p.add_argument("--quest", help="Story battle such as 1000011/1 or camelot_gawain, or an Atlas quest JSON")
    p.add_argument("--friend", help="The servant that was borrowed. Needed with --quest")
    p.add_argument("--members", metavar="JSON", help="Instead of --quest: a party that was recommended already, as a list like "
                   "best_party of harness.mock_battle")
    p.add_argument("--party-index", type=int, help=f"0 to {PARTY_COUNT - 1}, 0 = party 1 (default: recommended_party of the config)")
    p.add_argument("--roster", help="Roster file (default: the one of the config)")
    p.add_argument("--max-cost", type=int, help="Highest party cost of the account (default: read from the game)")
    p.add_argument("--overwrite", action="store_true", help="Replace the servants of a party that is not empty. Not needed for recommended_party")
    p.set_defaults(func=cmd_party)
    for name in ("menu", "formation", "party"):
        p = sub.choices[name]
        mode = p.add_mutually_exclusive_group()
        mode.add_argument("--execute", action="store_true", help="Actually tap the device")
        mode.add_argument("--dry-run", action="store_true", help="Only show the taps (default)")
        if name != "party":
            p.add_argument("--screenshot", help="Show the taps for the size of this image")
        p.add_argument("--auto-connect", **auto)
    for name, func, text, points in (("tap", cmd_tap, "Tap a point", ("x", "y")),
                                     ("swipe", cmd_swipe, "Swipe between two points", ("x1", "y1", "x2", "y2")),
                                     ("back", cmd_back, "Press the Android Back button", ())):
        p = sub.add_parser(name, help=text)
        for point in points:
            p.add_argument(point, type=float)
        if points:
            p.add_argument("--norm", action="store_true", help=f"Coordinates are 0..{NORM} of the screen, not pixels")
        if name == "swipe":
            p.add_argument("--ms", type=int, default=300, help="Duration")
        p.add_argument("--auto-connect", **auto)
        p.set_defaults(func=func)
    p = sub.add_parser("screen", help=f"Save the screen with a 0..{NORM} grid and name the screen")
    p.add_argument("output")
    p.add_argument("--no-grid", action="store_true")
    p.add_argument("--screenshot", **shot)
    p.add_argument("--auto-connect", **auto)
    p.set_defaults(func=cmd_screen)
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
    p = sub.add_parser("roster", help="Manage the list of your servants and craft essences")
    p.add_argument("--file", metavar="JSON", help="Default: roster_path of the config, or roster.json next to it")
    p.add_argument("--init", action="store_true", help="Start from the party of the config; keeps what the file has")
    p.add_argument("--scan", nargs="?", const="all", choices=("all", *ACCOUNT_PARTS, UPDATE, EMBERS),
                   help="Read the servants, craft essences and items from the lists of the game (with --execute)")
    p.add_argument("--save-frames", metavar="DIR", help="With --scan: keep the pages that were read, to find mistakes")
    p.add_argument("--execute", action="store_true", help="With --scan: actually tap and scroll on the device")
    p.add_argument("--auto-connect", **auto)
    p.add_argument("--add", action="append", default=[], metavar="SPEC",
                   help="Add or update a servant, e.g. euryale:lv70:np5:s10/10/10:a2=0:a5=1. Can be repeated")
    p.add_argument("--show", action="store_true", help="Print the roster")
    p.add_argument("--check-quest", metavar="QUEST",
                   help="Simulate whether the roster can beat a quest, e.g. camelot_gawain, or whom to raise first")
    p.set_defaults(func=cmd_roster)

    for p in sub.choices.values():  # also accepted after the command, without undoing what stands before it
        _log_flags(p, default=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # consoles without Korean must not crash the harness
    with output(args.log_level or "normal", args.json_log) as handler:
        try:
            standalone = args.cmd == "roster" and args.file and not (args.init or args.scan)
            cfg = None if standalone else load_config(args.config)
            handler.log_level = args.log_level or (cfg.log_level if cfg else "normal")
            return args.func(cfg, args)
        except Exception as exc:
            if args.json_log:
                emit("error", logging.ERROR, type=type(exc).__name__, message=str(exc))
            if not isinstance(exc, (ConfigError, DeviceError, BridgeError, ScreenLost, ValueError, OSError)):
                raise
            if not args.json_log:
                print(f"Error: {exc}", file=sys.stderr)
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
