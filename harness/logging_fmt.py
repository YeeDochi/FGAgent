"""The battle trace: events for a desktop app (`--json-log`) and the text that people read.

`emit` sends an event through the "harness" logger as a plain dict, so code that uses the harness as a library sees
nothing until it sets up logging. `output` shows events on stdout for the command line. All text is made from the
same dicts that the JSON lines contain.
"""
from __future__ import annotations

import contextlib
import io
import json
import logging
import sys
import time
from typing import TYPE_CHECKING, Iterator, Sequence

from .client import CardChain, MasterSkill, OrderChange, ServantSkill, SetTarget

if TYPE_CHECKING:
    from .state import BattleState, Hand

log = logging.getLogger("harness")

# Least important log message to show. The events "screen", "hand" and "action" are sent as DEBUG.
THRESHOLDS = {"quiet": logging.ERROR, "normal": logging.INFO, "verbose": logging.DEBUG}
AFFINITIES = {1: "weak", -1: "resist"}


def emit(event: str, level: int = logging.INFO, **data) -> None:
    if log.isEnabledFor(level):
        log.log(level, "%s", render(event, data), extra={"event": event, "data": data})


# -- event data --------------------------------------------------------------------------------
def _name(names: Sequence[str | None], i: int | None) -> str | None:
    return names[i] if i is not None and i < len(names) else None


def describe(actions: Sequence, state: BattleState, hand: Hand | None = None) -> list[dict]:
    """Actions in the bridge's format, plus names and a "text". They need not fit the board."""
    def name(member: int | None) -> str | None:
        return None if member is None else state.cfg.party[member]

    field, reserve = [name(m) for m in state.field], [name(m) for m in state.queue]
    out = []
    for a in actions:
        if isinstance(a, ServantSkill):
            d = {"type": "servant_skill", "servant_idx": a.servant, "skill_idx": a.skill, "ally_target_idx": a.target,
                 "servant": field[a.servant], "target": _name(field, a.target)}
        elif isinstance(a, MasterSkill):
            d = {"type": "master_skill", "skill_idx": a.skill, "ally_target_idx": a.target,
                 "target": _name(field, a.target)}
        elif isinstance(a, OrderChange):
            d = {"type": "order_change", "front_idx": a.front, "back_idx": a.back,
                 "front": field[a.front], "back": _name(reserve, a.back)}
            if a.back < len(reserve):  # later actions of the plan are about the new front line
                field[a.front], reserve[a.back] = reserve[a.back], field[a.front]
        elif isinstance(a, SetTarget):
            d = {"type": "set_target", "enemy_idx": a.enemy, "enemy": _name([e.name for e in state.wave_enemies], a.enemy)}
        elif isinstance(a, CardChain):
            cards = []
            for pick in a.cards:
                if pick.kind == "np":
                    cards.append({"kind": "np", "servant_idx": pick.index, "servant": field[pick.index]})
                else:
                    c = hand.cards[pick.index] if hand else None
                    cards.append({"kind": "card", "hand_idx": pick.index, "servant_idx": c and c.slot,
                                  "servant": _name(field, c and c.slot), "card": c and c.card})
            d = {"type": "card_chain", "cards": cards}
        else:
            raise TypeError(f"Not an action: {a}")
        out.append({**d, "text": action_text(d)})
    return out


def _where(state: BattleState) -> dict:
    return {"turn": state.turn, "wave": state.wave + 1, "total_waves": state.total_waves}


def emit_turn(state: BattleState) -> None:
    party, enemies = [], []
    for slot, m in enumerate(state.field):
        party.append(None if m is None else {
            "slot": slot, "name": state.cfg.party[m], "hp": state.hp.get(m), "np": state.np.get(m),
            "cooldowns": list(state.cooldowns[m])})
    for i, e in enumerate(state.wave_enemies):
        alive = state.enemy_alive[i]
        enemies.append({"slot": i, "name": e.name, "alive": alive, "hp": state.enemy_hp[i] if alive else 0})
    units = [(state.cfg.party[m], state.buffs.members[m]) for m in state.field if m is not None]
    units += [(e.name, unit) for e, unit in zip(state.wave_enemies, state.buffs.enemies(state.wave))]
    detail = {  # only shown when verbose
        "ocr": dict(state.reads),
        "enemy_gauges": state.snapshot()["enemy_gauges"],
        "buffs": [{"name": name, "buffs": state.buffs.describe(unit)} for name, unit in units],
    }
    emit("turn_state", **_where(state), stars=state.stars, target_idx=state.target, enemies=enemies, party=party,
         master_cooldowns=list(state.master_cd), detail=detail)


def emit_plan(state: BattleState, phase: str, actions: Sequence, response: object = None, hand: Hand | None = None,
              fallback: str | None = None) -> None:
    """`phase`: "skills", "cards", or "preview" for a plan that is not carried out.

    `response`: the bridge's answer. `fallback`: why the plan does not come from the bridge.
    """
    data = {**_where(state), "phase": phase}
    if fallback is not None:
        data |= {"source": "fallback", "latency_ms": None, "reason": fallback}
    else:
        response = response if isinstance(response, dict) else {}
        ms = response.get("latency_ms")
        data |= {"source": "lookahead" if response.get("lookahead_used") else "policy",
                 "latency_ms": ms if isinstance(ms, (int, float)) else None}
    emit("plan", logging.INFO if fallback is None else logging.WARNING, **data,
         actions=describe(actions, state, hand))


def emit_action(state: BattleState, action, hand: Hand | None = None) -> None:
    """Call it before the action changes the state."""
    emit("action", logging.DEBUG, **_where(state), action=describe([action], state, hand)[0])


def emit_hand(state: BattleState, tag: str, hand: Hand) -> None:
    def name(slot: int | None) -> str | None:
        member = None if slot is None else state.field[slot]
        return None if member is None else state.cfg.party[member]

    cards = [{"hand_idx": c.index, "servant": name(c.slot), "card": c.card, "affinity": c.affinity,
              "stunned": c.stunned, "crit_pct": c.crit_pct} for c in hand.cards]
    emit("hand", logging.DEBUG, **_where(state), tag=tag, cards=cards,
         np_ready=[name(s) for s, ready in enumerate(hand.np_ready) if ready])


# -- text --------------------------------------------------------------------------------------
def _num(value: float | None, unit: str = "") -> str:
    return "?" if value is None else f"{value:,.0f}{unit}"


def _card_text(c: dict) -> str:
    name = c["servant"] or "?"
    return f"★{name} NP" if c["kind"] == "np" else f"{name} {c['card'] or '?'}"


def action_text(a: dict) -> str:
    kind = a["type"]
    if kind == "card_chain":
        return " -> ".join(map(_card_text, a["cards"]))
    if kind == "order_change":
        return f"OrderChange: {a['front'] or '?'} <-> {a['back'] or '?'}"
    if kind == "set_target":
        return f"Target: {a['enemy'] or '?'}"
    who = "Master" if kind == "master_skill" else a["servant"] or "?"
    target = "" if a["ally_target_idx"] is None else f" -> {a['target'] or '?'}"
    return f"{who} S{a['skill_idx'] + 1}{target}"


def action_short(a: dict) -> str:
    """For the one-line trace, where an arrow separates the skills from the cards."""
    if a["type"] == "card_chain":
        return ", ".join(f"★NP({c['servant'] or '?'})" if c["kind"] == "np" else f"C{c['hand_idx'] + 1}"
                         for c in a["cards"])
    if a["type"] == "order_change":
        return f"{a['front'] or '?'}<->{a['back'] or '?'}"
    text, arrow, target = action_text(a).partition(" -> ")
    return f"{text}({target})" if arrow else text


def source_text(source: str, latency_ms: float | None) -> str:
    return source if latency_ms is None else f"{source} {latency_ms:.0f}ms"


def turn_line(data: dict, actions: Sequence[dict], source: str, latency_ms: float | None) -> str:
    """A whole turn in one line. `data`: any event of the turn."""
    skills = ", ".join(action_short(a) for a in actions if a["type"] != "card_chain")
    cards = [action_short(a) for a in actions if a["type"] == "card_chain"]
    body = " -> ".join(filter(None, [skills, *cards])) or "no skills"
    return f"[T{data['turn']} W{data['wave']}/{data['total_waves']}] {body} ({source_text(source, latency_ms)})"


def _turn_text(d: dict) -> str:
    enemies = " / ".join(_num(e["hp"]) if e["alive"] else "down" for e in d["enemies"])
    nps = " / ".join("-" if p is None else _num(p["np"], "%") for p in d["party"])
    return (f"[Turn {d['turn']} | Wave {d['wave']}/{d['total_waves']}] Enemies: {enemies} | NP: {nps} | "
            f"Stars: {_num(d['stars'])}")


def _buff_text(b: dict) -> str:
    times = "" if b["times"] is None else f" x{b['times']}"
    return f"{b['type']} {b['value']:g} ({b['turns']:g}T{times})"


def _detail_text(d: dict) -> str:
    def cooldowns(values: list[int]) -> str:
        return "/".join(map(str, values))

    detail = d["detail"]
    party = [f"{p['name']} HP {_num(p['hp'])} CD {cooldowns(p['cooldowns'])}" for p in d["party"] if p]
    gauges = [f"{i + 1}: breaks {_num(g['breaks'])}, charge {_num(g['charge'])}/{_num(g['charge_max'])}"
              for i, g in enumerate(detail["enemy_gauges"]) if g["present"]]
    lines = [f"Party: {' | '.join(party)} | Master CD {cooldowns(d['master_cooldowns'])}",
             f"Enemy gauges: {' | '.join(gauges) or 'none'}",
             "OCR: " + ", ".join(f"{k}={'?' if v is None else v}" for k, v in detail["ocr"].items())]
    lines += [f"Buffs of {u['name']}: {', '.join(map(_buff_text, u['buffs']))}" for u in detail["buffs"] if u["buffs"]]
    return "".join(f"\n    {line}" for line in lines)


def _plan_text(d: dict) -> str:
    source, texts = d["source"], [a["text"] for a in d["actions"] if a["type"] != "card_chain"]
    chain = next((a["text"] for a in d["actions"] if a["type"] == "card_chain"), None)
    if source == "fallback":
        tag = f"[Fallback: {d['reason']}]"
    else:
        tag = f"[{source_text(source.capitalize(), d['latency_ms'])}]"
    if d["phase"] == "cards":
        return f"  Cards: {chain} {tag}"
    if source == "fallback":
        return f"  Skills: no more this turn {tag}"
    cards = "\n  Cards: decided on the card screen" if d["phase"] == "preview" else ""
    return f"  Skills: {', '.join(texts) or 'none'} {tag}{cards}"


def _hand_text(d: dict) -> str:
    cards = []
    for c in d["cards"]:
        notes = [AFFINITIES.get(c["affinity"]), None if c["crit_pct"] is None else f"crit {c['crit_pct']}%"]
        kind = "stunned" if c["stunned"] else c["card"] or "?"
        cards.append(" ".join(filter(None, [f"C{c['hand_idx'] + 1}", c["servant"] or "?", kind, *notes])))
    return f"    Hand ({d['tag']}): {' | '.join(cards)} | NP ready: {', '.join(d['np_ready']) or 'none'}"


def _end_text(d: dict) -> str:
    what = {"won": "finished", "ended": "finished", "defeated": "lost"}.get(d["outcome"], f"stopped ({d['outcome']})")
    number = "" if d["battle"] is None else f" {d['battle']}"
    local = f" ({d['fallback_turns']} with local card choice)" if d["fallback_turns"] else ""
    return f"[END] Battle{number} {what} in {d['turns']}T{local}"


def render(event: str, data: dict, verbose: bool = False) -> str:
    """The text of an event at log level "normal" or "verbose"."""
    if event == "turn_state":
        return _turn_text(data) + (_detail_text(data) if verbose else "")
    if event == "plan":
        return _plan_text(data)
    if event == "action":
        return f"    > {data['action']['text']}"
    if event == "hand":
        return _hand_text(data)
    if event == "screen":
        return f"Screen: {data['name']}"
    if event == "battle_end":
        return _end_text(data)
    if event == "error":
        return f"Error: {data['message']}"
    raise ValueError(f"Unknown event: {event}")


# -- output ------------------------------------------------------------------------------------
class TraceHandler(logging.StreamHandler):
    """Writes events and log messages at one of the log levels, as text or as one JSON object per line."""

    def __init__(self, stream=None, log_level: str = "normal", json_log: bool = False) -> None:
        super().__init__(stream)
        self.log_level, self.json_log = log_level, json_log
        self._start_turn()

    def _start_turn(self) -> None:
        self._done: list[dict] = []
        self._source, self._ms = "policy", None

    def format(self, record: logging.LogRecord) -> str | None:
        """None if the record is not shown."""
        event, data = getattr(record, "event", None), getattr(record, "data", {})
        shown = record.levelno >= THRESHOLDS[self.log_level]
        verbose = self.log_level == "verbose"
        if self.json_log:
            if event is None:
                event, data = "log", {"level": record.levelname.lower(), "message": record.getMessage()}
                shown = shown or getattr(record, "printed", False)
            else:  # an app needs every event; only the raw readings depend on the level
                shown = verbose or event != "hand"
                data = {k: v for k, v in data.items() if verbose or k != "detail"}
            # ASCII, because a pipe has the console's code page on Windows
            return json.dumps({"event": event, "ts": round(record.created, 3), **data}) if shown else None
        if event is not None and self.log_level == "quiet":
            return self._quiet(event, data)
        if not shown:
            return None
        if event is not None:
            text = render(event, data, verbose)
        else:
            text = ("[X] " if record.levelno >= logging.ERROR else
                    "[!] " if record.levelno >= logging.WARNING else "") + record.getMessage()
        if verbose:
            stamp = time.strftime("%H:%M:%S ", time.localtime(record.created))
            text = "\n".join(stamp + line for line in text.split("\n"))
        return text

    def _quiet(self, event: str, data: dict) -> str | None:
        """One line per turn, when its cards are played."""
        if event == "turn_state":
            self._start_turn()
        elif event == "plan" and data["phase"] == "preview":
            skills = [a for a in data["actions"] if a["type"] != "card_chain"]
            return turn_line(data, skills, data["source"], data["latency_ms"])
        elif event == "plan" and data["source"] == "fallback":
            if data["phase"] == "cards":
                self._source, self._ms = "fallback", None
        elif event == "plan":
            self._source = data["source"]
            if data["latency_ms"] is not None:  # a turn takes several requests
                self._ms = (self._ms or 0.0) + data["latency_ms"]
        elif event == "action":
            self._done.append(data["action"])
            if data["action"]["type"] == "card_chain":
                return turn_line(data, self._done, self._source, self._ms)
        elif event in ("battle_end", "error"):
            return render(event, data)
        return None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
            if text is not None:
                self.stream.write(text + self.terminator)
                self.flush()
        except Exception:
            self.handleError(record)


class _PrintToLog(io.TextIOBase):
    """Turns what a command prints into log events, so that stdout holds nothing but JSON lines."""

    def __init__(self) -> None:
        self._text = ""

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self._text += text
        if self._text.endswith("\n"):
            message, self._text = self._text.strip("\n"), ""
            if message:
                log.info("%s", message, extra={"printed": True})
        return len(text)


@contextlib.contextmanager
def output(log_level: str = "normal", json_log: bool = False) -> Iterator[TraceHandler]:
    """Show the harness log on stdout. Set `log_level` of the returned handler to change the level later."""
    handler = TraceHandler(sys.stdout, log_level, json_log)
    before = log.level
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    try:
        with contextlib.redirect_stdout(_PrintToLog()) if json_log else contextlib.nullcontext():
            yield handler
    finally:
        log.removeHandler(handler)
        log.setLevel(before)
