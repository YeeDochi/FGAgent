"""The battle loop: observe, ask the bridge, act, and fall back locally when the bridge fails."""
from __future__ import annotations

import logging
from typing import Callable

from .client import BridgeClient, BridgeError, CardChain, MasterSkill, OrderChange, ServantSkill, SetTarget
from .config import Config
from .executor import Executor, MasterSkillFailed, ScreenLost
from .fallback import choose_cards
from .logging_fmt import emit, emit_action, emit_hand, emit_plan, emit_turn
from .recorder import FrameRecorder
from .state import BattleState, Hand
from .vision import Frame

log = logging.getLogger("harness")

MAX_REPLANS = 3
MINI_PEEKS = 3  # looks at the small cards, which may still be moving or covered by an effect

# Called with a frame the battle loop does not know and the seconds it has waited for a known one. Returns "wait" if
# it dealt with the screen, an outcome to end the battle, or None to leave the screen to the timeout.
Interrupt = Callable[[Frame, float], "str | None"]


class BattleLoop:
    def __init__(self, cfg: Config, executor: Executor, client: BridgeClient | None = None,
                 recorder: FrameRecorder | None = None, interrupt: Interrupt | None = None,
                 number: int | None = None) -> None:
        self.cfg, self.ex, self.interrupt = cfg, executor, interrupt
        self.number = number  # of the battle in a farm, for the log
        self.client = client or (BridgeClient(cfg.bridge) if cfg.bridge.enabled else None)
        self.state = BattleState(cfg)
        self.recorder = recorder
        self.fallback_turns = 0
        self._warned: set[str] = set()
        self._battle_frame: Frame | None = None  # the one that `state` was last read from

    # -- bridge --------------------------------------------------------------------------------
    def _decide(self, hand: Hand | None, cards_only: bool):
        if self.client is None:
            raise BridgeError("bridge disabled")
        request = self.state.request(hand, cards_only)
        error = None
        try:
            actions, warnings = self.client.decide(request)
        except BridgeError as exc:
            error = str(exc)
            raise
        finally:
            if self.recorder:
                phase = "cards" if cards_only else "skills"
                self.recorder.exchange(phase, request, self._response, error)
        for w in warnings:
            if w not in self._warned:  # most of them come back with every request
                self._warned.add(w)
                log.info("Bridge: %s", w)
        return actions

    @property
    def _response(self):
        """The raw answer to the last request, if the client keeps it."""
        return getattr(self.client, "last_response", None)

    def _check(self, action) -> None:
        """Reject well-formed actions that do not fit the current board."""
        s = self.state
        target = getattr(action, "target", None)
        if target is not None and not s.alive[target]:
            raise BridgeError(f"{action} targets an empty slot")
        if isinstance(action, ServantSkill):
            member = s.field[action.servant]
            if member is None or s.cooldowns[member][action.skill] > 0:
                raise BridgeError(f"{action} is not available")
        elif isinstance(action, MasterSkill):
            if action.skill == 2 and self.cfg.mystic_code == "combat_uniform":
                raise BridgeError("Order Change was sent as a plain master skill")
            if s.master_cd[action.skill] > 0:
                raise BridgeError(f"{action} is on cooldown")
        elif isinstance(action, OrderChange):
            if s.master_cd[2] > 0 or not s.alive[action.front] or action.back >= len(s.queue):
                raise BridgeError(f"{action} is not possible")
        elif isinstance(action, SetTarget):
            if action.enemy >= len(s.wave_enemies) or not s.enemy_alive[action.enemy]:
                raise BridgeError(f"{action} is not a living enemy")

    # -- phases --------------------------------------------------------------------------------
    def _sync(self) -> None:
        frame = self.ex.frame()
        for slot in range(3):
            if self.state.check_slot(slot, frame, self.ex.loc):
                self.state.faces[self.state.field[slot]] = self.ex.capture_face(slot)
        frame = self._battle_frame = self.ex.frame()
        self.state.read_battle(frame, self.ex.loc)
        if self.recorder:
            self.recorder.battle(frame, self.state, self.ex.loc)

    def _read_hand(self, tag: str) -> Hand:
        frame = self.ex.open_cards()
        hand = self.state.read_hand(frame, self.ex.loc)
        if self.recorder:
            self.recorder.hand(tag, frame, hand, self.state, self.ex.loc)
        emit_hand(self.state, tag, hand)
        return hand

    def _perform(self, action) -> None:
        emit_action(self.state, action)
        if self.recorder:
            self.recorder.action(action)
        self.ex.perform(action, self.state)
        if isinstance(action, (ServantSkill, MasterSkill)):
            self.state.buffs_cast(action)

    def _peek(self) -> Hand | None:
        """Read the hand before using skills: without it the server plans around made-up cards."""
        if self.cfg.mini_card_peek:
            hand = self._mini_peek()
            if hand is not None:
                return hand
            log.warning("The small cards were not recognised; %s", "opening the card screen"
                        if self.cfg.read_cards_first else "planning skills without the hand")
        if not self.cfg.read_cards_first:
            return None
        hand = self._read_hand("peek")
        self.ex.close_cards()
        if not hand.complete:
            log.warning("Some cards were not recognised; planning skills without the hand")
        return hand

    def _mini_peek(self) -> Hand | None:
        """The hand from the cards over the Attack button, without a tap. None unless all of it is recognised."""
        frame = self._battle_frame
        for attempt in range(MINI_PEEKS):
            if attempt:
                self.ex.sleep(self.cfg.delays.poll)
                frame = self.ex.frame()
            hand = self.state.read_mini_hand(frame, self.ex.loc)
            if hand is not None and hand.complete:
                break
        if hand is None:
            return None
        if self.recorder:
            self.recorder.mini_hand(frame, hand, self.state, self.ex.loc)
        emit_hand(self.state, "mini", hand)
        return hand if hand.complete else None

    @staticmethod
    def _this_round(actions: list) -> list:
        """The skills up to an Order Change, after which the rest is planned again.

        Never the cards: they are decided again once the real hand is on screen.
        """
        out = []
        for action in actions:
            if isinstance(action, CardChain):
                break
            out.append(action)
            if isinstance(action, OrderChange):
                break
        return out

    def _skill_phase(self) -> None:
        for _ in range(MAX_REPLANS):
            try:
                hand = self._peek() if self.client else None
                actions = self._decide(hand, cards_only=False)
                actions = self._this_round(actions)
                emit_plan(self.state, "skills", actions, self._response)
                replan = False
                for action in actions:
                    self._check(action)
                    try:
                        self._perform(action)
                    except MasterSkillFailed as exc:
                        log.warning("%s. This quest may have its own mystic code, so master skills are off for the "
                                    "rest of the battle", exc)
                        self.state.disable_master_skills()
                        replan = True  # the plan counted on it
                        break
                    if isinstance(action, OrderChange):
                        replan = True
                        break
                    if self.state.needs_capture:  # a servant transformed
                        self._sync()
            except BridgeError as exc:
                emit_plan(self.state, "skills", [], fallback=str(exc))
                return
            if not replan:
                return
            self._sync()

    def _card_phase(self) -> None:
        hand = self._read_hand("cards")
        try:
            if not hand.complete:
                raise BridgeError("hand not fully recognised")
            chain = next((a for a in self._decide(hand, cards_only=True) if isinstance(a, CardChain)), None)
            if chain is None:
                raise BridgeError("no card_chain in response")
            for pick in chain.cards:
                if pick.kind == "np" and not self.state.alive[pick.index]:
                    raise BridgeError("chain uses the NP of an empty slot")
            emit_plan(self.state, "cards", [chain], self._response, hand)
        except BridgeError as exc:
            self.fallback_turns += 1
            chain = choose_cards(hand)
            emit_plan(self.state, "cards", [chain], hand=hand, fallback=str(exc))
        emit_action(self.state, chain, hand)
        if self.recorder:
            self.recorder.action(chain)
        self.ex.play_cards(chain)
        self.state.cards_played(chain, hand)

    def play_turn(self) -> None:
        self.ex.sleep(self.cfg.delays.before_turn)
        frame = self.ex.frame()
        self.ex.calibrate(frame)
        self.state.begin_turn(frame, self.ex.loc)
        if self.recorder:
            self.recorder.begin_turn(self.state)
        self._sync()
        emit_turn(self.state)
        self._skill_phase()
        self._card_phase()
        self.ex.sleep(0.5)

    # -- whole battle --------------------------------------------------------------------------
    def _wait_for_turn(self) -> str:
        """Wait for the next turn or the end: 'turn', 'won', 'defeated' or an outcome of `interrupt`."""
        start = self.ex.clock()
        while (waited := self.ex.clock() - start) < self.cfg.screen_timeout_s:
            frame = self.ex.frame()
            loc = self.ex.loc
            if self.ex.is_idle(frame):
                return "turn"
            if frame.has("result", loc.result) or frame.has("master_exp", loc.master_exp) or frame.has("bond", loc.bond):
                return "won"
            if frame.has("withdraw", loc.withdraw):
                return "defeated"  # reviving costs resources, so that choice stays with the player
            retry = frame.find("retry", loc.retry)
            if retry is not None:
                log.warning("Connection lost; tapping Retry")
                self.ex.tap(retry)
                self.ex.sleep(2.0)
            elif self.interrupt:
                outcome = self.interrupt(frame, waited)
                if outcome == "wait":
                    start = self.ex.clock()
                elif outcome is not None:
                    return outcome
            self.ex.sleep(self.cfg.delays.poll)
        raise ScreenLost(f"No known screen for {self.cfg.screen_timeout_s:.0f}s")

    def run(self) -> str:
        try:
            outcome = self._run()
        except ScreenLost as exc:
            if self.recorder:
                self.recorder.lost(self.ex.last_frame, str(exc))
            raise
        emit("battle_end", battle=self.number, outcome=outcome, turns=self.state.turn,
             fallback_turns=self.fallback_turns)
        return outcome

    def _run(self) -> str:
        while True:
            outcome = self._wait_for_turn()
            if outcome != "turn":
                return outcome
            if self.state.turn >= self.cfg.max_turns:
                return "max_turns"
            self.play_turn()
