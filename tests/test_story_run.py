"""The story after a lost battle: withdraw, raise or farm what Trismegistus says, and try again."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from harness import navigator, story_run as sr
from harness.executor import Executor, ScreenLost
from harness.growth import SUMMONS, GrowthStep
from harness.policy import Forbidden, GuardedDevice, withdraw_button
from harness.quest_row import NextQuest
from harness.screens import NotInList
from harness.story_battles import load_battles
from harness.vision import Frame
from test_harness import Clock, FakeWorld, make_config
from test_policy import Counted

KEY = "1000008/1"
BATTLE = next(b for b in load_battles() if b.key == KEY)
LIMITED = next(b for b in load_battles() if b.limited)


class LostWorld(FakeWorld):
    """`lost`: how many battles are lost before one is won. The dialogs of a withdrawal come up as in the game."""

    NAV = (*FakeWorld.NAV, "withdraw_popup", "withdrawn", "terminal", "enhance")

    def __init__(self, lost=1, sticks=0, **kw):
        super().__init__((1920, 1080), kw.pop("mode", "menu"), after=["drops"], ap=kw.pop("ap", 9), **kw)
        self.lost, self.sticks, self.closed = lost, sticks, 0

    def _start_battle(self):
        super()._start_battle()
        self.lose = self.lost > 0
        self.lost -= 1

    def screenshot(self):
        if self.mode not in ("withdraw_popup", "withdrawn", "terminal", "enhance"):
            return super().screenshot()
        img = self.bg.copy()
        if self.mode == "withdraw_popup":  # the defeat screen is still visible behind it
            self._center(img, "withdraw", self.loc.withdraw)
            img = (img * 0.4).astype(np.uint8)
        return self._to_device(img)

    def tap(self, x, y):
        if self.mode == "withdraw" and self._hit(x, y, self.loc.withdraw.center):
            self.sticks -= 1
            self.mode = "withdraw" if self.sticks >= 0 else "withdraw_popup"
        elif self.mode == "withdraw_popup":
            assert self._hit(x, y, self.loc.withdraw_yes)
            self.log.append("withdrew")
            self.mode = "withdrawn"
        elif self.mode == "withdrawn":
            assert self._hit(x, y, self.loc.withdraw_close)
            self.mode = "menu"
        else:
            super().tap(x, y)


def step(action="FIGHT", servant=None, win=0.4, **more):
    farm = {"FARM_EMBER": "embers", "FARM_QP": "qp", "FARM_MAT": "training"}.get(action)
    calls = (("open_daily_quest", {"kind": farm, "level": more.pop("at", 40), "or_easier": True}),) if farm else ()
    spends = ("ap",) if servant is None else ("materials", "qp") if more.get("skill") or more.get("ascend") else ("embers", "qp")
    return GrowthStep(**{"action": action, "action_id": 0, "servant": servant, "level": servant and 20, "ascend": False, "win": win,
                         "strength": 0.4, "gain": 0.2 if servant else 0.0, "calls": calls, "helps": True,
                         "spends": spends, "classes": (), **more})


class Game:
    """The story with everything outside of it replaced by notes in `log`."""

    def __init__(self, monkeypatch, tmp_path, steps=(), world=None, battles=(BATTLE,), daily=None, grows=True, **over):
        self.world, self.asked, self.steps = world or LostWorld(), [], list(steps)
        self.log, self.levels, self.grows, self.daily = self.world.log, {"mash": 20}, grows, daily or {}
        self.roster = tmp_path / "roster.json"
        self.write()
        over = {"policy": {"spend": ["ap", "embers", "qp", "materials"]}, "bridge": {"enabled": False}, **over}
        cfg, clock = make_config(**over), Clock()
        monkeypatch.setattr(navigator, "way_back", lambda frame: navigator.CLOSE_LIST)
        monkeypatch.setattr(navigator, "read_quest", lambda frame, at: NextQuest(BATTLE.name, tuple(battles), 1) if battles else None)
        monkeypatch.setattr(navigator.story_party, "plan", lambda *a, **kw: (_ for _ in ()).throw(ValueError("no plan here")))
        monkeypatch.setattr(sr, "next_step", self.next_step)
        monkeypatch.setattr(sr, "find", lambda image, name: self.world.mode == "terminal")
        monkeypatch.setattr(sr, "way_back", lambda frame: self.back())
        monkeypatch.setattr(sr, "ScreenWalk", lambda device, sleep: SimpleNamespace(open=self.open_screen))
        monkeypatch.setattr(sr, "DailyWalk", lambda device, sleep: SimpleNamespace(open=self.open_daily))
        monkeypatch.setattr(sr, "enhance_servant_auto_embers", self.enhance)
        monkeypatch.setattr(sr, "scan_into_roster", self.scan)
        monkeypatch.setattr(sr, "raise_skill", lambda path, device, *what, sleep: self.pay("skill", *what))
        monkeypatch.setattr(sr, "ascend", lambda path, device, *what, sleep: self.pay("ascend", *what))
        for name in ("open_fp_summon", "roll_fp_summon", "leave_summon"):
            monkeypatch.setattr(sr, name, lambda device, loc, sleep, name=name, **more: self.log.append((name, *more.values()) if more else name))
        monkeypatch.setattr(sr, "fp_tens", lambda device, loc, sleep: self.points // 2000)
        monkeypatch.setattr(sr, "quartz", lambda device, loc, sleep: self.quartz)
        monkeypatch.setattr(sr, "read_pickups", lambda device, loc, sleep: [(316, 335), (), (415,)])
        monkeypatch.setattr(sr, "rate_pickups", lambda roster, battle, pickups: {p: self.rated[p] for p in pickups if p in self.rated})
        monkeypatch.setattr(sr, "roll_quartz_summon", self.eleven)
        self.points, self.quartz, self.rated = 0, 0, {(316, 335): 0.02, (415,): 0.05}
        self.run_of = sr.StoryRun(cfg, Executor(GuardedDevice(self.world, cfg, clock), cfg, clock.sleep, clock), roster=self.roster)

    def eleven(self, device, loc, pickup, sleep):
        self.log.append(("quartz", pickup))
        self.quartz -= 30
        return self.quartz

    def write(self):
        self.roster.write_text(json.dumps({"servants": [{"name": n, "level": level, "_cards": []} for n, level in self.levels.items()]}),
                               encoding="utf-8")

    def next_step(self, roster, key, losses, materials):
        if not materials and self.steps and self.steps[0].helps and {"materials"} & {*self.steps[0].spends, *sr.FARMS_FOR.get(self.steps[0].action, ())}:
            return replace(self.steps[0], helps=False, spends=("embers", "qp"))  # and this one waits to be asked for
        self.asked.append((key, losses))
        return self.steps.pop(0) if self.steps else step()

    def back(self):
        self.world.mode = "terminal"  # the button is tapped there
        self.log.append("back")

    def open_screen(self, name, *who):
        self.log.append((name, *who))
        self.world.mode = "menu" if name == "terminal" else "enhance"

    def open_daily(self, *where):
        self.log.append(where)
        if where[0] not in self.daily.get("open", ("embers", "qp", "training")):
            raise ValueError("There is no such daily quest today")
        self.world.mode, self.world.lost = "support", self.daily.get("lost", 0)
        self.daily["lost"] = self.daily.get("lost", 0) - 1
        return SimpleNamespace(level=where[2])

    def enhance(self, device, loc, sleep):
        self.log.append("enhance")
        self.levels["mash"] += 15 if self.grows else 0

    def pay(self, *what):
        self.log.append(what)
        return self.grows

    def scan(self, path, device, parts, sleep):
        self.log.append(("read", *parts))
        self.write()
        return iter(())

    def run(self):
        self.result = self.run_of.run()
        return self.result.outcome


def happened(game):
    return [e for e in game.log if e not in ("skip", "scroll", "close") and not (isinstance(e, str) and e.startswith("all:"))]


def test_a_lost_battle_is_tried_again(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, world=LostWorld(lost=2, ap=3))
    assert game.run() == "out_of_ap" and happened(game) == ["battle", "withdrew"] * 2 + ["battle"]
    assert game.asked == [(KEY, 1), (KEY, 2)] and (game.result.defeats, game.result.runs) == (2, 1)


def test_the_next_try_knows_what_was_lost(monkeypatch, tmp_path):
    seen, navigator_of = [], sr.Navigator
    monkeypatch.setattr(sr, "Navigator", lambda *a: seen.append(navigator_of(*a)) or seen[-1])
    game = Game(monkeypatch, tmp_path, world=LostWorld(ap=2))
    lost = []
    monkeypatch.setattr(navigator_of, "run", lambda nav, run=navigator_of.run: lost.append(set(nav.lost)) or run(nav))
    assert game.run() == "out_of_ap" and lost == [set(), {KEY}]


def test_somebody_is_raised_first(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("LEVEL_UP", "mash"), step(), step()], LostWorld(lost=2, ap=3))
    assert game.run() == "out_of_ap"
    assert happened(game) == ["battle", "withdrew", "back", ("servant_level", "mash", 20), "enhance", ("read", "changes", "resources"),
                              ("terminal",), "battle", "withdrew", "battle"]
    assert game.asked == [(KEY, 1), (KEY, 0), (KEY, 1)]  # the losses count again from there
    assert game.result.raised == ["mash"] and game.levels == {"mash": 35}


def test_it_goes_on_if_the_roster_file_was_out_of_date(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("LEVEL_UP", "mash"), step("LEVEL_UP", "mash"), step()], LostWorld(ap=2))

    def open_screen(name, *who, really=game.open_screen):
        really(name, *who)
        if name == "servant_level" and "enhance" not in game.log and game.levels["mash"] == 20:
            game.levels["mash"] = 24  # raised by hand since the last scan
            raise NotInList("Servant No.1 with level 20 is not in the list.")

    game.open_screen = open_screen
    assert game.run() == "out_of_ap"
    assert game.log.count("enhance") == 1 and game.levels == {"mash": 39}
    assert game.result.raised == ["mash"]
    assert game.asked == [(KEY, 1), (KEY, 1), (KEY, 0)]  # nobody was raised the first time


def test_it_farms_what_is_missing(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("FARM_EMBER"), step("LEVEL_UP", "mash"), step()], LostWorld(ap=2))
    assert game.run() == "out_of_ap"
    assert happened(game) == ["battle", "withdrew", "back", ("embers", None, 40, True), "battle", ("read", "embers"),
                              ("servant_level", "mash", 20), "enhance", ("read", "changes", "resources"), ("terminal",), "battle"]
    assert (game.result.farmed, game.result.runs) == (1, 1)  # runs are those of the story


def test_an_easier_daily_quest_after_a_lost_one(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("FARM_QP")] * 3 + [step()], LostWorld(ap=2), daily={"lost": 2})
    assert game.run() == "out_of_ap"
    assert [e for e in game.log if e[0] == "qp"] == [("qp", None, n, True) for n in (40, 25, 10)]
    assert game.log.count("withdrew") == 3 and game.result.farmed == 1


def test_the_easiest_daily_quest_was_lost(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("FARM_QP", at=5)] * 3, daily={"lost": 9})
    assert game.run() == "too_hard" and len([e for e in game.log if e[0] == "qp"]) == 1


def test_no_daily_quest(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("FARM_MAT", classes=("saber", "rider"))], daily={"open": ()})
    assert game.run() == "no_daily_quest"
    assert [e[1] for e in game.log if e[0] == "training"] == ["saber", "rider"]


@pytest.mark.parametrize("asked", [step("LEVEL_UP", "mash"), step("FARM_EMBER"), step("FARM_QP")])
def test_nothing_is_taken_that_is_not_allowed(monkeypatch, tmp_path, asked, caplog):
    game = Game(monkeypatch, tmp_path, [asked], policy={"spend": ["ap"]})
    assert game.run() == "not_allowed" and happened(game) == ["battle"] and game.world.mode == "withdraw"
    assert "embers, qp" in caplog.text
    # A battle that is usually won is tried again anyway
    again = Game(monkeypatch, tmp_path, [replace(asked, win=0.7)], LostWorld(ap=2), policy={"spend": ["ap"]})
    assert again.run() == "out_of_ap" and happened(again) == ["battle", "withdrew", "battle"]


@pytest.mark.parametrize("useless", [step("LEVEL_UP", "mash", helps=False), step("SKILL_UP", "mash", skill=1, helps=False), step("FARM_EMBER", helps=False)])
def test_what_does_not_help_is_not_done(monkeypatch, tmp_path, useless):
    for spend in (["ap", "embers", "qp", "materials"], ["ap", "materials"]):  # to allow more would not help either
        game = Game(monkeypatch, tmp_path, [useless], policy={"spend": spend})
        assert game.run() == "too_hard" and happened(game) == ["battle"] and game.world.mode == "withdraw"
    again = Game(monkeypatch, tmp_path, [replace(useless, win=0.5)], LostWorld(ap=2))
    assert again.run() == "out_of_ap" and happened(again) == ["battle", "withdrew", "battle"]


def test_a_raise_that_did_nothing(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("LEVEL_UP", "mash")] * 5, grows=False)
    assert game.run() == "raise_failed" and game.log.count("enhance") == 2 and not game.result.raised
    assert ("read", "embers") in game.log  # to count the embers before trying it again


def test_a_raise_that_did_nothing_for_want_of_embers(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("LEVEL_UP", "mash"), step("FARM_EMBER"), step("LEVEL_UP", "mash"), step()], LostWorld(ap=2), grows=False)
    farm = game.open_daily
    monkeypatch.setattr(sr, "DailyWalk", lambda device, sleep: SimpleNamespace(open=lambda *a: setattr(game, "grows", True) or farm(*a)))
    assert game.run() == "out_of_ap" and game.result.raised == ["mash"]


def test_it_does_not_go_on_forever(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("LEVEL_UP", "mash")] * 50)
    assert game.run() == "too_hard" and game.log.count("enhance") == sr.MAX_STEPS
    game = Game(monkeypatch, tmp_path, world=LostWorld(lost=9), story={"max_defeats": 3})
    assert game.run() == "defeated" and game.log.count("battle") == 4 and game.world.mode == "withdraw"


@pytest.mark.parametrize("why", ["off", "own party", "unknown battle", "limited", "no account", "server"])
def test_the_defeat_is_left_to_the_player(monkeypatch, tmp_path, why, caplog):
    over = {"off": {"story": {"max_defeats": 0}}, "own party": {"story": {"auto_party": False}},
            "unknown battle": {"battles": ()}, "limited": {"battles": (LIMITED,)}}.get(why, {})
    game = Game(monkeypatch, tmp_path, **over)
    if why == "no account":
        game.roster.unlink()
    if why == "server":
        game.run_of.cfg = replace(game.run_of.cfg, server="Jp")
        monkeypatch.setattr(sr.Navigator, "run", lambda nav: setattr(nav, "fought", BATTLE) or SimpleNamespace(outcome="defeated"))
        game.world.mode = "withdraw"
    with caplog.at_level("INFO", "harness"):
        assert game.run() == "defeated"
    assert game.world.mode == "withdraw" and "withdrew" not in game.log and not game.asked
    assert "left to you" in caplog.text and game.result.defeats == 1


def test_another_model_can_choose(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, [step("LEVEL_UP", "mash")], LostWorld(ap=2))
    game.run_of.choose = lambda told, summons: step()
    assert game.run() == "out_of_ap" and "enhance" not in game.log


SUMMONED = ["open_fp_summon", ("roll_fp_summon", 5), "leave_summon", ("read", "changes", "embers")]
USELESS = step("LEVEL_UP", "mash", helps=False)


def test_it_summons_if_nothing_else_helps(monkeypatch, tmp_path):
    allowed = {"spend": ["ap", "friend_points", "embers", "qp", "materials"]}
    game = Game(monkeypatch, tmp_path, [USELESS, step("LEVEL_UP", "mash"), step()], LostWorld(ap=2), policy=allowed)
    game.points = 44_210
    assert game.run() == "out_of_ap" and game.result.raised == ["mash"]
    assert happened(game)[:7] == ["battle", "withdrew", "back", *SUMMONED]
    # Not forever
    game = Game(monkeypatch, tmp_path, [USELESS] * 9, policy=allowed)
    game.points = 10 ** 6
    assert game.run() == "too_hard" and game.log.count(("roll_fp_summon", 5)) == sr.MAX_SUMMONS
    # As long as there are points
    game = Game(monkeypatch, tmp_path, [USELESS] * 9, policy=allowed)
    game.points = 4_100
    assert game.run() == "too_hard" and game.result.summons == 2 and game.log.count(("roll_fp_summon", 2)) == 1
    game = Game(monkeypatch, tmp_path, [USELESS] * 9, policy=allowed)
    assert game.run() == "too_hard" and not game.result.summons and not any(e[0] == "roll_fp_summon" for e in game.log)


@pytest.mark.parametrize("asked,done", [(step("SKILL_UP", "mash", skill=2), ("skill", "mash", 20, 2)),
                                        (step("LEVEL_UP", "mash", ascend=True), ("ascend", "mash", 20))])
def test_materials_are_used(monkeypatch, tmp_path, asked, done):
    game = Game(monkeypatch, tmp_path, [asked, step()], LostWorld(ap=2))
    assert game.run() == "out_of_ap" and game.result.raised == ["mash"]
    assert happened(game) == ["battle", "withdrew", "back", done, ("terminal",), "battle"] and game.asked == [(KEY, 1), (KEY, 0)]
    # The roster file may be out of date, but not twice
    game = Game(monkeypatch, tmp_path, [asked] * 5, grows=False)
    assert game.run() == "raise_failed" and [e for e in game.log if e in (done, ("read", "resources"), ("read", "changes"))] == [
        done, ("read", "resources"), ("read", "changes"), done]


@pytest.mark.parametrize("asked", [step("SKILL_UP", "mash", skill=2), step("LEVEL_UP", "mash", ascend=True), step("FARM_MAT", classes=("saber",))])
def test_materials_are_only_used_if_allowed(monkeypatch, tmp_path, asked, caplog):
    game = Game(monkeypatch, tmp_path, [asked], policy={"spend": ["ap", "embers", "qp"]})
    assert game.run() == "not_allowed" and happened(game) == ["battle"] and "allow: materials" in caplog.text


def test_a_summon_can_be_chosen(monkeypatch, tmp_path):
    offered = []

    def choose(told, summons):
        offered.append([s.action for s in summons])
        return summons[0] if len(offered) == 1 else told

    game = Game(monkeypatch, tmp_path, [step("LEVEL_UP", "mash"), step()], LostWorld(ap=2), policy={"spend": ["ap", "friend_points", "materials"]})
    game.points = 44_210
    game.run_of.choose = choose
    assert game.run() == "out_of_ap" and offered == [["SUMMON_FP"]] * 2
    assert happened(game) == ["battle", "withdrew", "back", *SUMMONED, ("terminal",), "battle"]
    assert game.asked == [(KEY, 1), (KEY, 0)] and game.result.summons == 5
    # It is not among the offers if it is not allowed, and is not done either
    game = Game(monkeypatch, tmp_path, policy={"spend": ["ap"]})
    game.run_of.choose = lambda told, summons: SUMMONS[0] if not summons else None
    with pytest.raises(ValueError, match="friend_points"):
        game.run()


def test_quartz_only_if_it_is_switched_on(monkeypatch, tmp_path, caplog):
    on = {"spend": ["ap", "embers", "qp", "saint_quartz_summons"]}
    caplog.set_level("INFO", "harness")
    game = Game(monkeypatch, tmp_path, [USELESS] * 9)
    game.quartz = 300
    assert game.run() == "too_hard" and "open_fp_summon" not in game.log and game.quartz == 300
    # Where it helps most, and the account is read afterwards
    game = Game(monkeypatch, tmp_path, [USELESS, step()], LostWorld(ap=2), policy=on)
    game.quartz = 45
    assert game.run() == "out_of_ap" and game.result.quartz_summons == 1 and not game.result.summons
    assert happened(game)[3:7] == ["open_fp_summon", ("quartz", (415,)), "leave_summon", ("read", "changes", "embers")]
    # As long as there is enough, and up to three times for a battle
    for quartz, times in ((45, 1), (29, 0), (None, 0), (75, 2), (900, sr.MAX_SUMMONS)):
        game = Game(monkeypatch, tmp_path, [USELESS] * 9, policy=on)
        game.quartz = quartz
        assert game.run() == "too_hard" and game.result.quartz_summons == times == sum(e[0] == "quartz" for e in game.log)
    # Nobody who is picked up would help
    game = Game(monkeypatch, tmp_path, [USELESS] * 9, policy=on)
    game.quartz, game.rated = 900, {}
    assert game.run() == "too_hard" and game.quartz == 900 and game.log.count("open_fp_summon") == 1
    assert "nobody who is picked up would help" in caplog.text
    # Friend Points come first
    game = Game(monkeypatch, tmp_path, [USELESS] * 9, policy={"spend": [*on["spend"], "friend_points"]})
    game.points, game.quartz = 4_000, 900
    assert game.run() == "too_hard" and (game.result.summons, game.result.quartz_summons) == (2, 2)


# -- the way out -----------------------------------------------------------------------------------
def test_the_button_is_tapped_again_if_the_dialog_does_not_open(monkeypatch, tmp_path):
    game = Game(monkeypatch, tmp_path, world=LostWorld(sticks=1, ap=2))
    assert game.run() == "out_of_ap" and game.log.count("withdrew") == 1
    game = Game(monkeypatch, tmp_path, world=LostWorld(sticks=9))
    with pytest.raises(ScreenLost, match="did not open"):
        game.run()
    assert "withdrew" not in game.log


def test_a_button_under_a_dialog_is_not_in_front():
    world = LostWorld(mode="withdraw")
    assert withdraw_button(Frame(world.screenshot(), "Kr"), world.loc) is not None
    world.mode = "withdraw_popup"
    frame = Frame(world.screenshot(), "Kr")
    assert frame.has("withdraw", world.loc.withdraw) and withdraw_button(frame, world.loc) is None


def test_only_the_way_out_is_open_after_withdrawing():
    class World(LostWorld, Counted):
        pass

    world = World(mode="withdraw")
    device, taps = GuardedDevice(world, make_config(), lambda: 0.0), []
    world.tap = lambda x, y: taps.append((x, y))
    loc = world.loc
    tap = lambda p: device.tap(*world.geo.to_screen(p))  # noqa: E731
    with pytest.raises(Forbidden):
        tap(loc.withdraw_yes)  # there may be another button at this place before the dialog has opened
    tap(loc.withdraw.center)
    device.screenshot()
    with pytest.raises(Forbidden):
        tap(loc.withdraw_yes)  # it has not opened
    tap(loc.withdraw.center)
    for world.mode in ("withdraw_popup", "withdrawn"):
        device.screenshot()
        for p in (loc.middle, loc.back, loc.stamina_ok):
            with pytest.raises(Forbidden, match="never continued"):
                tap(p)
        tap(loc.withdraw_yes)
        tap(loc.withdraw_close)
    world.mode = "menu"
    device.screenshot()
    tap(loc.middle)
    assert len(taps) == 7


def test_a_dialog_that_nobody_opened_here_stays_closed_off():
    """It could be the one that asks whether to continue for Saint Quartz."""
    world = LostWorld(mode="withdraw_popup")
    device = GuardedDevice(world, make_config(), lambda: 0.0)
    with pytest.raises(Forbidden, match="never continued"):
        device.tap(*world.geo.to_screen(world.loc.withdraw_yes))


# -- which battle it was ---------------------------------------------------------------------------
def test_which_battle_was_lost():
    battles = [b for b in load_battles() if b.key.startswith("1000008/")]
    others = [b for b in load_battles() if b.key.startswith("1000011/")]
    which = navigator.Navigator._which

    def loop(*found):
        return SimpleNamespace(state=SimpleNamespace(found=SimpleNamespace(battles=found) if found else None))

    quest = NextQuest("", tuple(battles), None)
    assert which(quest, loop(battles[0], *others)) == battles[0]  # the name and the enemies together
    assert which(quest, loop(others[0])) == others[0]  # the enemies are what was really there
    assert which(quest, loop()) == navigator.story_party.hardest(battles)
    assert which(None, loop(others[0])) == others[0] and which(None, loop()) is None
    assert which(NextQuest("", (), None), loop()) is None
