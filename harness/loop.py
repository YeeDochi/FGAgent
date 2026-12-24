"""The battle loop: observe, ask the bridge, act, and fall back locally when the bridge fails."""
from __future__ import annotations

import logging

from .client import BridgeClient, BridgeError, CardChain, MasterSkill, OrderChange, ServantSkill, SetTarget
from .config import Config
from .executor import Executor, ScreenLost
from .fallback import choose_cards
from .state import BattleState, Hand

log = logging.getLogger("harness")

MAX_REPLANS = 3


class BattleLoop:
    def __init__(self, cfg: Config, executor: Executor, client: BridgeClient | None = None) -> None:
        self.cfg, self.ex = cfg, executor
        self.client = client or (BridgeClient(cfg.bridge) if cfg.bridge.enabled else None)
        self.state = BattleState(cfg)
        self.fallback_turns = 0

    # -- bridge --------------------------------------------------------------------------------
    def _decide(self, hand: Hand | None, cards_only: bool):
        if self.client is None:
            raise BridgeError("bridge disabled")
        actions, warnings = self.client.decide(self.state.request(hand, cards_only))
        for w in warnings:
            log.info("Bridge: %s", w)
        return actions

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
        self.state.read_battle(self.ex.frame(), self.ex.loc)

    def _peek(self) -> Hand | None:
        """Read the hand before using skills: without it the server plans around made-up cards."""
        if not self.cfg.read_cards_first:
            return None
        hand = self.state.read_hand(self.ex.open_cards(), self.ex.loc)
        self.ex.close_cards()
        if not hand.complete:
            log.warning("Some cards were not recognised; planning skills without the hand")
        return hand

    def _skill_phase(self) -> None:
        for _ in range(MAX_REPLANS):
            try:
                hand = self._peek() if self.client else None
                actions = self._decide(hand, cards_only=False)
                replan = False
                for action in actions:
                    if isinstance(action, CardChain):
                        break  # cards are decided again once the real hand is on screen
                    self._check(action)
                    log.info("Turn %d: %s", self.state.turn, action)
                    self.ex.perform(action, self.state)
                    if isinstance(action, OrderChange):
                        replan = True
                        break
            except BridgeError as exc:
                log.warning("Skill phase falls back (no more skills this turn): %s", exc)
                return
            if not replan:
                return
            self._sync()

    def _card_phase(self) -> None:
        hand = self.state.read_hand(self.ex.open_cards(), self.ex.loc)
        try:
            if not hand.complete:
                raise BridgeError("hand not fully recognised")
            chain = next((a for a in self._decide(hand, cards_only=True) if isinstance(a, CardChain)), None)
            if chain is None:
                raise BridgeError("no card_chain in response")
            for pick in chain.cards:
                if pick.kind == "np" and not self.state.alive[pick.index]:
                    raise BridgeError("chain uses the NP of an empty slot")
        except BridgeError as exc:
            self.fallback_turns += 1
            chain = choose_cards(hand)
            log.warning("Card phase falls back to local priority: %s", exc)
        log.info("Turn %d: %s", self.state.turn, chain)
        self.ex.play_cards(chain)

    def play_turn(self) -> None:
        self.ex.sleep(self.cfg.delays.before_turn)
        frame = self.ex.frame()
        self.ex.calibrate(frame)
        self.state.begin_turn(frame, self.ex.loc)
        self._sync()
        log.info("Turn %d, wave %d", self.state.turn, self.state.wave + 1)
        self._skill_phase()
        self._card_phase()
        self.ex.sleep(0.5)

    # -- whole battle --------------------------------------------------------------------------
    def _wait_for_turn(self) -> str:
        """Wait for the next turn or the end: 'turn', 'won' or 'defeated'."""
        end = self.ex.clock() + self.cfg.screen_timeout_s
        while self.ex.clock() < end:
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
            self.ex.sleep(self.cfg.delays.poll)
        raise ScreenLost(f"No known screen for {self.cfg.screen_timeout_s:.0f}s")

    def run(self) -> str:
        while True:
            outcome = self._wait_for_turn()
            if outcome != "turn":
                return outcome
            if self.state.turn >= self.cfg.max_turns:
                return "max_turns"
            self.play_turn()
