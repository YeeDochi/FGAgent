"""The main story from battle to battle, also after a lost one.

The navigator stops when a battle is lost. This goes on from there: it leaves the battle, asks Trismegistus (`growth.py`) what
to do, raises or farms as far as the player allows it, reads what has changed of the account, and tries again. Sheba then
chooses the friend and the party anew, so a servant who was raised can take part. Trismegistus v1 does not know about summons.
They come when it has nothing left that helps: somebody new may, and so may the embers among what is summoned.

It never continues a lost battle for Saint Quartz or Command Spells. What it takes from the account besides AP is in
`policy.spend`: without "embers" and "qp" nobody gets more levels, without "materials" and "qp" no ascension and no better
skill, and nothing is farmed for it either.
"""
from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from .account_scan import ScanError, is_scanned
from .account_walk import EMBERS, UPDATE, find, scan_into_roster
from .client import BridgeClient
from .config import Config
from .daily_quests import LEVELS, DailyWalk
from .executor import Executor, ScreenLost
from .growth import GrowthStep, Summon, next_step, rate_pickups, summons
from .menus import enhance_servant_auto_embers
from .navigator import NavResult, Navigator, UnknownScreenHandler
from .policy import check_spending, withdraw_button
from .raising import ascend, raise_skill
from .roster_scanner import canonical_name, load_roster
from .screens import NotInList, ScreenWalk
from .spirit_list import normalized
from .story_battles import StoryBattle
from .story_menu import way_back
from .summons import (
    QUARTZ, fp_tens, leave_summon, open_fp_summon, quartz, read_pickups, roll_fp_summon, roll_quartz_summon,
)
from .vision import is_loading, screen_name

log = logging.getLogger("harness")

RETRY_WIN = 0.5  # a battle that is won at least this often is tried again even if nobody can be raised for it
MAX_STEPS = 12  # servants raised and quests farmed between two tries
# What the farming is for. It is no use without these
FARMS_FOR = {"FARM_EMBER": ("embers", "qp"), "FARM_QP": ("embers", "qp"), "FARM_MAT": ("materials", "qp")}
MAX_SUMMONS, TENS = 3, 5  # how often for one battle, and how many times ten at once
LEAVE_S, MAX_WITHDRAWS = 60.0, 3
TO_TERMINAL_S = 60.0

Step = GrowthStep | Summon


def as_told(step: GrowthStep, summons: tuple[Summon, ...]) -> Step:
    """What Trismegistus says."""
    return step


class StoryRun:
    """Like a `Navigator` in the mode "story", with the same arguments, but `run` also goes on after a defeat."""

    def __init__(self, cfg: Config, executor: Executor, client: BridgeClient | None = None,
                 on_unknown: UnknownScreenHandler | None = None, save_frames: str | Path | None = None,
                 roster: str | Path | None = None, choose: Callable[[GrowthStep, tuple[Summon, ...]], Step] = as_told) -> None:
        """`choose`: gets every step of Trismegistus and the summons that are allowed, and returns what to do. This is the
        place for a model that knows better when to summon."""
        self.cfg, self.ex, self.client, self.on_unknown, self.choose = cfg, executor, client, on_unknown, choose
        self.root = Path(save_frames) if save_frames else None
        self.roster = Path(roster or cfg.roster_path) if roster or cfg.roster_path else None
        self.result = NavResult()
        self.tries: Counter[str] = Counter()  # lost ones of each battle
        self.losses: Counter[str] = Counter()  # the same, since somebody was raised
        self._too_hard = LEVELS[-1] + 1  # daily quests are farmed below this level
        self._in_menus = False  # away from the story
        self._stuck: str | None = None  # who should have been raised the last time, but was not
        self.summoned: Counter[str] = Counter()  # for each battle
        self._out_of: set[str] = set()  # summons that there is nothing left for

    def run(self) -> NavResult:
        """Play until something stops it; `outcome` says what. Raises ScreenLost like the navigator."""
        while True:
            nav = self._navigator(self.cfg, "story", self.root, self.result)
            outcome = nav.run().outcome
            if outcome == "defeated":
                outcome = self._after_defeat(nav.fought)
            if outcome:
                self.result.outcome = outcome
                return self.result

    def _navigator(self, cfg: Config, mode: str, root: Path | None, result: NavResult | None = None) -> Navigator:
        return Navigator(cfg, self.ex, mode, self.client, self.on_unknown, root, self.roster, result, self.tries)

    # -- after a defeat ------------------------------------------------------------------------
    def _after_defeat(self, battle: StoryBattle | None) -> str | None:
        """Get ready for the next try. Returns why the run is over, or None to go on with the story."""
        self.result.defeats += 1
        if why := self._stays(battle):
            log.info("The battle was lost, and the screen is left to you: %s", why)
            return "defeated"
        self.tries[battle.key] += 1
        self.losses[battle.key] += 1
        log.info("Lost %s (%s), try %d of %d", battle.name, battle.key, self.tries[battle.key], self.cfg.story.max_defeats)
        for n in range(MAX_STEPS):
            offers = tuple(s for s in summons(self.cfg.policy.spend) if s.action not in self._out_of)
            step = self.choose(self._ask(battle.key, "materials" in self.cfg.policy.spend), offers)
            verdict = "prepare" if isinstance(step, Summon) else self._judge(step, battle.key)
            if verdict not in ("fight", "prepare"):
                if not offers or self.summoned[battle.key] >= MAX_SUMMONS:
                    return verdict
                step = offers[0]
            if n == 0:  # not before it is clear that this leads on: afterwards the player cannot revive the party any more
                self._withdraw()
            if isinstance(step, Summon):
                self._summon(step, battle.key)
            elif verdict == "fight":
                return self._to_story()
            elif outcome := self._farm(step) if step.action.startswith("FARM_") else self._raise(step, battle.key):
                return outcome
        log.warning("%d steps have not been enough for this battle", MAX_STEPS)
        return "too_hard"

    def _ask(self, battle: str, materials: bool) -> GrowthStep:
        return next_step(self.roster, battle, losses=self.losses[battle], materials=materials)

    def _judge(self, step: GrowthStep, battle: str) -> str:
        """"fight", "prepare", or the outcome if it is no use to go on."""
        if step.action == "FIGHT":
            log.info("Trying again: expected chance to win %.0f%%", 100 * step.win)
            return "fight"
        missing = self._not_allowed(step)
        if step.helps and not missing:
            log.info("Before the next try: %s", _named(step))
            return "prepare"
        if step.win >= RETRY_WIN:
            log.info("Trying again without raising anybody: expected chance to win %.0f%%", 100 * step.win)
            return "fight"
        if not step.helps and "materials" not in self.cfg.policy.spend:  # it was not asked about them
            step = self._ask(battle, True)
            missing = self._not_allowed(step)
        if step.helps and missing:
            log.warning("%s would help, but policy.spend does not allow: %s", _named(step), ", ".join(missing))
            return "not_allowed"
        log.info("Nothing that can be done now helps much with this battle: expected chance to win %.0f%%", 100 * step.win)
        return "too_hard"

    def _not_allowed(self, step: GrowthStep) -> list[str]:
        return [w for w in dict.fromkeys((*step.spends, *FARMS_FOR.get(step.action, ()))) if w not in self.cfg.policy.spend]

    def _stays(self, battle: StoryBattle | None) -> str | None:
        """Why it does not go on from here."""
        if battle is None:
            return "it is not known which battle of the story this was"
        if self.tries[battle.key] >= self.cfg.story.max_defeats:
            return f"story.max_defeats is {self.cfg.story.max_defeats}"
        if not self.cfg.story.auto_party:
            return "story.auto_party is off, so raising somebody may not change the party"
        if battle.limited:
            return "this battle only allows certain servants, so raising the own ones may not change it"
        if self.roster is None or not self.roster.is_file():
            return "the account was not read yet"
        if self.cfg.server != "Kr" or abs((geo := self.ex.loc.geo).screen_w * 9 - geo.screen_h * 16) > 32:
            return "the way through the menus is only known on the Korean server and a 16:9 screen"
        return None

    def _withdraw(self) -> None:
        """Leave the lost battle. Its AP is gone, and nothing else is taken."""
        ex, loc = self.ex, self.ex.loc
        for _ in range(MAX_WITHDRAWS):
            if (button := withdraw_button(ex.frame(), loc)) is None:
                break
            ex.tap(button)
            ex.sleep(1.0)
        else:
            raise ScreenLost("The dialog to withdraw from the battle did not open")
        ex.tap(loc.withdraw_yes)
        end = ex.clock() + LEAVE_S
        while ex.clock() < end:
            ex.sleep(2.0)
            frame = ex.frame()
            if screen_name(frame, loc) in ("menu", "notice", "story"):
                return
            if withdraw_button(frame, loc) is None and not is_loading(frame, loc):
                ex.tap(loc.withdraw_close)
        raise ScreenLost("The battle was not left")

    # -- on the way to the next try ------------------------------------------------------------
    def _to_story(self) -> None:
        if self._in_menus:
            ScreenWalk(self.ex.device, sleep=self.ex.sleep).open("terminal")
            self._in_menus = False

    def _to_menus(self) -> None:
        """From a map or a quest list of the story to the Terminal, from where the other walks know their way."""
        if self._in_menus:
            return
        end = self.ex.clock() + TO_TERMINAL_S
        while self.ex.clock() < end:
            frame = self.ex.frame()
            if find(normalized(frame.bgr), "title_terminal"):
                self._in_menus = True
                return
            if way_back(frame):
                self.ex.tap(self.ex.loc.back_button)
            self.ex.sleep(self.cfg.delays.navigation or 0.5)
        raise ScreenLost("The Terminal was not reached")

    def _raise(self, step: GrowthStep, battle: str) -> str | None:
        self._to_menus()
        if step.skill or step.ascend:
            return self._raise_with_materials(step, battle)
        device, loc = self.ex.device, self.ex.loc
        before = self._levels(step.servant)
        try:
            ScreenWalk(device, sleep=self.ex.sleep).open("servant_level", step.servant, step.level)
        except NotInList as e:
            log.warning("%s", e)
            is_there = False
        else:
            enhance_servant_auto_embers(device, loc, sleep=self.ex.sleep)
            is_there = True
        self._read_servants("resources")
        after = self._levels(step.servant)
        if not is_there and after != before:
            log.info("%s was at level %s already, not %s", step.servant, after, before)
            return None
        if sum(after) <= sum(before):
            log.warning("%s was to be raised, but the level is still the same", step.servant)
            # There may be fewer embers than the roster file says
            return self._failed(step.servant, EMBERS)
        log.info("Raised %s: level %s -> %s", step.servant, max(before), max(after))
        return self._raised(step.servant, battle)

    def _raise_with_materials(self, step: GrowthStep, battle: str) -> str | None:
        device, options = self.ex.device, {"sleep": self.ex.sleep}
        try:
            done = (raise_skill(self.roster, device, step.servant, step.level, step.skill, **options) if step.skill else
                    ascend(self.roster, device, step.servant, step.level, **options))
        except NotInList as e:
            log.warning("%s", e)
            done = False
        if done:
            return self._raised(step.servant, battle)
        if outcome := self._failed(step.servant, "resources"):
            return outcome
        self._read_servants()  # the servant may have changed as well
        return None

    def _raised(self, servant: str, battle: str) -> None:
        self._stuck = None
        self.result.raised.append(servant)
        self.losses[battle] = 0

    def _failed(self, servant: str, read: str) -> str | None:
        """What the roster file says of the account may be out of date. The second time in a row it is something else."""
        if self._stuck == servant:
            return "raise_failed"
        self._stuck = servant
        self._read(read)
        return None

    def _farm(self, step: GrowthStep) -> str | None:
        """One daily quest."""
        self._to_menus()
        where: dict[str, Any] = dict(step.calls[0][1])
        level = max((n for n in LEVELS if n <= where["level"] and n < self._too_hard), default=None)
        if level is None:
            return "too_hard"  # the easiest one was lost
        quest = None
        for class_name in step.classes or (None,):
            try:
                quest = DailyWalk(self.ex.device, sleep=self.ex.sleep).open(where["kind"], class_name, level, True)
                break
            except ValueError as exc:  # it is not there today
                log.warning("%s", exc)
        if quest is None:
            return "no_daily_quest"
        # The config has the party and the enemies of something else
        left = max(self.cfg.farm.max_refills - self.result.refills, 0)
        cfg = replace(self.cfg, farm=replace(self.cfg.farm, runs=1, party=0, max_refills=left), read_party_on_confirm=True)
        root = self.root / f"farm_{self.result.farmed + 1:02d}" if self.root else None
        done = self._navigator(cfg, "farm", root).run()
        self.result.refills += done.refills
        self.result.fallback_turns += done.fallback_turns
        if done.outcome == "defeated":
            log.warning("The daily quest of level %d was lost", quest.level)
            self._too_hard = quest.level
            self._withdraw()
            return None
        if done.outcome != "done":
            return done.outcome
        self.result.farmed += 1
        self._read(EMBERS if where["kind"] == "embers" else "resources")
        return None

    def _summon(self, step: Summon, battle: str) -> None:
        """Who comes can be raised, or be in the party of the next try."""
        for what in step.spends:
            check_spending(self.cfg.policy, what)
        self.summoned[battle] += 1
        self._to_menus()
        device, loc, sleep = self.ex.device, self.ex.loc, self.ex.sleep
        open_fp_summon(device, loc, sleep=sleep)
        done = self._summon_with_quartz(battle) if step.action == "SUMMON_SQ" else self._summon_with_points()
        leave_summon(device, loc, sleep=sleep)
        if done:
            self._read_servants(EMBERS)
            self.losses[battle] = 0

    def _summon_with_points(self) -> bool:
        device, loc, sleep = self.ex.device, self.ex.loc, self.ex.sleep
        tens = min(fp_tens(device, loc, sleep=sleep), TENS)
        if tens < TENS:
            self._out_of.add("SUMMON_FP")
        log.info("Before the next try: %d times ten summons with Friend Points", tens)
        if tens:
            roll_fp_summon(device, loc, multis=tens, sleep=sleep)
        self.result.summons += tens
        return tens > 0

    def _summon_with_quartz(self, battle: str) -> bool:
        """Eleven, where somebody is picked up who would help with this battle."""
        device, loc, sleep = self.ex.device, self.ex.loc, self.ex.sleep
        left = quartz(device, loc, sleep=sleep)
        rated = {}
        if left is not None and left >= QUARTZ.cost:
            rated = rate_pickups(self.roster, battle, [p for p in read_pickups(device, loc, sleep=sleep) if p])
        if not rated:
            log.info("No summon with Saint Quartz: there are %s, and %s", left, "nobody who is picked up would help"
                     if left and left >= QUARTZ.cost else f"{QUARTZ.cost} are needed")
            self._out_of.add("SUMMON_SQ")
            return False
        pickup = max(rated, key=rated.get)
        log.info("Before the next try: eleven summons with Saint Quartz, where %s are picked up", ", ".join(map(str, pickup)))
        left = roll_quartz_summon(device, loc, pickup, sleep=sleep)
        self.result.quartz_summons += 1
        if left < QUARTZ.cost:
            self._out_of.add("SUMMON_SQ")
        return True

    def _read_servants(self, *more: str) -> None:
        self._read(UPDATE if is_scanned(load_roster(self.roster)) else "servants", *more)

    def _read(self, *parts: str) -> None:
        try:
            for _ in scan_into_roster(self.roster, self.ex.device, parts, sleep=self.ex.sleep):
                pass
        except ScanError as e:
            raise ScreenLost(f"The account could not be read again: {e}") from e

    def _levels(self, servant: str) -> list[int]:
        return [e.get("level", 1) for e in load_roster(self.roster)["servants"] if canonical_name(e["name"]) == canonical_name(servant)]


def _named(step: GrowthStep) -> str:
    what = step.skill and f"skill {step.skill}" or step.ascend and "ascension"
    return " ".join(str(part) for part in (step.action, step.servant, step.level and f"Lv.{step.level}", what) if part)
