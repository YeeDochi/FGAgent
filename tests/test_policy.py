"""What may never be tapped, on the drawn screens of the other harness tests."""
import pytest
from test_harness import ENEMY, PARTY, FakeWorld, make_config, navigate

from harness.config import ConfigError, parse_config
from harness.geometry import Point
from harness.policy import NEVER, Forbidden, GuardedDevice, allowed_apples, check_spending
from harness.tools import FGOToolbox

OFF = {"bridge": {"enabled": False}}


class Counted(FakeWorld):
    """Counts taps and does nothing else with them."""

    def tap(self, x, y):
        self.taps += 1

    def swipe(self, *a):
        self.taps += 1


def guard(mode, bottom=False, clock=lambda: 0.0, **over):
    world = Counted(mode=mode)
    world.bottom = bottom
    device = GuardedDevice(world, make_config(**OFF, **over), clock)
    return world, lambda p: device.tap(*world.geo.to_screen(p)), device


# -- the config ---------------------------------------------------------------------------------
def test_the_policy_section_is_checked():
    def policy(**values):
        return parse_config({"party": PARTY, "waves": [[ENEMY]], "policy": values}).policy

    assert policy().spend == ["ap", "friend_points"] and policy(apples=["bronze"]).apples == ["bronze"]
    assert policy(keep_apples={"gold": 10}).keep_apples == {"gold": 10}
    for bad in ({"spend": "ap"}, {"spend": ["gold"]}, {"apples": ["none"]}, {"keep_apples": {"gold": -1}},
                {"keep_apples": ["gold"]}, {"stop_on": ["drops"]}, {"keep_apples": {"quartz": 1}}, {"sell": True}):
        with pytest.raises(ConfigError):
            policy(**bad)


@pytest.mark.parametrize("what", NEVER)
def test_no_setting_lifts_the_fixed_rules(what):
    with pytest.raises(ConfigError, match="policy.spend must be one of"):
        make_config(policy={"spend": ["ap", what]})
    with pytest.raises(ValueError, match="never"):
        check_spending(make_config().policy, what)


# -- the guard ----------------------------------------------------------------------------------
def test_a_lost_battle_can_only_be_left():
    world, tap, device = guard("withdraw")
    loc = world.loc
    button = loc.withdraw.center
    for p in (button._replace(x=button.x + 500), loc.stamina_ok, button._replace(y=button.y - 200), loc.back):
        with pytest.raises(Forbidden, match="never continued"):
            tap(p)
    assert world.taps == 0
    tap(loc.withdraw.center)
    assert world.taps == 1


def test_saint_quartz_is_out_of_reach_in_the_ap_list():
    world, tap, device = guard("stamina", farm={"refill_apple": "gold", "max_refills": 5})
    loc = world.loc
    with pytest.raises(Forbidden, match="Saint Quartz"):
        tap(loc.stamina.center)
    x, y = world.geo.to_screen(loc.stamina.center)
    with pytest.raises(Forbidden):
        device.swipe(x, y, x + 5, y, 50)  # a swipe this short is a tap
    device.swipe(x, y, x, y - 300, 300)
    tap(loc.apple("gold"))
    assert world.taps == 2


@pytest.mark.parametrize("bottom, kind", [(False, "gold"), (False, "silver"), (True, "cobalt"), (True, "bronze")])
def test_apples_need_the_limit_and_the_kind(bottom, kind):
    farm = {"refill_apple": kind, "max_refills": 1}

    def scrolled(**over):
        world, tap, device = guard("stamina", **over)
        tap(world.loc.stamina_scroll(bottom))
        world.bottom = bottom  # the Saint Quartz row by which the list was known is gone
        device.screenshot()
        return world, tap, device

    for over in ({}, {"farm": farm, "policy": {"apples": []}}):
        world, tap, _ = scrolled(**over)
        with pytest.raises(Forbidden, match="allows these apples: none"):
            tap(world.loc.apple(kind))
        assert world.taps == 1
    world, tap, device = scrolled(farm=farm, policy={"apples": [kind]})
    with pytest.raises(Forbidden):
        tap(world.loc.stamina_ok)  # for whatever somebody else has chosen
    tap(world.loc.apple(kind))
    world.mode = "apple_popup"
    device.screenshot()
    tap(world.loc.stamina_ok)
    assert world.taps == 3


def test_apples_that_are_to_be_kept_cannot_be_tapped():
    for left, keep, allowed in ((12, 11, True), (12, 12, False), (None, 1, False), (None, 0, True)):
        world, tap, _ = guard("stamina", farm={"refill_apple": "gold", "max_refills": 5}, policy={"keep_apples": {"gold": keep}})
        world.left = {} if left is None else {"gold": left}
        if allowed:
            tap(world.loc.apple("gold"))
        else:
            with pytest.raises(Forbidden, match=f"keeps {keep} gold"):
                tap(world.loc.apple("gold"))


def test_the_ap_list_is_over_once_it_is_closed():
    for leave in ("close", "back key", "another screen"):
        world, tap, device = guard("stamina")
        world.back = lambda: None
        with pytest.raises(Forbidden):
            tap(world.loc.middle)
        if leave == "close":
            tap(Point(world.loc.middle.x, 1240))
        elif leave == "back key":
            device.back()
        world.mode = "menu" if leave == "another screen" else "novel"
        device.screenshot()
        tap(world.loc.middle)


def test_other_screens_are_not_restricted():
    for mode in ("menu", "support", "party", "results", "drops", "repeat", "story", "battle", "cards"):
        world, tap, _ = guard(mode)
        for p in (world.loc.middle, world.loc.back, world.loc.start_quest, world.loc.stamina_ok):
            tap(p)
        assert world.taps == 4, mode


def test_an_old_screenshot_does_not_count():
    now = [0.0]
    world, tap, device = guard("menu", clock=lambda: now[0])
    device.screenshot()
    world.mode = "withdraw"
    tap(world.loc.back)  # the player could not have seen the change either
    now[0] = 2.0
    with pytest.raises(Forbidden):
        tap(world.loc.back)


# -- everything goes through it -----------------------------------------------------------------
def test_freeform_taps_of_an_agent_are_guarded():
    world = Counted(mode="withdraw")
    box = FGOToolbox(make_config(**OFF), world, dry_run=False)
    answer = box.tap(0.5, 0.2)
    assert not answer["ok"] and "never continued" in answer["error"] and world.taps == 0


def test_tools_that_spend_ask_the_policy():
    box = FGOToolbox(make_config(**OFF, policy={"spend": []}), Counted(mode="menu"), dry_run=False)
    for answer in (box.enhance_servant_embers(), box.roll_fp_summon(), box.run_farm(), box.advance_story()):
        assert "does not allow to spend" in answer["error"]
    dry = FGOToolbox(make_config(**OFF), dry_run=True).enhance_servant_embers()
    assert dry["ok"] and any("Would be refused" in w for w in dry["warnings"])


def test_a_tool_cannot_pick_an_apple_that_is_not_allowed():
    cfg = make_config(**OFF, farm={"max_refills": 3}, policy={"apples": ["bronze"]})
    assert allowed_apples(cfg.policy, cfg.farm) == ("bronze",)
    answer = FGOToolbox(cfg, Counted(mode="menu"), dry_run=False).run_farm(1, "gold")
    assert "does not allow to eat gold apples, only: bronze" in answer["error"]


# -- when to stop -------------------------------------------------------------------------------
class Rewards(FakeWorld):
    """Has the screens that only show up now and then."""
    EXTRA = {"bond10": ("bond10", "ce_reward"), "new_ce": ("ce_details", "ce_details"),
             "first_reward": ("questreward", "quest_reward")}
    NAV = FakeWorld.NAV + tuple(EXTRA)

    def screenshot(self):
        if self.mode not in self.EXTRA:
            return super().screenshot()
        img, (template, region) = self.bg.copy(), self.EXTRA[self.mode]
        self._center(img, template, getattr(self.loc, region))
        return self._to_device(img)

    def tap(self, x, y):
        if self.mode not in self.EXTRA:
            return super().tap(x, y)
        self.taps += 1
        self._next()


@pytest.mark.parametrize("what", Rewards.EXTRA)
def test_farming_stops_after_the_battle_that_brought_it(what):
    for stop_on, expected in (([what], (what, 1)), ([], ("done", 3)),
                              ([w for w in Rewards.EXTRA if w != what], ("done", 3))):
        world = Rewards(after=["results", what, "drops", "repeat"])
        result = navigate(world, farm={"runs": 3}, policy={"stop_on": stop_on}).run()
        assert (result.outcome, result.runs) == expected
        assert world.mode == "menu"  # the reward was taken, and the quest was not repeated
