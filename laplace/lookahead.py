"""Policy-guided simulator lookahead: pick this turn's actions by playing candidate turns out in `BattleEngine`.

The bare policy is good at intuition but tends to fire everything it has on wave 1. The planner proposes whole-turn
plans (the greedy policy turn, frugal turns, policy samples), plays each one on a private copy of the battle, lets the
greedy policy continue for `horizon_turns - 1` more turns and keeps the plan with the best score.

A policy that spends everything at once cannot show what saving is good for, so there is also a small search for
"lines": one NP turn per remaining wave, charged and buffed with as few skills as possible. The first turn of a line
is a candidate like any other, but it is scored by the better of the policy rollout and the rest of its line.

Between plans that are equally good otherwise, the one whose wave falls to fewer cards wins: the cards left over are
never played, so [NP, card, card] is a much shorter animation than [card, card, NP].

The planner never sees hidden information: every copy gets its own dice, and the cards still in the deck are reshuffled.
All candidates of one scenario roll the same dice when their cards are played, so they are compared on equal terms.

Our own attacks always roll `damage_roll_floor` (0.90, the worst the game can do): a wave that only falls to an average
roll counts as still standing, so the planner spends the buff that makes sure of it. Crits, stars, effect chances and
the damage of enemies stay random.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from functools import lru_cache
from itertools import permutations
from types import FunctionType, SimpleNamespace
from typing import Any, NamedTuple

import numpy as np

from server.advisor import PolicyRunner
from env import fgo_sim_env
from env.fgo_sim_env import NUM_ACTIONS, FGOSimEnv
from simulator import BattleEngine, EffectType as E, Servant, Skill, TargetType as T
from simulator.engine import TurnResult
from simulator.formulas import (
    CARD_DAMAGE, CRIT_MULT, FULL_NP, MAX_CARD_STARS, RAND_MAX, RAND_MIN, class_advantage, crit_chance)
from simulator.models import CARD_BUFF, Buff, Combatant

# Discrete(56) layout, see env/fgo_sim_env.py
MASTER, ORDER, TARGET, CARD, NP = 27, 36, 45, 48, 53
NUM_CARDS = 3  # per turn
MAX_HORIZON = 3
MAX_NON_CARD_ACTIONS = 20  # per turn, after that only cards
SCENARIOS = 3  # different dice and deck orders; the finalists have to do well in all of them
FINALISTS = 3
LINE_BUDGET = 60  # turns the search for lines may try
DAMAGE_ROLL_FLOOR = RAND_MIN / 1000  # 0.90

_CARDS_ONLY = np.arange(NUM_ACTIONS) >= CARD
_NO_NP = _CARDS_ONLY & (np.arange(NUM_ACTIONS) < NP)
_NO_MASTER = (np.arange(NUM_ACTIONS) < MASTER) | (np.arange(NUM_ACTIONS) >= TARGET)

_DAMAGE_BUFFS = frozenset({E.ATK_UP, E.NP_DMG_UP, E.POWER_UP, E.DAMAGE_PLUS, E.OVERCHARGE_UP})
_DAMAGE_DEBUFFS = frozenset({E.DEF_DOWN, E.CARD_RES_DOWN})

# Score weights
WIN, WIN_PER_TURN, WIN_PERFECT = 500.0, 1500.0, 1000.0  # won, x 1 / turns, one turn per wave
LOSE, OUT_OF_TURNS = -1000.0, -300.0
WAVE_NOW, WAVE_LATER = 60.0, 40.0  # wave cleared by the plan itself / during the rollout
ENEMY_HP, BREAK_BAR = 30.0, 4.0
ALLY, ALLY_HP = 4.0, 2.0
GAUGE, SUPPORT_GAUGE, LASTING_BUFF = 3.0, 1.0, 0.4
SAVED, LAST_WAVE_SAVED = 2.0, 0.25  # x _resources() after the plan; less when no other wave follows
WASTE, PER_ACTION = 2.0, 0.05
# Lost when a turn that needs face cards has no critical stars, see _Planner._star_shortage. Stars for the next turn are a
# by-product of the cards and partly luck, so they must stay cheaper than a saved skill (SAVED). Of the 20 stars of a skill
# about 11 end up on the cards that are played, and those have to be worth a little more than one.
CRITS_NOW, CRITS_NEXT, USEFUL_STARS = 10.0, 1.5, 50
PER_CARD = 0.2  # per card played until the wave fell, 3 if it did not; a tie-breaker, see also _Planner._speed_up


# ---------- private copies of the battle ----------


def _is_damage_roll(low: Any, high: Any) -> bool:
    """formulas.damage_roll draws integers(RAND_MIN, RAND_MAX), in permille; nothing else asks for that range."""
    return (low, high) == (RAND_MIN, RAND_MAX)


class _LowRollRNG(np.random.Generator):
    """The dice of `rng`, except that every damage roll is `floor`.

    Both share one bit generator, and the roll is still drawn before it is replaced. So everything else (crits, stars,
    shuffles, effect chances) comes out exactly as it would from `rng` itself.
    """

    def __init__(self, rng: np.random.Generator, floor: float = DAMAGE_ROLL_FLOOR) -> None:
        super().__init__(rng.bit_generator)
        self.full = rng
        self.roll = round(floor * 1000)

    def integers(self, low, high=None, *args, **kwargs):
        value = super().integers(low, high, *args, **kwargs)
        return self.roll if _is_damage_roll(low, high) else value


class _WorstDice(np.random.Generator):
    """Lowest damage rolls, no crits, and nothing that depends on luck works: what clears a wave now always does."""

    def __init__(self, scenario: tuple[int, ...], floor: float = DAMAGE_ROLL_FLOOR) -> None:
        super().__init__(np.random.PCG64(scenario))
        self.roll = round(floor * 1000)

    def random(self, size=None, *args, **kwargs):
        return 1 - 1e-9 if size is None else super().random(size, *args, **kwargs)

    def integers(self, low, high=None, *args, **kwargs):
        return self.roll if _is_damage_roll(low, high) else super().integers(low, high, *args, **kwargs)


class _PlanEngine(BattleEngine):
    """Enemies draw from the same damage roll, but a low one would be good luck there: they keep the full range."""

    def _enemy_turn(self, result: TurnResult) -> None:
        dice = self.rng
        self.rng = dice.full if isinstance(dice, _LowRollRNG) else dice
        try:
            super()._enemy_turn(result)
        finally:
            self.rng = dice


_ATOMS = frozenset({int, float, str, bool, tuple, frozenset, type(None)})


def _copy_state(value: Any, memo: dict[int, Any]) -> Any:
    """Deep copy of the parts the engine mutates. Skills, NPs, effects and cards are frozen and stay shared."""
    if type(value) in _ATOMS:
        return value
    if isinstance(value, list):
        return [_copy_state(v, memo) for v in value]
    if isinstance(value, dict):
        return {k: _copy_state(v, memo) for k, v in value.items()}
    if isinstance(value, set):
        return set(value)
    if isinstance(value, (Combatant, Buff)):
        if id(value) not in memo:
            memo[id(value)] = new = object.__new__(type(value))
            new.__dict__.update((k, _copy_state(v, memo)) for k, v in vars(value).items())
        return memo[id(value)]
    return value


def _fast_observation() -> Callable[[FGOSimEnv], np.ndarray]:
    """`FGOSimEnv._get_obs` at half the price; building observations is most of what the planner does.

    It runs the env's own code, so the two cannot drift apart. Only its two slow helpers are swapped: np.clip, which
    is meant for arrays but gets scalars, and the encoding of effects, which never change during a battle.
    """
    encoded: dict[int, tuple[Any, np.ndarray]] = {}  # keeps the effects as well, so that no id is ever reused

    def encode(effects):
        if id(effects) not in encoded:
            encoded[id(effects)] = effects, fgo_sim_env._encode_effects(effects)
        return encoded[id(effects)][1]

    def clip(value, low, high):
        return low if value < low else high if value > high else value

    build = FGOSimEnv._get_obs
    fast_np = SimpleNamespace(**{**vars(np), "clip": clip})
    return FunctionType(build.__code__, {**build.__globals__, "np": fast_np, "_encode_effects": encode},
                        build.__name__, build.__defaults__, build.__closure__)


class _PlanEnv(FGOSimEnv):
    """Scratch env: observations are only built when the policy asks for one, and nothing is logged."""

    scenario: tuple[int, ...]
    worst: bool
    damage_roll_floor: float | None = DAMAGE_ROLL_FLOOR  # of our attacks, None = random rolls; copies inherit it
    waste: int  # skill effects that did nothing so far
    cards_played: int  # in the last turn, up to the one that cleared the wave; 3 if the wave still stands
    crit_stars: int  # on the face cards of the last turn
    build_obs: Callable[[FGOSimEnv], np.ndarray]  # shared by all copies made for one decision

    @classmethod
    def fork(cls, env: FGOSimEnv, scenario: tuple[int, ...], worst: bool = False) -> _PlanEnv:
        new = cls.__new__(cls)
        new.__dict__.update(vars(env))
        new.scenario, new.worst, new.waste, new.cards_played = scenario, worst, 0, NUM_CARDS
        new.crit_stars = 0
        if not isinstance(env, _PlanEnv):
            new.build_obs = _fast_observation()
        new.selected_cards = list(env.selected_cards)
        new.battle_log = []
        new.enable_logging = new.record_replay = False
        # A plain engine, even for a RecordingEngine: its frames are neither needed nor cheap
        new.eng = _PlanEngine(enable_logging=False)
        memo: dict[int, Any] = {}
        new.eng.__dict__.update((k, _copy_state(v, memo)) for k, v in vars(env.eng).items()
                                if k not in ("rng", "frames", "enable_logging"))
        new.eng.rng = new._dice(*scenario)
        return new

    def _dice(self, *key: int) -> np.random.Generator:
        floor = self.damage_roll_floor
        if self.worst:
            return _WorstDice(key, DAMAGE_ROLL_FLOOR if floor is None else floor)
        rng = np.random.default_rng(key)
        return rng if floor is None else _LowRollRNG(rng, floor)

    def step(self, action: int):
        self.waste += _waste(self, action)
        if action >= CARD and len(self.selected_cards) == 2:
            # Same dice for the cards however many random numbers the skills before them used
            self.eng.rng = self._dice(*self.scenario, self.eng.turn)
        return super().step(action)

    def _execute_cards(self) -> tuple[TurnResult, int]:
        self.crit_stars = sum(self.eng.hand[c.index].stars for c in self.selected_cards if c.kind == "card")
        result, sacrifices = super()._execute_cards()
        self.cards_played = result.cards_executed if result.wave_cleared else NUM_CARDS
        return result, sacrifices

    def observe(self) -> np.ndarray:
        return self.build_obs(self)

    def _get_obs(self) -> None:
        return None

    def _get_info(self) -> dict[str, Any]:
        return {}

    @property
    def over(self) -> bool:
        return self.eng.state != "ongoing" or self.truncated


# ---------- skills ----------


class _Use(NamedTuple):
    """A skill action with everyone involved."""
    action: int
    skill: Skill
    user: Servant | None  # None = the Master
    target: Servant


def _describe(env: FGOSimEnv, action: int) -> _Use | None:
    eng = env.eng
    if action < MASTER:
        user = eng.party[action // 9]
        return _Use(action, user.skills[action % 9 // 3], user, eng.party[action % 3])
    if action < ORDER:
        return _Use(action, eng.mystic_code.skills[(action - MASTER) // 3], None, eng.party[action % 3])
    return None


def _receivers(target: T, use: _Use, party: Sequence[Servant]) -> list[Servant]:
    if target is T.SELF:
        return [use.user] if use.user else []
    if target is T.ONE_ALLY:
        return [use.target]
    if target is T.ALL_ALLIES:
        return [s for s in party if s.alive]
    if target is T.OTHER_ALLIES:
        return [s for s in party if s.alive and s is not use.user]
    if target is T.NOT_ONE_ALLY:
        return [s for s in party if s.alive and s is not use.target]
    return []


def _waste(env: FGOSimEnv, action: int) -> int:
    """Effects of the skill that do nothing: NP charge on full gauges, cooldown cuts with nothing on cooldown."""
    use = _describe(env, action)
    if use is None:
        return 0
    wasted = 0
    for e in use.skill.effects:
        if e.effect_type in (E.NP_CHARGE, E.COOLDOWN_DOWN) and e.value > 0:
            units = _receivers(e.target, use, env.eng.party)
            if e.effect_type is E.NP_CHARGE:
                wasted += bool(units) and all(s.np >= s.max_np for s in units)
            else:
                wasted += not any(cd > 0 for s in units for cd in s.cooldowns)
    return wasted


@lru_cache(maxsize=4096)
def _skill_value(skill: Skill) -> float:
    """What it is worth to still have the skill for a later wave."""
    value = 1.0
    for e in skill.effects:
        if e.effect_type is E.ORDER_CHANGE:
            value += 3.0
        elif e.effect_type is E.NP_CHARGE:
            value += 1.5 * min(max(e.value, 0), 100) / 100
        elif e.effect_type is E.COOLDOWN_DOWN and e.value > 0:
            value += 0.75
    return value


def _card_strength(eng: BattleEngine, i: int) -> float:
    """Rough damage of a hand card against the current target, without crits."""
    card = eng.hand[i]
    s = eng.party[card.servant_idx]
    if s.stunned or not s.alive:
        return 0.0
    return s.atk * class_advantage(s.class_name, eng.enemies[eng.target_idx].class_name) * CARD_DAMAGE[card.card_type][0]


def _readiness(skills: Sequence[Skill], cooldowns: Sequence[int]) -> float:
    return sum(_skill_value(sk) * (1.0 if cd <= 0 else 0.5 * max(1 - cd / max(sk.cooldown, 1), 0))
               for sk, cd in zip(skills, cooldowns))


def _resources(eng: BattleEngine) -> float:
    """Skills, NP gauge and lasting buffs that are left for the turns to come."""
    value = _readiness(eng.mystic_code.skills, eng.master_cooldowns) if eng.mystic_code else 0.0
    value += sum(_readiness(s.skills, s.cooldowns) for s in (*eng.party, *eng.reserve) if s.alive)
    for s in eng.party:
        if s.alive:
            attacker = s.noble_phantasm.damage_mult > 0
            value += (GAUGE if attacker else SUPPORT_GAUGE) * min(s.np / FULL_NP, 1.0)
            if attacker:
                kinds = _DAMAGE_BUFFS | {CARD_BUFF[s.noble_phantasm.card_type]}
                value += LASTING_BUFF * sum(min(b.value, 1.0) * min(b.turns, 3) for b in s.buffs
                                            if b.effect_type in kinds and b.turns > 0 and not b.passive)
    return value


# ---------- planner ----------


Plan = tuple[int, ...]


class _Result(NamedTuple):
    """How a plan did in one scenario."""
    score: float
    progress: float  # waves cleared after the rollout, and how soon the battle was won
    cards: int  # played in the turn itself


class _Planner:
    def __init__(self, env: FGOSimEnv, runner: PolicyRunner, num_candidates: int, horizon_turns: int, seed: int,
                 cards_only: bool, damage_roll_floor: float | None = DAMAGE_ROLL_FLOOR) -> None:
        self.runner = runner
        self.num_candidates = num_candidates
        self.horizon = horizon_turns
        self.allowed = _CARDS_ONLY if cards_only or env.selected_cards else None  # None = everything
        self.rng = np.random.default_rng(seed)
        self.roots = []
        for k in range(SCENARIOS):
            root = _PlanEnv.fork(self.roots[0] if k else env, (seed, k))
            root.damage_roll_floor = damage_roll_floor  # nothing is played on a root, only on its copies
            deck = root.eng._deck
            root.eng._deck = [deck[i] for i in root.eng.rng.permutation(len(deck))]
            self.roots.append(root)
        eng = env.eng
        self.wave, self.waves = eng.wave_idx, len(eng.waves)
        self.last_wave = self.wave + 1 == self.waves

        self.found: dict[Plan, _PlanEnv | None] = {}  # candidates -> scenario 0 after the plan, if already played
        self.lines: dict[Plan, list[Plan]] = {}  # first turn of a line -> the turns after it
        self.line_budget = LINE_BUDGET
        self.star_skills: Plan = ()  # worth a try in this turn
        self.results: dict[tuple[Plan, int], _Result] = {}  # (plan, scenario), filled by _result()

    def _fork(self, k: int = 0, worst: bool = False) -> _PlanEnv:
        return _PlanEnv.fork(self.roots[k], self.roots[k].scenario, worst)

    # ----- playing turns -----

    def _policy_turn(self, env: _PlanEnv, allowed: np.ndarray | None = None, temperature: float = 0.0,
                     first_rank: int = 0) -> Plan:
        """Let the policy finish the turn on `env`: greedy, or sampled when there is a temperature.

        `first_rank` starts with the policy's (n+1)-th choice instead of its favourite.
        """
        plan: list[int] = []
        turn = env.eng.turn
        while not env.over and env.eng.turn == turn:
            mask = env.action_masks()
            for limit in (allowed, _CARDS_ONLY if len(plan) >= MAX_NON_CARD_ACTIONS else None):
                if limit is not None and (mask & limit).any():
                    mask = mask & limit
            probs = self.runner.action_probs(env.observe(), mask)
            if first_rank and not plan:
                action = int(np.argsort(-probs)[min(first_rank, int(mask.sum()) - 1)])
            elif temperature:
                p = np.where(mask, np.maximum(probs, 1e-12), 0.0) ** (1.0 / temperature)
                action = int(self.rng.choice(NUM_ACTIONS, p=p / p.sum()))
            else:
                action = int(np.argmax(probs))
            env.step(action)
            plan.append(action)
        return tuple(plan)

    def _play(self, env: _PlanEnv, plan: Plan) -> bool:
        """Play the plan on `env`; False if it stops being legal on the way."""
        for action in plan:
            if env.over or not env.action_masks()[action]:
                return False
            env.step(action)
        return True

    def _clears(self, plan: Plan) -> int:
        """How many cards the plan needs to end the wave even with the worst dice, 0 if it can fail to."""
        env = self._fork(worst=True)
        cleared = self._play(env, plan) and (env.eng.state == "win" or env.eng.wave_idx > self.wave)
        return env.cards_played if cleared else 0

    def _fastest(self, plan: Plan) -> Plan:
        """The plan with its cards in the order that surely ends the wave with the fewest of them."""
        skills = tuple(a for a in plan if a < CARD)
        orders = [skills + cards for cards in permutations(plan[len(skills):])]  # the plan itself comes first
        return min(orders, key=lambda p: self._clears(p) or NUM_CARDS + 1)

    # ----- candidates -----

    def _prune(self, plan: Plan, cheap_first: bool = False) -> Plan:
        """Leave out every skill the wave clear does not need, starting with the most (or least) valuable one."""
        env, values = self._fork(), []
        for action in plan:
            use = _describe(env, action)
            order_change = 4.0 if ORDER <= action < TARGET else 0.0
            values.append(_skill_value(use.skill) if use else order_change)
            env.step(action)
        kept = [True] * len(plan)
        skills = [i for i, a in enumerate(plan) if a < CARD]
        for i in sorted(skills, key=lambda i: values[i], reverse=not cheap_first):
            kept[i] = False
            if not self._clears(tuple(a for a, keep in zip(plan, kept) if keep)):
                kept[i] = True
        return tuple(a for a, keep in zip(plan, kept) if keep)

    def _skill_uses(self, env: _PlanEnv) -> list[_Use]:
        return [_describe(env, int(a)) for a in np.flatnonzero(env.action_masks()[:ORDER])]

    def _charge(self, env: _PlanEnv, dealer: Servant, own_first: bool) -> list[int] | None:
        """Skills that fill the dealer's gauge, or None if there are not enough of them."""
        plan: list[int] = []
        while dealer.np < FULL_NP:
            options = []
            for use in self._skill_uses(env):
                gain = sum(e.value for e in use.skill.effects if e.effect_type is E.NP_CHARGE and
                           any(s is dealer for s in _receivers(e.target, use, env.eng.party)))
                if gain > 0:
                    options.append(((use.user is dealer) == own_first, min(gain, FULL_NP - dealer.np), -use.action))
            if not options or len(plan) >= MAX_NON_CARD_ACTIONS:
                return None
            action = -max(options)[2]
            env.step(action)
            plan.append(action)
        return plan

    def _next_buff(self, env: _PlanEnv, dealer: Servant) -> int | None:
        """The longest lasting damage buff left for the dealer; NP charges and cooldown cuts are not touched."""
        kinds = _DAMAGE_BUFFS | {CARD_BUFF[dealer.noble_phantasm.card_type]}
        options = []
        for use in self._skill_uses(env):
            effects = use.skill.effects
            if any(e.effect_type in (E.NP_CHARGE, E.COOLDOWN_DOWN) for e in effects):
                continue
            useful = [e for e in effects if e.effect_type in _DAMAGE_DEBUFFS or e.effect_type in kinds and
                      any(s is dealer for s in _receivers(e.target, use, env.eng.party))]
            if useful:
                options.append((max(e.turns if e.turns > 0 else 9 for e in useful),
                                sum(min(e.value, 1.0) for e in useful if not e.versus), -use.action))
        return -max(options)[2] if options else None

    @staticmethod
    def _np_chain(env: _PlanEnv, slot: int) -> Plan:
        """The dealer's NP and the two hardest hitting cards."""
        eng = env.eng
        cards = sorted(range(len(eng.hand)), key=lambda i: _card_strength(eng, i), reverse=True)[:2]
        return NP + slot, CARD + cards[0], CARD + cards[1]

    def _np_turns(self, start: _PlanEnv) -> Iterator[tuple[Plan, _PlanEnv, bool]]:
        """NP turns of every damage dealer: charge, buff until the wave falls for sure, fire.

        Yields the turn, the battle after it and whether the wave fell. `start` has to use the worst dice.
        """
        wave = start.eng.wave_idx
        for slot, servant in enumerate(start.eng.party):
            if not servant.alive or servant.noble_phantasm.damage_mult <= 0:
                continue
            charges = []
            for own_first in (True, False):
                env = _PlanEnv.fork(start, start.scenario, worst=True)
                dealer = env.eng.party[slot]
                plan = self._charge(env, dealer, own_first)
                if plan is None or plan in charges:
                    continue
                charges.append(list(plan))
                while self.line_budget > 0 and not env.over and env.action_masks()[NP + slot]:
                    self.line_budget -= 1
                    after = _PlanEnv.fork(env, env.scenario, worst=True)
                    chain = self._np_chain(env, slot)
                    for action in chain:
                        after.step(action)
                    cleared = after.eng.state == "win" or after.eng.wave_idx > wave
                    buff = None if cleared else self._next_buff(env, dealer)
                    if buff is None or len(plan) >= MAX_NON_CARD_ACTIONS:
                        yield (*plan, *chain), after, cleared
                        break
                    env.step(buff)
                    plan.append(buff)

    def _line(self, start: _PlanEnv) -> list[Plan]:
        """Turns that clear one wave each, for as many of the remaining waves as the search can manage."""
        best: list[Plan] = []
        left = self.waves - start.eng.wave_idx
        for plan, after, cleared in self._np_turns(start):
            if cleared:
                line = [plan, *(self._line(after) if not after.over else ())]
                if len(line) > len(best):
                    best = line
            if len(best) == left:
                break
        return best

    def _add_policy_turn(self, allowed: np.ndarray | None = None, **sampling: Any) -> Plan:
        env = self._fork()
        plan = self._policy_turn(env, allowed, **sampling)
        self.found.setdefault(plan, env)
        return plan

    def _star_turn(self) -> Plan | None:
        """Star skills first, then the three face cards that hit hardest with those stars; None without such skills.

        The engine deals the stars of a skill to the hand at once, so they are for the cards of this very turn.
        """
        env, plan = self._fork(), []
        while len(plan) < MAX_NON_CARD_ACTIONS:
            eng = env.eng
            uses = [u for u in self._skill_uses(env) if any(e.effect_type is E.STAR_GAIN for e in u.skill.effects)]
            if not uses or sum(c.stars for c in eng.hand) >= MAX_CARD_STARS * NUM_CARDS:
                break
            strength = [0.0] * len(eng.party)  # what comes with the stars goes to the servant with the best cards
            for i, card in enumerate(eng.hand):
                strength[card.servant_idx] += _card_strength(eng, i)
            action = max(uses, key=lambda u: (strength[u.action % 3], -u.action)).action
            env.step(action)
            plan.append(action)
        if not plan or env.over:
            return None
        self.star_skills = tuple(plan)
        hand = env.eng.hand
        best = sorted(range(len(hand)), reverse=True, key=lambda i: (
            _card_strength(env.eng, i) * (1 + crit_chance(hand[i].stars) * (CRIT_MULT - 1))))
        return (*plan, *(CARD + i for i in best[:NUM_CARDS]))

    def _find_candidates(self) -> None:
        """Fill `found`, without duplicates and with the greedy policy turn first."""
        found = self.found
        greedy = self._add_policy_turn(self.allowed)
        if self.allowed is None:
            waves_after = self.waves - self.wave - 1
            turns = list(self._np_turns(self._fork(worst=True)))
            for plan, after, cleared in sorted(turns, reverse=True, key=lambda t: (
                    SAVED * _resources(t[1].eng) - PER_CARD * t[1].cards_played)):
                found.setdefault(plan, None)
                if cleared and waves_after:
                    self.lines[plan] = self._line(after)
                    if len(self.lines[plan]) == waves_after:
                        self.found = {plan: None}  # one turn per wave to the end: nothing can beat that
                        return
        self._add_policy_turn(_CARDS_ONLY)  # hold every skill
        self._add_policy_turn(_NO_NP)  # ... and the NPs
        if self.allowed is None:
            self._add_policy_turn(_NO_MASTER)  # hold Order Change and Master skills
            if self._clears(greedy):
                for cheap_first in (False, True):
                    found.setdefault(self._prune(greedy, cheap_first), None)
            elif not any(self._clears(p) for p in found) and (stars := self._star_turn()):
                found.setdefault(stars, None)

        if self.last_wave and (winners := [p for p in found if self._clears(p)]):
            shortest = min(map(len, winners))
            fastest = [self._fastest(p) for p in winners if len(p) == shortest]
            self.found = {min(fastest, key=self._clears): None}
            return
        # The policy's own variety gets at least a quarter of the budget
        for plan in list(found)[max(self.num_candidates - self.num_candidates // 4, 1):]:
            del found[plan]
        for n in range(2 * self.num_candidates):
            if len(found) >= self.num_candidates:
                break
            allowed = self.allowed if self.allowed is not None or n % 4 < 2 else _NO_MASTER
            if n % 2:
                self._add_policy_turn(allowed, temperature=0.5, first_rank=1 + n // 2)
            else:
                self._add_policy_turn(allowed, temperature=(1.0, 1.5, 2.5)[n // 2 % 3])

    # ----- scoring -----

    def _position(self, env: _PlanEnv, cleared_now: int) -> float:
        """How good the battle looks after the rollout."""
        eng = env.eng
        if eng.state == "win":
            turns = eng.turn - 1
            return WIN + WIN_PER_TURN / max(turns, 1) + (WIN_PERFECT if turns <= self.waves else 0.0)
        if eng.state == "lose":
            return LOSE
        value = OUT_OF_TURNS if env.truncated else 0.0
        value += WAVE_NOW * cleared_now + WAVE_LATER * (eng.wave_idx - self.wave - cleared_now)
        living = [e for e in eng.enemies if e.alive]
        hp_left = sum(e.hp + sum(e.break_bars[e.bars_broken:]) for e in living)
        value += ENEMY_HP * (1 - min(hp_left / env.wave_initial_hp, 1.0))
        value -= BREAK_BAR * sum(e.break_bars_remaining for e in living)
        return value + sum(ALLY + ALLY_HP * min(s.hp / max(s.max_hp, 1), 1.0)
                           for s in (*eng.party, *eng.reserve) if s.alive)

    def _star_shortage(self, env: _PlanEnv) -> float:
        """What the critical stars missing on this turn's cards and on the next hand cost, right after the plan.

        Only counts where face cards have to do the work: this turn if the wave still stands, the next one unless an NP
        that is ready ends its wave alone. So stars are worth nothing on waves that are easy anyway. The crits are also
        played out, but in a few scenarios their luck says little about what the stars were worth.
        """
        cost = 0.0
        if env.eng.wave_idx == self.wave:
            cost += CRITS_NOW * (1 - min(env.crit_stars, USEFUL_STARS) / USEFUL_STARS)
        if not self._np_ends_wave(env):
            banked = sum(c.stars for c in env.eng.hand)  # not eng.stars: the engine has already dealt them to the hand
            cost += CRITS_NEXT * (1 - min(banked, USEFUL_STARS) / USEFUL_STARS)
        return cost

    def _np_ends_wave(self, env: _PlanEnv) -> bool:
        """Whether an NP that is ready now ends the wave without any skill, even with the worst dice."""
        mask = env.action_masks()
        for slot, servant in enumerate(env.eng.party):
            if mask[NP + slot] and servant.noble_phantasm.damage_mult > 0:
                after = _PlanEnv.fork(env, env.scenario, worst=True)
                if (self._play(after, self._np_chain(env, slot))
                        and (after.eng.state == "win" or after.eng.wave_idx > env.eng.wave_idx)):
                    return True
        return False

    def _progress(self, env: _PlanEnv) -> float:
        """Waves cleared; a win counts more the sooner it comes."""
        eng = env.eng
        if eng.state == "win":
            return self.waves + 1 / max(eng.turn - 1, 1)
        return -1.0 if eng.state == "lose" else eng.wave_idx

    def _result(self, plan: Plan, k: int) -> _Result:
        if (plan, k) not in self.results:
            self.results[plan, k] = self._play_out(plan, k)
        return self.results[plan, k]

    def _play_out(self, plan: Plan, k: int) -> _Result:
        env = self.found.get(plan) if k == 0 else None
        if env is None:
            env = self._fork(k)
            if not self._play(env, plan):
                return _Result(LOSE, -1.0, NUM_CARDS)  # hangs on a lucky skill effect
        cards = env.cards_played
        score = -WASTE * env.waste - PER_ACTION * len(plan) - PER_CARD * cards
        if not env.over:
            score += (LAST_WAVE_SAVED if self.last_wave else SAVED) * _resources(env.eng)
            score -= self._star_shortage(env)
        cleared_now = env.eng.wave_idx - self.wave
        outcomes = []
        if line := self.lines.get(plan):
            rest = _PlanEnv.fork(env, env.scenario)
            if all(self._play(rest, turn) for turn in line):
                outcomes.append((self._position(rest, cleared_now), self._progress(rest)))
        for _ in range(self.horizon - 1):
            if not env.over:
                self._policy_turn(env)
        outcomes.append((self._position(env, cleared_now), self._progress(env)))
        position, progress = max(outcomes)
        return _Result(score + position, progress, cards)

    def _fired(self, plan: Plan, cards: int) -> set[int]:
        """The NPs among the first cards of the turn."""
        chain = [a for a in plan if a >= CARD]
        return {a for a in chain[:cards - (NUM_CARDS - len(chain))] if a >= NP}

    def _speed_up(self, plan: Plan) -> Plan:
        """Put the cards in a faster order if the battle gets as far and no NP is fired that the plan would have saved.

        The scores alone cannot tell: after another order the rollout gets another hand and other dice, and that
        moves them by more than any tie-breaker.
        """
        fast = self._fastest(plan)
        if fast == plan:
            return plan
        if plan in self.lines:
            self.lines.setdefault(fast, self.lines[plan])
        old, new = ([self._result(p, k) for k in range(SCENARIOS)] for p in (plan, fast))
        if (sum(r.progress for r in new) >= sum(r.progress for r in old)
                and sum(r.cards for r in new) < sum(r.cards for r in old)
                and all(self._fired(fast, n.cards) <= self._fired(plan, o.cards) for n, o in zip(new, old))):
            return fast
        return plan

    def _add_stars(self, plan: Plan) -> Plan:
        """Use the star skills as well if the very same cards are worth more with them."""
        used = {a // 3 for a in plan if a < ORDER}
        stars = tuple(a for a in self.star_skills if a // 3 not in used)
        if not stars or any(ORDER <= a < TARGET for a in plan):  # Order Change: the skills may belong to someone else
            return plan
        skills = sum(a < CARD for a in plan)
        return max(plan, (*plan[:skills], *stars, *plan[skills:]), key=self._total)

    def _total(self, plan: Plan) -> float:
        return sum(self._result(plan, k).score for k in range(SCENARIOS))

    def best(self) -> Plan:
        self._find_candidates()
        plans = list(self.found)
        if len(plans) == 1:
            return plans[0]
        finalists = sorted(plans, key=lambda p: self._result(p, 0).score, reverse=True)[:FINALISTS]
        return self._speed_up(self._add_stars(max(finalists, key=self._total)))


def plan_turn_with_lookahead(
    env: FGOSimEnv, runner: PolicyRunner, *, num_candidates: int = 16, horizon_turns: int = 2, seed: int = 0,
    cards_only: bool = False, damage_roll_floor: float | None = DAMAGE_ROLL_FLOOR,
) -> list[int]:
    """Raw Discrete(56) actions for the rest of this turn, ending with the 3rd card. `env` is left untouched.

    `num_candidates` limits how many different turns are scored, `horizon_turns` (1 to 3) how far each is played.
    `cards_only` plans no skills. `damage_roll_floor` (0.9 to 1.1) is the damage roll of all our attacks in the
    simulation, by default the lowest one of the game; None plays candidates out with random rolls.

    The result only depends on the state, the model and the arguments; it is empty if the battle is over. Skill effects
    with a chance to fail can go differently in the real battle, so a caller that replays the plan there should check
    `env.action_masks()` if the party has any.
    """
    if num_candidates < 1:
        raise ValueError("num_candidates must be at least 1")
    if not 1 <= horizon_turns <= MAX_HORIZON:
        raise ValueError(f"horizon_turns must be 1 to {MAX_HORIZON}")
    if seed < 0:
        raise ValueError("seed must not be negative")
    if damage_roll_floor is not None and not RAND_MIN / 1000 <= damage_roll_floor <= RAND_MAX / 1000:
        raise ValueError(f"damage_roll_floor must be {RAND_MIN / 1000} to {RAND_MAX / 1000}, or None")
    if env.eng.state != "ongoing" or env.terminated or env.truncated:
        return []
    return list(_Planner(env, runner, num_candidates, horizon_turns, seed, cards_only, damage_roll_floor).best())
