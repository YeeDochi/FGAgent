"""Debug recorder: screenshots, recognition overlays and bridge traffic for every turn."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path

import cv2

from .geometry import Region
from .locations import Locations
from .state import NEVER_READY, BattleState, Hand
from .vision import MAX_PIPS, Box, Frame, draw_boxes

log = logging.getLogger("harness")

GREEN, RED, YELLOW, BLUE, PINK, GREY = (0, 255, 0), (0, 0, 255), (0, 255, 255), (255, 160, 0), (255, 0, 255), (160,) * 3


def _show(value) -> str:
    return "?" if value is None else str(value)


def _ocr_boxes(state: BattleState, fields: tuple[str, ...]) -> list[Box]:
    return [
        Box(r, f"{name}{i}={_show(state.reads.get(f'{name}{i}'))}", RED)
        for name in fields
        for i, r in enumerate(state.cfg.ocr.get(name, []))
    ]


def _hud_boxes(state: BattleState, loc: Locations) -> list[Box]:
    """Where `battle_ocr` looks. The labels show the final values, which can also come from the user's own regions."""
    regions = {f"{name}{i}": region(i) for i in range(3)
               for name, region in (("party_hp", loc.ally_hp), ("party_np", loc.ally_np), ("enemy_hp", loc.enemy_hp))}
    regions |= {"stars0": loc.star_total, "wave": loc.wave_counter}
    return [Box(r, f"{name}={_show(state.reads.get(name))}", RED) for name, r in regions.items()]


def battle_boxes(state: BattleState, loc: Locations) -> list[Box]:
    boxes = [Box(loc.stage_count, f"wave{state.wave + 1}", GREEN)]
    for slot, member in enumerate(state.field):
        name = "empty" if member is None else state.cfg.party[member]
        boxes.append(Box(loc.servant_change_check(slot), f"s{slot} {name}", GREEN if member is not None else GREY))
        if member is not None:
            for k, cd in enumerate(state.cooldowns[member]):
                label, color = ("ready", GREEN) if cd == 0 else ("locked" if cd == NEVER_READY else f"cd{cd}", GREY)
                boxes.append(Box(loc.skill_icon(slot, k), label, color))
    for slot, g in enumerate(state.gauges):
        color = YELLOW if g.present else GREY
        label = f"e{slot}{' TARGET' if g.targeted else ''}" if g.present else f"e{slot} none"
        boxes.append(Box(loc.enemy_icon(slot), label, color))
        if g.present:
            boxes.append(Box(loc.enemy_breaks(slot), f"breaks={_show(g.breaks)}", PINK))
            first, last = loc.enemy_charge_pip(slot, 0), loc.enemy_charge_pip(slot, (g.charge_max or MAX_PIPS) - 1)
            area = first._replace(w=last.x + last.w - first.x)
            boxes.append(Box(area, f"charge={_show(g.charge)}/{_show(g.charge_max)}", BLUE))
    return boxes + _hud_boxes(state, loc) + _ocr_boxes(state, ("party_hp", "party_np", "enemy_hp", "stars"))


def hand_boxes(state: BattleState, hand: Hand, loc: Locations) -> list[Box]:
    boxes = []
    for c in hand.cards:
        kind = "STUN" if c.stunned else _show(c.card)
        boxes.append(Box(loc.card_type(c.index), f"{c.index}: {kind}", GREEN if c.card else RED))
        member = None if c.slot is None else state.field[c.slot]
        owner = "owner ?" if member is None else f"s{c.slot} {state.cfg.party[member]}"
        boxes.append(Box(loc.card_face(c.index), owner, PINK if member is not None else RED))
        label = {1: "WEAK", -1: "RESIST"}.get(c.affinity, "neutral")
        boxes.append(Box(loc.card_affinity(c.index), label, BLUE if c.affinity else GREY))
    for slot, ready in enumerate(hand.np_ready):
        boxes.append(Box(loc.np_face(slot), f"np{slot} {'READY' if ready else '-'}", YELLOW if ready else GREY))
    return boxes + _ocr_boxes(state, ("crit",))


def mini_hand_boxes(state: BattleState, hand: Hand, loc: Locations) -> list[Box]:
    boxes = []
    for c in hand.cards:
        p, member = loc.mini_card(c.index)[0], None if c.slot is None else state.field[c.slot]
        owner = "?" if member is None else f"s{c.slot} {state.cfg.party[member]}"
        boxes.append(Box(Region(p.x - 40, p.y - 40, 80, 80), f"{c.index}: {_show(c.card)} {owner}",
                         GREEN if c.card and member is not None else RED))
    return boxes


class FrameRecorder:
    """Writes `turn_XX_*.png` and `turn_XX.json`. A write error is logged and never stops the battle."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)  # fail before the battle, not during it
        self._start(0)

    def _start(self, turn: int, **info) -> None:
        self.turn = turn
        self._tags: dict[str, int] = {}
        self.data: dict = {"turn": turn, **info, "frames": [], "exchanges": [], "actions": []}

    def begin_turn(self, state: BattleState) -> None:
        self._start(state.turn, battle_id=state.battle_id, wave=state.wave + 1)

    def _flush(self) -> None:
        text = json.dumps(self.data, indent=2, ensure_ascii=False)
        self._write(f"turn_{self.turn:02d}.json", text.encode("utf-8"))

    def _write(self, name: str, raw: bytes) -> None:
        try:
            (self.root / name).write_bytes(raw)
        except OSError as exc:
            log.warning("Could not save %s: %s", name, exc)

    def _frame(self, tag: str, frame: Frame, boxes: list[Box], seen: dict) -> None:
        n = self._tags[tag] = self._tags.get(tag, 0) + 1
        stem = f"turn_{self.turn:02d}_{tag}{n if n > 1 else ''}"
        images = {f"{stem}.png": frame.bgr}
        if boxes:
            images[f"{stem}_overlay.png"] = overlay = frame.bgr.copy()
            draw_boxes(overlay, frame.geo, boxes)
        for name, img in images.items():
            self._write(name, cv2.imencode(".png", img)[1].tobytes())
        self.data["frames"].append({"files": list(images), "recognised": seen})
        self._flush()

    def battle(self, frame: Frame, state: BattleState, loc: Locations) -> None:
        self._frame("battle", frame, battle_boxes(state, loc), state.snapshot())

    def hand(self, tag: str, frame: Frame, hand: Hand, state: BattleState, loc: Locations) -> None:
        self._frame(tag, frame, hand_boxes(state, hand, loc), asdict(hand))

    def mini_hand(self, frame: Frame, hand: Hand, state: BattleState, loc: Locations) -> None:
        self._frame("mini", frame, mini_hand_boxes(state, hand, loc), asdict(hand))

    def exchange(self, phase: str, request: dict, response, error: str | None = None) -> None:
        self.data["exchanges"].append({"phase": phase, "request": request, "response": response, "error": error})
        self._flush()

    def action(self, action) -> None:
        self.data["actions"].append(str(action))
        self._flush()

    def screen(self, step: int, name: str, frame: Frame) -> None:
        """A screen outside battle."""
        self._write(f"nav_{step:03d}_{name}.png", cv2.imencode(".png", frame.bgr)[1].tobytes())

    def lost(self, frame: Frame | None, reason: str) -> None:
        if frame is not None:
            self._frame("lost", frame, [], {"error": reason})
