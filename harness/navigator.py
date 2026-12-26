"""Everything between battles: support, party, results, AP, story scenes. Flow and waits follow FGA's AutoBattle.

The navigator looks at the screen, handles it if it knows it, and looks again. It never taps a screen it does not
know; those go to an `UnknownScreenHandler`, or stop the run.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from . import story_party
from .choices import resolve_choices
from .client import BridgeClient, wave_specs
from .config import Config, ConfigError
from .device import Device
from .executor import Executor, ScreenLost
from .geometry import SCRIPT_TO_IMAGE
from .logging_fmt import emit
from .loop import BattleLoop
from .party_reader import (
    PartySlotRead, choose_best_support_class, party_places, party_support_slot, read_party_from_frames, support_tab,
)
from .party_cards import read_members, read_mystic_code, with_party
from .party_setup import PartyError, PartyWalk
from .policy import may_eat
from .quest_row import NextQuest, read_quest
from .recorder import FrameRecorder
from .roster_scanner import canonical_name, load_roster, remember_party_limit, sync_from_party_read
from .support_ces import CeFilter
from .story_battles import StoryBattle
from .story_menu import CLOSE_LIST, next_quest, way_back
from .support_pick import ENOUGH, Support, good_tabs, read_supports
from .vision import (
    MIN_SIMILARITY, Frame, has_recommended_support_tab, is_apple, is_loading, party_dot, screen_name, support_tabs_shown,
)

log = logging.getLogger("harness")

UNKNOWN_AFTER_S = 5.0  # loading screens and fades are unknown too, so do not ask the handler at once
UNKNOWN_POLLS = 2  # in a row before a screenshot is kept
UNKNOWN_IN_BATTLE_S = 30.0  # longer than any NP animation
SUPPORT_TIMEOUT_S = 30.0
REFRESH_COOLDOWN_S = 10.0  # the game's own limit
LIST_SWIPE_MS = 600  # slow, so that the list does not keep sliding
MAX_VISITS = 15  # times in a row the same screen is handled before giving up
MAX_MENU_VISITS = 3
MAX_STORY_MENU_VISITS = 25  # the way to a quest leads over several of them
LOWEST_BANNER = 1130  # script units; what is further down is under the MENU button, or cut off
# Menu screens in a row without the mark of the next quest, before giving up or leaving. After a quest is cleared, the map
# takes some seconds to open the way to the next place.
MOVIE = 3  # so many times screen_timeout_s
MAX_UNMARKED, UNMARKED_LOOKS = 14, 6
NAME_LOOKS = 4  # how many a quest gets before it is opened without knowing which it is
TERMINAL_SWIPE, TERMINAL_SWIPE_MS = (1050, 650), 800  # heights in the list of the Terminal, slow enough that it does not roll on
MAX_HANDLED = 50  # consecutive screens left to the handler
MAX_RETRIES = 20
BACK_TIMEOUT_S = 10.0  # the support screen has a Back button at the same place, so do not tap twice in a hurry
MAX_BACK_TAPS = 3
# Story: how many class tabs to look at besides "all", and how far down each list. The guests of the story come first in all of
# them, so views with nobody else don't count, up to so many.
GOOD_TABS, LOOKS_PER_TAB, GUEST_LOOKS = 2, 5, 3
STANDS_STILL = 40  # script units; a row has 400
RECOMMEND_TIMEOUT_S = 60.0  # hard quests take the simulator longer than its default one; the party screen can wait

AFTER_BATTLE = {"battle", "results", "drops", "rank_up", "ce_reward", "ce_details", "friend_request", "story"}
PARTY_TRIES, PARTY_SWITCH_S = 4, 1.2
PARTY_LOOKS = 3  # before a party that seems to be another one is put in
BEFORE_PARTY = {"menu", "start_question", "stamina", "support", "party", "story"}


def _strongest(supports: Iterable[Support]) -> Support:
    return max(supports, key=lambda s: s.strength)


def _friends(supports: Iterable[Support]) -> list[story_party.Friend]:
    """Everybody who is known, once."""
    return list(dict.fromkeys(friend for s in supports if (friend := story_party.friend_of(s))))


def _of_friend(supports: Iterable[Support], friend: story_party.Friend) -> list[Support]:
    return [s for s in supports if story_party.friend_of(s) == friend]


def _is_same_view(supports: Sequence[Support], before: Sequence[Support]) -> bool:
    """Whether the list has not moved, because this is its end."""
    return len(supports) == len(before) and all(
        (a.level, a.face, a.guest) == (b.level, b.face, b.guest) and abs(a.point.y - b.point.y) < STANDS_STILL
        for a, b in zip(supports, before))


class UnknownScreenHandler(Protocol):
    """Deals with a screen the navigator does not know, e.g. by asking a vision model where to tap.

    `frame.bgr` is the screenshot in device pixels, the same coordinates that `device.tap` and `device.swipe` take.
    Return True after acting on the screen, False to leave it alone. It is asked again while the screen stays unknown.
    """

    def __call__(self, frame: Frame, device: Device) -> bool: ...


@dataclass
class NavResult:
    outcome: str = ""
    runs: int = 0  # battles finished
    refills: int = 0
    steps: int = 0
    fallback_turns: int = 0
    # Only of a story that goes on after lost battles, see story_run.py
    defeats: int = 0
    farmed: int = 0  # daily quests
    summons: int = 0  # of ten, with Friend Points
    quartz_summons: int = 0  # of eleven, for 30 Saint Quartz each
    raised: list[str] = field(default_factory=list)  # servants, by their names in the roster


class _Stop(Exception):
    """Ends the run at a screen that is the player's decision, or because the goal is reached."""

    def __init__(self, outcome: str) -> None:
        super().__init__(outcome)
        self.outcome = outcome


class Navigator:
    def __init__(
        self,
        cfg: Config,
        executor: Executor,
        mode: str = "farm",
        client: BridgeClient | None = None,
        on_unknown: UnknownScreenHandler | None = None,
        save_frames: str | Path | None = None,
        roster: str | Path | None = None,
        result: NavResult | None = None,
        lost: Collection[str] = (),
    ) -> None:
        """`roster`: the file with the account, which the party of a story battle is made of. `result`: of the run that this
        one goes on with, to count from there. `lost`: battles of the story that were lost before, like "1000008/1"."""
        if mode not in ("farm", "story"):
            raise ValueError(f"Unknown mode: {mode}")
        self.cfg, self.ex, self.mode, self.on_unknown = cfg, executor, mode, on_unknown
        self.client = client or (BridgeClient(cfg.bridge) if cfg.bridge.enabled else None)
        self.root = Path(save_frames) if save_frames else None
        self.roster = Path(roster or cfg.roster_path) if roster or cfg.roster_path else None
        self.recorder = FrameRecorder(self.root) if self.root else None
        self.template = self._load_template() if cfg.support.mode == "template" else None
        self.ces = self._load_ces() if cfg.support.ces else None
        self.result = result or NavResult()
        self.lost = lost
        self.fought: StoryBattle | None = None  # the last battle, if it is known which one of the story it was
        self.last: str | None = None  # last known screen
        self._visits = 0
        self._previous: np.ndarray | None = None  # last dialogue, to notice that it does not advance
        self._from_menu = False
        self._reason: str | None = None  # one of policy.stop_on that has happened
        self._repeat_run: int | None = None  # last battle that offered to repeat the quest
        self._unmarked = 0  # menu screens in a row that do not mark the next quest of the story
        self._unread = 0  # looks in a row at a quest whose name could not be read
        self._unknown_since: float | None = None
        self._loading_since: float | None = None
        self._unknown_polls = 0
        self._unknown_file: Path | None = None  # screenshot of the current run of unknown screens
        self._asked_at = 0.0
        self._handled = 0
        self._battle_screen: str | None = None
        self._battle_scenes = 0
        self._static = 0  # dialogue taps in a row that changed nothing
        self._list_loaded_at = 0.0
        # Support backtrack, once per farm: "pending" -> "inspect" (temporary support) -> "back" -> "done"
        self._backtrack = "pending" if cfg.support.auto_backtrack and mode == "farm" else "done"
        self._temporary_tab = ""
        self._new_support: tuple[int, str] | None = None  # party index and name, to apply once the support is picked
        self._story_support: Support | None = None  # picked for a story quest; its slot shows on the party screen
        self._quest: NextQuest | None = None  # the story quest that was opened last, if its name was readable
        self._plan: story_party.StoryParty | None = None  # to put into the game before this battle
        self._in_view: list[Support] = []  # what the support list showed last

    def _load_template(self) -> np.ndarray:
        path = Path(self.cfg.support.template_path)
        raw = path.read_bytes() if path.is_file() else b""
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE) if raw else None
        if img is None:
            raise ConfigError(f"support.template_path is not a readable image: {path}")
        return img

    def _load_ces(self) -> CeFilter:
        try:
            return CeFilter(self.cfg.support.ces, self.cfg.support.ces_mlb)
        except FileNotFoundError as exc:
            raise ConfigError(f"support.ces: {exc}") from exc

    # -- main loop -----------------------------------------------------------------------------
    @property
    def finished(self) -> bool:
        return self._reason is not None or self.mode == "farm" and 0 < self.cfg.farm.runs <= self.result.runs

    def run(self) -> NavResult:
        """Play until a stop condition; `outcome` says which. Raises ScreenLost on a screen nobody can handle."""
        try:
            while True:
                self._step()
        except _Stop as stop:
            self.result.outcome = stop.outcome
            log.debug("Stopped: %s", stop.outcome)  # the caller reports it
            return self.result
        except ScreenLost as exc:
            if self.recorder:
                self.recorder.lost(self.ex.last_frame, str(exc))
            raise

    def _step(self) -> None:
        frame = self._look()
        name = self._recognise(frame)
        if name is None:
            self._wait_unknown(frame)
            return
        self._unknown_since = self._loading_since = None
        self._unknown_over()
        self._note_reason(name, frame)
        if self.finished and name in ("menu", "start_question", "stamina", "support", "party"):
            raise _Stop(self._reason or "done")
        if self._enter(name, frame):
            getattr(self, f"_on_{name}")(frame)
        self.ex.sleep(self.cfg.delays.poll)

    def _look(self) -> Frame:
        """A new frame, after reconnecting if needed. Stops on the defeat screen, where every option costs something."""
        for _ in range(MAX_RETRIES):
            frame = self.ex.frame()
            if frame.has("withdraw", self.ex.loc.withdraw):
                raise _Stop("defeated")
            retry = frame.find("retry", self.ex.loc.retry)
            if retry is None:
                return frame
            log.warning("Connection lost; tapping Retry")
            self.ex.tap(retry)
            self.ex.sleep(2.0)
        raise ScreenLost("The connection did not come back")

    def _recognise(self, frame: Frame) -> str | None:
        name, loc = screen_name(frame, self.ex.loc), self.ex.loc
        if name is None:  # signs that are too small to trust without knowing what came before
            if self.last in BEFORE_PARTY and party_dot(frame, loc) is not None:
                return "party"
            if self.last in AFTER_BATTLE:
                if frame.has("bond10", loc.ce_reward, 0.75):
                    return "ce_reward"
                if frame.has("ce_details", loc.ce_details):
                    return "ce_details"
        return name

    def _note_reason(self, name: str | None, frame: Frame) -> None:
        what = {"ce_reward": "bond10", "ce_details": "new_ce"}.get(name)
        if name == "results" and "first_reward" in self.cfg.policy.stop_on \
                and frame.has("questreward", self.ex.loc.quest_reward):
            what = "first_reward"
        if self._reason is None and what in self.cfg.policy.stop_on:
            log.info("Stopping after this battle: %s", what)
            self._reason = what

    def _count_step(self) -> None:
        if self.mode == "story" and self.result.steps >= self.cfg.story.max_steps:
            raise _Stop("max_steps")
        self.result.steps += 1

    def _enter(self, name: str, frame: Frame) -> bool:
        """Count the visit. False if the screen is stuck and was given to the handler instead."""
        if name != self.last:
            self._count_step()
            self.last, self._visits, self._handled, self._previous = name, 0, 0, None
            emit("screen", logging.DEBUG, name=name, step=self.result.steps)
            if self.recorder:
                self.recorder.screen(self.result.steps, name, frame)
        self._visits += 1
        most = MAX_VISITS if name != "menu" else MAX_MENU_VISITS if self.mode == "farm" else MAX_STORY_MENU_VISITS
        if self._visits <= most:
            return True
        if not self._ask(frame):
            raise ScreenLost(f"Stuck on the {name} screen")
        self._visits = 0
        return False

    # -- unknown screens -----------------------------------------------------------------------
    def _ask(self, frame: Frame) -> bool:
        self._asked_at = self.ex.clock()
        if self.on_unknown is None or not self.on_unknown(frame, self.ex.device):
            return False
        self._handled += 1
        if self._handled > MAX_HANDLED:
            raise ScreenLost(f"The unknown-screen handler made no progress in {MAX_HANDLED} attempts")
        self._count_step()
        return True

    def _unknown_over(self) -> None:
        self._unknown_polls, self._unknown_file = 0, None

    def _save_unknown(self, frame: Frame, again: bool = False) -> None:
        """Keep one screenshot per run of unknown screens, to write a rule for it later. `again` replaces it."""
        if not self.cfg.save_unknown_dir or self._unknown_file is not None and not again:
            return
        path = self._unknown_file
        if path is None:
            folder = Path(self.cfg.save_unknown_dir)
            stem, n = f"unknown_{time.strftime('%Y%m%d_%H%M%S')}_{self.mode}", 1
            path = folder / f"{stem}.png"
            while path.exists():  # another one in the same second
                n += 1
                path = folder / f"{stem}_{n}.png"
            self._unknown_file = path  # also after an error, so that it is reported only once
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(cv2.imencode(".png", frame.bgr)[1].tobytes())
        except OSError as exc:
            log.warning("Could not save the unknown screen %s: %s", path, exc)
        else:
            log.info("Unknown screen; screenshot %s: %s", "updated" if again else "saved", path)

    @property
    def patience(self) -> float:
        """How long the game may show something that is not known. After a chapter of the story there is a movie: that of Fuyuki
        takes 1:57."""
        return self.cfg.screen_timeout_s * (MOVIE if self.mode == "story" else 1)

    def _wait_unknown(self, frame: Frame) -> None:
        if is_loading(frame, self.ex.loc):  # known, but there is nothing to do; it only must not last forever
            self._unknown_over()
            now = self.ex.clock()
            self._loading_since = now if self._loading_since is None else self._loading_since
            if now - self._loading_since >= self.cfg.screen_timeout_s:
                raise ScreenLost(f"The game was still loading after {self.cfg.screen_timeout_s:.0f}s")
            self._unknown_since = None  # what comes next gets its full time
            self.ex.sleep(self.cfg.delays.poll)
            return
        self._loading_since = None
        self._unknown_polls += 1
        if self._unknown_polls >= UNKNOWN_POLLS:
            self._save_unknown(frame)
        now = self.ex.clock()
        if self._unknown_since is None:
            self._unknown_since = self._asked_at = now
        if now - self._asked_at >= UNKNOWN_AFTER_S and not self.finished and self._ask(frame):
            self._unknown_since = None
        elif now - self._unknown_since >= self.patience:
            if self.finished:
                raise _Stop(self._reason or "done")
            self._save_unknown(frame, again=True)  # the first one may show the loading screen before the popup
            raise ScreenLost(f"No known screen for {self.patience:.0f}s")
        self.ex.sleep(self.cfg.delays.poll)

    # -- battle --------------------------------------------------------------------------------
    def _on_battle(self, frame: Frame) -> None:
        if self._backtrack != "done":
            log.warning("The battle started without the party screen, so the support was not matched to the party")
            self._backtrack = "done"
        number = self.result.runs + 1
        recorder = FrameRecorder(self.root / f"battle_{number:02d}") if self.root else None
        self._battle_screen, self._battle_scenes = None, 0
        loop = BattleLoop(self.cfg, self.ex, self.client, recorder, self._in_battle, number)
        quest, self._quest, self._plan = self._quest, None, None  # the next battle needs others
        outcome = loop.run()
        self.result.fallback_turns += loop.fallback_turns
        self.fought = self._which(quest, loop) if self.mode == "story" else None
        if outcome not in ("won", "ended"):
            raise _Stop(outcome)
        self.result.runs += 1

    @staticmethod
    def _which(quest: NextQuest | None, loop: BattleLoop) -> StoryBattle | None:
        """The battle of the story that was played, by the name of the quest and by the enemies."""
        named, found = quest.battles if quest else (), loop.state.found.battles if loop.state.found else ()
        keys = {b.key for b in found}
        battles = [b for b in named if b.key in keys] or found or named
        return story_party.hardest(battles) if battles else None

    def _in_battle(self, frame: Frame, waited: float) -> str | None:
        """Story scenes can interrupt a battle or replace its result screen."""
        name, before = screen_name(frame, self.ex.loc), self._battle_screen
        self._battle_screen = name
        if name is None:
            if waited >= UNKNOWN_IN_BATTLE_S and is_loading(frame, self.ex.loc):
                return None
            if waited >= UNKNOWN_IN_BATTLE_S:  # attack animations are unknown too, so not after a few polls
                self._save_unknown(frame)
            if waited >= UNKNOWN_IN_BATTLE_S and self.ex.clock() - self._asked_at >= UNKNOWN_AFTER_S:
                return "wait" if self._ask(frame) else None
            return None
        self._unknown_over()
        if name in ("battle", "defeated", "retry") or name != before:
            return None  # one matching frame can be a battle effect
        if name == "story":
            self._battle_scenes += 1
            if self.cfg.story.skip_cutscenes and self._battle_scenes > MAX_VISITS:
                raise ScreenLost("A story scene in battle could not be skipped")
            self._on_story(frame)
            return "wait"
        return "won" if name in AFTER_BATTLE else "ended"

    # -- before the battle ---------------------------------------------------------------------
    def _on_menu(self, frame: Frame) -> None:
        if self.mode == "farm":
            if (self.result.runs or self._backtrack == "back") and not self._from_menu:
                raise _Stop("quest_list")  # started past the list, so the top quest may be a different one
            self._from_menu = True
            self.ex.tap(self.ex.loc.top_quest)
        else:
            self._open_story(frame)
        self.ex.sleep(self.cfg.delays.navigation)

    def _open_story(self, frame: Frame) -> None:
        """One step towards the next quest of the main story: from the Terminal to the map of its chapter, to the quests of a
        place, to the quest. All of them are menu screens and have the same mark."""
        loc, point = self.ex.loc, next_quest(frame)
        if point is not None and point.y <= LOWEST_BANNER:
            self._unmarked = 0
            if self.cfg.story.auto_party and way_back(frame) == CLOSE_LIST and not self._note_quest(frame, point):
                self._unread += 1
                if self._unread < NAME_LOOKS:  # the list may still be opening
                    return
                log.warning("The name of the next quest is not one that the story database has, so no party is chosen for it")
            self._unread = 0
            self.ex.tap(point)
            return
        self._unmarked += 1
        if self._unmarked > MAX_UNMARKED:
            raise _Stop("no_story_quest")
        if point is None and self._unmarked <= UNMARKED_LOOKS:  # the screen may still be opening
            return
        back = way_back(frame) if point is None else None
        if back is not None:
            log.info("No quest is marked as the next one here; going back")
            self.ex.tap(loc.back_button)
        else:
            self.ex.swipe(loc.terminal_list(TERMINAL_SWIPE[0]), loc.terminal_list(TERMINAL_SWIPE[1]), TERMINAL_SWIPE_MS)

    def _note_quest(self, frame: Frame, point: Point) -> bool:
        """Read which quest is opened now, to choose the party for its next battle. False if its name can't be read, or not yet."""
        self._quest = read_quest(frame, point)
        if self._quest is not None:
            log.info("Next quest: %s", self._quest)
        return self._quest is not None

    def _battle_to_plan(self) -> StoryBattle | None:
        """The battle that comes now, if a party can be chosen for it. Otherwise the one that is there goes."""
        if not self.cfg.story.auto_party or self._quest is None or not self._quest.battles:
            return None
        battle, geo = story_party.hardest(self._quest.battles), self.ex.loc.geo
        if battle.limited:
            log.info("%s only allows certain servants, so the party of the game is kept", battle.name)
        elif self.roster is None or not self.roster.is_file():
            log.warning("No party can be chosen before the account was read: python -m harness roster --scan --execute")
        elif abs(geo.screen_w * 9 - geo.screen_h * 16) > 32:
            log.warning("A party can only be put in on a 16:9 screen, so the one of the game is kept")
        else:
            return battle
        return None

    def _on_start_question(self, frame: Frame) -> None:
        """Some quests of the story first show a scene, and let the party be chosen right before the battle. The game asks about
        that after the tap on the quest, with the menu still visible behind it."""
        button = frame.find("start_yes", self.ex.loc.start_yes)
        if button is not None:  # otherwise the window is still opening
            self.ex.tap(button)
            self.ex.sleep(self.cfg.delays.navigation)

    def _on_inventory_full(self, frame: Frame) -> None:
        raise _Stop("inventory_full")

    def _on_stamina(self, frame: Frame) -> None:
        kind, loc = self.cfg.farm.refill_apple, self.ex.loc
        if kind == "none" or self.result.refills >= self.cfg.farm.max_refills:
            raise _Stop("out_of_ap")
        self.ex.tap(loc.stamina_scroll(bottom=kind in ("cobalt", "bronze")))
        self.ex.sleep(0.5)
        frame = self._look()
        if not is_apple(frame, loc, kind):
            log.warning("The %s apple is not at its place in the AP list; not tapping anything", kind)
            raise _Stop("refill_failed")
        if not may_eat(frame, loc, kind, self.cfg.policy):
            log.warning("policy.keep_apples keeps %d %s apples", self.cfg.policy.keep_apples[kind], kind)
            raise _Stop("apples_kept")
        ok = loc.stamina_ok
        area = loc.repeat._replace(x=ok.x - 200, y=ok.y - 60, w=400, h=120)
        before = frame.crop(area)
        self.ex.tap(loc.apple(kind))
        self.ex.sleep(1.0)
        if self._look().score(before, area)[0] > 0.90:
            log.warning("The confirmation for the %s apple did not open", kind)
            raise _Stop("refill_failed")
        self.ex.tap(ok)
        self.result.refills += 1
        log.info("Used a refill (%s), %d of %d", kind, self.result.refills, self.cfg.farm.max_refills)
        self.ex.sleep(self.cfg.delays.navigation)

    # -- party ---------------------------------------------------------------------------------
    def _on_party(self, frame: Frame) -> None:
        frame = self._select_party(frame)
        if self._plan is not None:
            frame = self._put_party(frame)
        known = self._place_story_support(frame) | self._recognise_party(frame)
        if self._backtrack == "inspect":
            self._backtrack = "back" if self._inspect_party(frame) else "done"
        elif self._backtrack != "back" and (
                known or self._visits == 1 and (self.mode == "story" or self.cfg.read_party_on_confirm)):
            self._apply_party(self._read_party(frame), own=self._own_levels(self._support_slot(frame)))
        if self._backtrack == "back":
            self._leave_party()
            return
        self.ex.tap(self.ex.loc.start_quest)
        self.ex.sleep(self.cfg.delays.navigation)

    def _put_party(self, frame: Frame) -> Frame:
        """Put the party that was planned with this friend into the game, and return its screen. If that does not work, the
        party that was there goes."""
        plan, self._plan = self._plan, None
        before, party = party_dot(frame, self.ex.loc), self.cfg.recommended_party - 1
        walk = PartyWalk(self.ex.device, say=log.info, sleep=self.ex.sleep)
        planned_for = load_roster(self.roster).get("_party_limit")  # the highest cost that the game allows
        try:
            walk.show(party)
            limit = planned_for or walk.limit()
            for _ in range(2):
                if limit != planned_for:  # it was not known, or has become another one
                    plan = story_party.plan(self.roster, plan.battle, [plan.friend], limit, self._party_to_keep(plan.battle))
                if self._is_there(plan):
                    log.info("Party %d is the right one already", party + 1)
                    story_party.remember_party(self.roster, plan.members)
                    break
                log.info("Putting the chosen party into party %d: %s", party + 1, ", ".join(str(m.servant) for m in plan.members))
                try:
                    walk.set_party(plan.members, party, overwrite=True, known=story_party.last_party(self.roster))
                    story_party.remember_party(self.roster, plan.members)
                    break
                except PartyError:
                    if walk.seen_limit in (None, limit):
                        raise
                    planned_for, limit = limit, walk.seen_limit
        except (PartyError, ValueError) as exc:
            log.warning("The chosen party was not put in, so the one of before goes: %s", exc)
            if before is not None:
                walk.show(before)
        finally:
            if walk.seen_limit:
                remember_party_limit(self.roster, walk.seen_limit)
        return self._look()

    def _is_there(self, plan: story_party.StoryParty) -> bool:
        """Whether the party on the screen is the one of the plan. If it seems to be another one, the pictures of the servants may
        still be loading: a second look costs much less than to put somebody in again."""
        known = story_party.last_party(self.roster)
        for look in range(PARTY_LOOKS):
            if look:
                self.ex.sleep(1.0)
            shown = self._look()
            if plan.is_in(read_members(shown, self.ex.loc), party_support_slot(shown, self.ex.loc), known):
                return True
        return False

    def _select_party(self, frame: Frame) -> Frame:
        """Switch to the party of the config, like FGA's PartySelection. The game shows the one that was used last."""
        if self.mode != "farm" or not (wanted := self.cfg.farm.party):
            return frame
        for _ in range(PARTY_TRIES):
            if (shown := party_dot(frame, self.ex.loc)) == wanted - 1:
                return frame
            if shown is not None:  # tapping the dot of the party that is shown would block Start Quest
                log.info("Switching from party %d to party %d", shown + 1, wanted)
                self.ex.tap(self.ex.loc.party_dot(wanted - 1))
            self.ex.sleep(PARTY_SWITCH_S)
            frame = self._look()
        raise ScreenLost(f"Party {wanted} was not selected")

    def _read_party(self, frame: Frame) -> list[PartySlotRead]:
        """Look again after the status bars have changed, until both of their views were seen."""
        cfg, frames = self.cfg.party_read, [frame]
        while True:
            # The later looks come at another interval, in case the first one matches the rhythm of the bars.
            self.ex.sleep_exactly(cfg.interval_s if len(frames) == 1 else cfg.interval_s / 2)
            frames.append(self._look())
            if self.recorder:
                self.recorder.screen(self.result.steps, f"party{len(frames)}", frames[-1])
            places = party_places(frame, self.ex.loc)
            reads = [replace(read, slot=places.index(read.slot)) for read in read_party_from_frames(frames, self.ex.loc)
                     if read.slot in places]
            both = any(r.np_level for r in reads) and any(r.append2 is not None for r in reads)
            if both or len(frames) >= cfg.max_frames:
                break
        for r in reads:
            log.info("Party slot %d: skills %s, NP %s, append 2: %s, append 5: %s", r.slot + 1,
                     "/".join(map(str, r.skill_levels)) if r.skill_levels else "?",
                     *("?" if v is None else v for v in (r.np_level, r.append2, r.append5)))
        if self.cfg.roster_path:
            self._sync_roster(reads, self._support_slot(frame))
        return reads

    def _support_slot(self, frame: Frame) -> int | None:
        """Place of the support in the party of the config, which has no gaps."""
        slot, places = party_support_slot(frame, self.ex.loc), party_places(frame, self.ex.loc)
        return places.index(slot) if slot in places else None

    def _sync_roster(self, reads: list[PartySlotRead], support: int | None) -> None:
        """Keep the roster file up to date. It is only a by-product, so nothing that goes wrong here stops the run."""
        if support is None:
            log.warning("The support's slot is not recognisable; not updating the roster with somebody else's servant")
            return
        try:
            sync_from_party_read(self.cfg.roster_path, self.cfg.party, reads, self.cfg.ces, support_slot=support)
        except Exception as exc:
            log.warning("Could not update the roster %s: %s", self.cfg.roster_path, exc)
        else:
            log.info("Updated the roster: %s", self.cfg.roster_path)

    def _own_levels(self, support: int | None) -> dict[int, dict[str, Any]]:
        """What the roster has about the own servants, by slot. Only for the story, where the config does not know the party."""
        if self.mode != "story" or support is None or self.roster is None or not self.roster.is_file():
            return {}
        known = {canonical_name(entry["name"]): entry for entry in load_roster(self.roster)["servants"]}
        return {slot: known[name] for slot, spec in enumerate(self.cfg.party)
                if slot != support and (name := canonical_name(spec)) in known}

    def _apply_party(self, reads: list[PartySlotRead], skip: int | None = None,
                     own: dict[int, dict[str, Any]] | None = None) -> None:
        """Use the levels that were read. The others are those of `own`, or else keep their configured value."""
        size, update = len(self.cfg.party), {}
        for name, attribute, default in (("np_levels", "np_level", 1), ("skill_levels", "skill_levels", [10, 10, 10]),
                                         ("append2", "append2", 0), ("append5", "append5", 0)):
            found = {r.slot: getattr(r, attribute) for r in reads if r.slot < size and r.slot != skip}
            found = {slot: entry[attribute] for slot, entry in (own or {}).items() if attribute in entry} | {
                slot: list(value) if isinstance(value, tuple) else value for slot, value in found.items() if value is not None}
            if found:
                old = getattr(self.cfg, name) or [default] * size
                update[name] = [found.get(slot, value) for slot, value in enumerate(old)]
        self.cfg = replace(self.cfg, **update)

    def _inspect_party(self, frame: Frame) -> bool:
        """Read the party behind the temporary support. True if another support has to be picked."""
        reads, support = self._read_party(frame), self._support_slot(frame)
        tab = self._recommended_tab(reads, support) or choose_best_support_class(
            self.cfg.party, support, resolve_choices(self.cfg))
        if tab == "all":  # nothing to go by
            tab = self.cfg.support.class_tab
        swap = tab != self._temporary_tab or self.template is not None
        if not swap:
            self._apply_party(reads)
        elif support is not None:
            self._apply_party(reads, skip=support)  # those levels belong to the support that is sent away
        else:
            log.warning("The support's slot is not recognisable; keeping the configured levels")
        self.cfg = replace(self.cfg, support=replace(self.cfg.support, class_tab=tab))
        log.info("Support class for this party: %s (%s)", tab, "going back for it" if swap else "already picked")
        if not swap:
            self._rename_support()
        return swap

    def _recommended_tab(self, reads: list[PartySlotRead], support: int | None) -> str | None:
        """The class tab of the support that clears best with this party in the bridge's simulator, or None."""
        if not self.cfg.support.use_bridge_recommend or self.client is None:
            return None
        if support is None:
            log.warning("The support's slot is not recognisable, so the bridge cannot be asked about the own party")
            return None
        mine = self._own_servants(reads, support)
        if not mine:
            return None
        log.info("Asking the bridge which support suits %s", ", ".join(s["name"] for s in mine))
        answer = self.client.recommend_support(
            mine, use_lookahead=True, timeout=RECOMMEND_TIMEOUT_S, quest_waves=wave_specs(self.cfg.waves) or None)
        best = answer.get("recommended") if isinstance(answer, dict) else None
        tab = support_tab(best.get("class_name")) if isinstance(best, dict) else None
        if tab is None:
            log.warning("No usable recommendation from the bridge; choosing the support class by NP card type")
            return None
        rate, turns = best.get("three_turn_rate"), best.get("avg_turns")
        log.info("Recommended support: %s (%s), 3-turn clear rate %s, average turns %s -> class tab %s",
                 best.get("name"), best["class_name"], f"{rate:.0%}" if isinstance(rate, (int, float)) else "?",
                 f"{turns:.1f}" if isinstance(turns, (int, float)) else "?", tab)
        self._compare_support(support, best.get("name"))
        return tab

    def _compare_support(self, slot: int, name: object) -> None:
        """Say so if the recommended servant is not the configured support, and prepare the rename if it is wanted."""
        from sheba.servant_lookup import find_servant

        def identity(spec: object) -> tuple[str, str] | None:  # "koyan" and "Koyanskaya of Light" are the same
            try:
                servant = find_servant(spec) if isinstance(spec, str) else None
            except ValueError:
                return None
            return servant and (servant.name, servant.class_name)

        if slot >= len(self.cfg.party):
            log.warning("The support is in slot %d, but the configured party has only %d member(s)",
                        slot + 1, len(self.cfg.party))
            return
        new, configured = identity(name), self.cfg.party[slot]
        if new is None:
            log.warning("The recommended support %r is not a known servant; keeping %s in slot %d", name, configured, slot + 1)
        elif new != identity(configured):
            update = self.cfg.support.update_runtime_support_name
            log.warning("The recommended support is %s, but the configured party has %s in slot %d; battles are planned "
                        "with %s", name, configured, slot + 1, "the recommended one" if update else
                        "the configured one (see support.update_runtime_support_name)")
            if update:
                self._new_support = slot, name

    def _rename_support(self) -> None:
        """Put the recommended support into the party of this run. The config file is not touched."""
        if self._new_support is None:
            return
        (slot, name), self._new_support = self._new_support, None
        party = list(self.cfg.party)
        old, party[slot] = party[slot], name
        # Config rejects choices for servants outside the party.
        choices = {k: v for k, v in self.cfg.choice_skills.items() if k in party}
        self.cfg = replace(self.cfg, party=party, choice_skills=choices)
        log.info("Support in slot %d for this run: %s -> %s", slot + 1, old, name)

    def _recognise_party(self, frame: Frame) -> bool:
        """Plan the battles of the story, where any party can be chosen, with the one on the screen. True if the config has
        another one, so that its levels have to be read."""
        if self.mode != "story" and not self.cfg.read_party_on_confirm:
            return False
        try:
            members = read_members(frame, self.ex.loc)
        except (OSError, ValueError) as exc:  # the portraits were not downloaded
            log.warning("The party cannot be recognised, so battles are planned with the configured one: %s", exc)
            return False
        cfg = with_party(self.cfg, members, read_mystic_code(frame, self.ex.loc))
        changed = cfg.party != self.cfg.party
        if changed or cfg != self.cfg:
            log.info("The party on the screen: %s, craft essences %s, Mystic Code %s", ", ".join(cfg.party),
                     ", ".join(ce or "-" for ce in cfg.ces) or "-", cfg.mystic_code or "-")
        self.cfg = cfg
        return changed

    def _place_story_support(self, frame: Frame) -> bool:
        """Plan the battle with the support that was picked for this story quest. True if the party has changed, so that
        its levels have to be read."""
        support, self._story_support = self._story_support, None
        if support is None:
            return False
        if support.face is None:
            log.warning("It is not certain who the support is; battles are planned with the configured one")
            return False
        slot = self._support_slot(frame)
        if slot is None or slot >= len(self.cfg.party):
            log.warning("The support's slot is %s; battles are planned with the configured party",
                        "not recognisable" if slot is None else f"{slot + 1}, outside the configured party")
            return False
        self._new_support = slot, support.face.spec
        self._rename_support()
        if self.cfg.ces and self.cfg.ces[slot]:  # that was the craft essence of another support
            self.cfg = replace(self.cfg, ces=[ce if i != slot else "" for i, ce in enumerate(self.cfg.ces)])
        return True

    def _own_servants(self, reads: list[PartySlotRead], support: int) -> list[dict]:
        """The party without the support, for the bridge. Levels that were not read keep their configured value."""
        cfg, seen, out = self.cfg, {r.slot: r for r in reads}, []
        for slot, name in enumerate(cfg.party):
            if slot == support:
                continue
            spec, read = {"name": name}, seen.get(slot)
            for key, configured in (("np_level", cfg.np_levels), ("append2", cfg.append2), ("append5", cfg.append5)):
                level = getattr(read, key, None)
                if level is None and configured:
                    level = configured[slot]
                if level is not None:
                    spec[key] = level
            if read and read.skill_levels:  # otherwise the server uses its default
                spec["skill_levels"] = list(read.skill_levels)
            if cfg.ces and cfg.ces[slot]:
                spec["ce"] = cfg.ces[slot]
            out.append(spec)
        return out

    def _leave_party(self) -> None:
        for _ in range(MAX_BACK_TAPS):
            self.ex.tap(self.ex.loc.back)
            end = self.ex.clock() + BACK_TIMEOUT_S
            while self.ex.clock() < end:
                self.ex.sleep(self.cfg.delays.poll)
                if self._recognise(self._look()) != "party":
                    return
        raise ScreenLost("Could not go back from the party screen to the support list")

    # -- support -------------------------------------------------------------------------------
    def _on_support(self, frame: Frame) -> None:
        if self.mode == "story" and not self.cfg.story.auto_pick_support:
            if not self._ask(frame):
                raise _Stop("support")
            return
        if self._backtrack == "back":
            self._backtrack = "done"
        elif self._backtrack != "done":
            if self._pick_temporary_support():
                self._backtrack = "inspect"
                self.ex.sleep(self.cfg.delays.navigation)
                return
            self._backtrack = "done"  # nobody to go on with, so handle the empty list as usual
        plain = self.template is None and self.ces is None
        if not (self.mode == "story" and plain and self._pick_story_support()) and not self._select_support():
            raise _Stop("support_not_found")
        self._rename_support()
        self.ex.sleep(self.cfg.delays.navigation)

    def _wait_supports(self) -> tuple[Frame, bool]:
        """Wait until the list has loaded. The flag is False if it is empty."""
        end = self.ex.clock() + SUPPORT_TIMEOUT_S
        while True:
            frame, loc = self._look(), self.ex.loc
            if support_tabs_shown(frame, loc):  # otherwise a dialog covers the screen
                some = (frame.has("support_region_tool", loc.support_setup_button, 0.75)
                        or frame.has("guest", loc.support_guest))
                if some or frame.has("support_not_found", loc.support_not_found):
                    self._list_loaded_at = self.ex.clock()
                    return frame, some
            if self.ex.clock() >= end:
                raise ScreenLost("The support list did not load")
            self.ex.sleep(self.cfg.delays.poll)

    def _pick_class(self, tab: str | None = None) -> tuple[Frame, bool]:
        frame, _ = self._wait_supports()
        self._tap_class(frame, tab or self.cfg.support.class_tab)
        return self._wait_supports()

    def _tap_class(self, frame: Frame, tab: str) -> None:
        """The tabs of story quests are at other places, because there is one more of them."""
        recommended = has_recommended_support_tab(frame, self.ex.loc)
        log.debug("Support tab: %s (%s bar)", tab, "story" if recommended else "usual")
        self.ex.tap(self.ex.loc.support_class(tab, recommended))
        self.ex.sleep(0.5)

    def _refresh_supports(self) -> None:
        end = self._list_loaded_at + REFRESH_COOLDOWN_S
        while self.ex.clock() < end and not self._look().has("support_refresh", self.ex.loc.support_refresh_icon):
            self.ex.sleep(0.5)
        self.ex.tap(self.ex.loc.support_refresh)
        self.ex.sleep(1.0)
        self.ex.tap(self.ex.loc.support_refresh_yes)
        self.ex.sleep(1.0)

    def _pick_temporary_support(self) -> bool:
        """Take the first support, only to get to the party screen. Does not refresh the list."""
        for tab in dict.fromkeys((self.cfg.support.class_tab, "all")):
            if self._pick_class(tab)[1]:
                log.info("Taking a temporary support (%s) to look at the party", tab)
                self.ex.tap(self.ex.loc.first_support)
                self._temporary_tab = tab
                return True
        return False

    def _pick_story_support(self) -> bool:
        """For a story quest: whom the party model wants for the battle that comes, together with the own party. If it is not
        known which battle that is, the one that is most likely to win any. Looks through "all" and the class tabs that suit the
        battle, until somebody is about as good as the best one that the model can think of. False if none is readable, and
        nobody is picked then."""
        first = self._supports_in_view("all", 0)
        if not first:
            return False
        good, battle, self._plan = good_tabs(self._look(), self.ex.loc), self._battle_to_plan(), None
        wishes = self._wishes(battle) if battle else None
        seen: list[tuple[Support, str, int]] = []  # and where it was
        for tab in ["all", *wishes.tabs(good)] if wishes else [*good[:GOOD_TABS], "all"]:
            for depth, found in self._look_through(tab, first if not seen and tab == "all" else None):
                known = _friends(s for s, _, _ in seen)
                seen += [(s, tab, depth) for s in found]
                if not wishes:
                    if found and (best := _strongest(found)).strength >= ENOUGH:
                        return self._take_support(best)
                    continue
                new = [friend for friend in _friends(found) if friend not in known]
                if new and (plan := self._plan_party(battle, new)) and wishes.is_near(plan):
                    log.info("Found somebody as good as that among %d friends", len(known) + len(new))
                    self._use_plan(plan)
                    return self._take_support(_strongest(_of_friend(found, plan.friend)))
        if not seen:
            return False
        if wishes and (friends := _friends(s for s, _, _ in seen)) and (plan := self._plan_party(battle, friends)):
            places = [(depth, tab) for s, tab, depth in seen if story_party.friend_of(s) == plan.friend]
            if friend := self._find_friend(plan.friend, places):
                self._use_plan(plan)
                return self._take_support(friend)
            log.warning("The friend of the plan is not in the list any more, so the party of the game is kept")
        _, tab, depth = max(seen, key=lambda x: x[0].strength)
        for step in range(depth + 1):  # go back to where the strongest one was
            found = self._supports_in_view(tab, step)
        return bool(found) and self._take_support(_strongest(found))

    def _look_through(self, tab: str, first: list[Support] | None = None) -> Iterator[tuple[int, list[Support]]]:
        """The supports of a tab, one view after the other. `first`: what is in view if this tab is open already."""
        before, looks = [], 0
        for depth in range(LOOKS_PER_TAB + GUEST_LOOKS):
            found = first if first is not None and not depth else self._supports_in_view(tab, depth)
            if not found if not depth else _is_same_view(found, before):
                return  # an empty list, or the end of it
            yield depth, found
            before = found
            looks += not found or not all(s.guest for s in found)
            if looks == LOOKS_PER_TAB:
                return

    def _find_friend(self, friend: story_party.Friend, places: list[tuple[int, str]]) -> Support | None:
        """`places`: how far down which tabs this friend was seen. The list does not stop at the same place every time, so look
        after each step, and go one further than before."""
        if there := _of_friend(self._in_view, friend):
            return _strongest(there)
        nearest = {}
        for depth, tab in sorted(places, key=lambda place: place[0]):
            nearest.setdefault(tab, depth)
        for tab, last in nearest.items():
            for depth in range(last + 2):
                found = self._supports_in_view(tab, depth)
                if there := _of_friend(found, friend):
                    return _strongest(there)
                if not found and not depth:
                    break  # an empty list
        return None

    def _party_to_keep(self, battle: str) -> Sequence[story_party.Member]:
        """The party of the last battle stays if it is about as good as the best one. Not where it was lost: there the best one
        goes, or somebody who was raised for this battle could be left out."""
        return () if battle in self.lost else story_party.last_party(self.roster)

    def _wishes(self, battle: StoryBattle) -> story_party.Wishes | None:
        """None if no party can be planned for this battle."""
        try:
            wishes = story_party.wishes(self.roster, battle.key, current=self._party_to_keep(battle.key))
        except (OSError, ValueError) as exc:
            log.warning("No party was chosen for %s: %s", battle.name, exc)
            return None
        log.info("Next battle: %s (%s)", battle.name, battle.key)
        log.info(wishes.text(story_party.servant_name))
        return wishes

    def _plan_party(self, battle: StoryBattle, friends: list[story_party.Friend]) -> story_party.StoryParty | None:
        try:
            return story_party.plan(self.roster, battle.key, friends, current=self._party_to_keep(battle.key))
        except (OSError, ValueError) as exc:
            log.warning("No party was chosen for %s: %s", battle.name, exc)
            return None

    def _use_plan(self, plan: story_party.StoryParty) -> None:
        self._plan = plan
        for reason in plan.reasons(story_party.servant_name):
            log.info(reason)

    def _supports_in_view(self, tab: str, depth: int) -> list[Support]:
        """Show the list of this tab, or the next part of it if `depth` is not 0, and read it."""
        if depth:
            self.ex.swipe(*self.ex.loc.support_swipe, LIST_SWIPE_MS)
        else:
            self._in_view = []
            if not self._pick_class(tab)[1]:
                return []
            self.ex.tap(self.ex.loc.support_list_top)  # it may have been left scrolled down
        self.ex.sleep(0.5)
        self._in_view = read_supports(self._look(), self.ex.loc)
        return self._in_view

    def _take_support(self, support: Support) -> bool:
        log.info("Support for this story quest: %s", support)
        self._story_support = support
        self.ex.tap(support.point)
        return True

    def _select_support(self) -> bool:
        cfg = self.cfg.support
        first = self.template is None and self.ces is None
        for refresh in range(cfg.max_refreshes + 1):
            if refresh:
                log.info("No matching support; refreshing the list (%d of %d)", refresh, cfg.max_refreshes)
                self._refresh_supports()
            frame, some = self._pick_class()
            if some and (first or self._scan_supports(frame)):
                if first:
                    self.ex.tap(self.ex.loc.first_support)
                return True
        if self.mode == "story" and not first:
            # Story quests often offer only their own guests, who match neither the template nor the craft essences.
            log.info("The configured support is not here; taking the first one")
            self._tap_class(frame, "all")
            if self._wait_supports()[1]:
                self.ex.tap(self.ex.loc.first_support)
                return True
        return False

    def _scan_supports(self, frame: Frame) -> bool:
        """Look for the wanted support from the top of the list, scrolling down, and tap it."""
        loc = self.ex.loc
        if (point := self._find_support(frame)) is None:  # the list may have been left scrolled down
            self.ex.tap(loc.support_list_top)
            self.ex.sleep(0.5)
            frame = self._look()
        for scroll in range(self.cfg.support.max_scrolls + 1):
            if scroll:
                self.ex.swipe(*loc.support_swipe, LIST_SWIPE_MS)
                self.ex.sleep(0.5)
                frame = self._look()
            if point := point or self._find_support(frame):
                self.ex.tap(point)
                return True
        return False

    def _find_support(self, frame: Frame) -> Point | None:
        """A support in view with one of the wanted craft essences, the template, or both, whatever is asked for."""
        loc = self.ex.loc
        areas = [loc.support_list] if self.ces is None else [loc.support_row(y) for y in self.ces.rows(frame, loc)]
        if self.template is None:
            return areas[0].center if areas else None
        factor = SCRIPT_TO_IMAGE / loc.geo.scale  # the template was cropped at device resolution
        interp = cv2.INTER_AREA if factor <= 1 else cv2.INTER_CUBIC
        template = cv2.resize(self.template, None, fx=factor, fy=factor, interpolation=interp)
        for area in areas:
            score, centre = frame.score(template, area)
            if score >= MIN_SIMILARITY:
                return centre
        return None

    # -- after the battle ----------------------------------------------------------------------
    def _on_results(self, frame: Frame) -> None:
        for _ in range(3):  # the first taps only finish the counting animations
            self.ex.tap(self.ex.loc.result_next)
            if self.cfg.policy.stop_on:  # the next tap could close a reward that nobody has seen
                frame = self._look()
                name = self._recognise(frame)
                self._note_reason(name, frame)
                if name != "results":
                    return

    def _on_drops(self, frame: Frame) -> None:
        self.ex.tap(self.ex.loc.drops_next.center)

    def _on_rank_up(self, frame: Frame) -> None:
        self.ex.tap(self.ex.loc.middle)

    _on_ce_reward = _on_touch = _on_rank_up

    def _on_ce_details(self, frame: Frame) -> None:
        self.ex.tap(self.ex.loc.ce_details_close)

    def _on_interlude(self, frame: Frame) -> None:
        self.ex.tap(self.ex.loc.interlude_close.center)

    def _on_notice(self, frame: Frame) -> None:
        self.ex.tap(frame.find("notice_close", self.ex.loc.notice_close))
        self.ex.sleep(self.cfg.delays.navigation)

    def _on_news(self, frame: Frame) -> None:
        self.ex.tap(frame.find("news_close", self.ex.loc.news_close))
        self.ex.sleep(self.cfg.delays.navigation)

    def _on_help(self, frame: Frame) -> None:
        self.ex.tap(frame.find("help_close", self.ex.loc.help_close))
        self.ex.sleep(self.cfg.delays.navigation)

    def _on_friend_request(self, frame: Frame) -> None:
        if self.cfg.farm.decline_friend_request:
            self.ex.tap(self.ex.loc.friend_request_reject)
        elif not self._ask(frame):
            raise _Stop("friend_request")

    def _on_repeat(self, frame: Frame) -> None:
        button = frame.find("repeat", self.ex.loc.repeat)
        if self.mode == "farm" and not self.finished:
            self.ex.tap(button)
        else:
            self.ex.tap(self.ex.loc.repeat_close(button))
        self.ex.sleep(self.cfg.delays.navigation)
        if self.finished:
            raise _Stop(self._reason or "done")
        if self.mode == "story" and self._visits == 1:
            # Story quests cannot be repeated. Two free quests in a row mean that no story quest is on top.
            if self._repeat_run is not None and self._repeat_run == self.result.runs - 1:
                raise _Stop("no_story_quest")
            self._repeat_run = self.result.runs

    # -- story ---------------------------------------------------------------------------------
    def _on_story(self, frame: Frame) -> None:
        loc = self.ex.loc
        if not self.cfg.story.skip_cutscenes:
            self._advance_dialogue(frame)
            return
        self.ex.tap(loc.story_skip)
        self.ex.sleep(0.5)
        # In case the match was wrong: on the battle screen the next tap would land on a skill.
        if screen_name(self._look(), loc) in ("battle", "menu", "support"):
            return
        self.ex.tap(loc.story_skip_yes)
        self.ex.sleep(self.cfg.delays.navigation)

    def _advance_dialogue(self, frame: Frame) -> None:
        """Tap through the text. When it stops advancing an answer is probably needed, so try those places too."""
        loc, seen = self.ex.loc, frame.gray
        if self._previous is None or float(cv2.absdiff(seen, self._previous).mean()) > 0.5:
            self._visits, self._static = 1, 0  # long scenes are fine as long as they move
        else:
            self._static += 1
        if self._static > MAX_VISITS:
            raise ScreenLost("The dialogue does not advance")
        self._previous = seen
        self.ex.tap(loc.dialogue)
        if self._static >= 2:
            for p in loc.dialogue_choices:
                self.ex.tap(p)
