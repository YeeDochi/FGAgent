"""Pick a turn by playing the battle to its end: the candidates of lookahead.py, judged by how often they go on to win.

lookahead.py stops after a few turns and judges the position by rule. Here every candidate is followed by the greedy policy
until the battle is over, many times with other dice and another deck order. Most of the battles go to the candidates that
look best so far. With a critic the battles can stop after a few turns instead: the rewards so far plus what the critic
expects of the rest take the place of the result, at a fraction of the price. The dice are fair ones: a win rate against the worst damage rolls would not be a win rate.
"""
from __future__ import annotations

from collections.abc import Callable

import numpy as np

from server.advisor import PolicyRunner
from env.fgo_sim_env import FGOSimEnv
from laplace.lookahead import Plan, _PlanEnv, _Planner

GAMMA = 0.99  # the critic's, see train.new_model
ROUNDS = (12, 3), (5, 5), (3, 8)  # (candidates still in the race, battles that each of them plays now)


class _ToTheEnd(_Planner):
    def __init__(self, env: FGOSimEnv, runner: PolicyRunner, rounds: tuple[tuple[int, int], ...], seed: int,
                 critic: Callable[[np.ndarray], np.ndarray] | None, turns: int, cards_only: bool = False) -> None:
        super().__init__(env, runner, rounds[0][0], 1, seed, cards_only, None)
        self.critic, self.last_turn = critic, env.eng.turn + turns
        self.rounds, self.seed = rounds, seed

    def _start(self, plan: Plan, k: int) -> _PlanEnv:
        while len(self.roots) <= k:  # another future: its own dice and deck order
            root = _PlanEnv.fork(self.roots[0], (self.seed, len(self.roots)))
            root.eng._deck = [root.eng._deck[i] for i in root.eng.rng.permutation(len(root.eng._deck))]
            self.roots.append(root)
        env = self._fork(k)
        env.earned, env.weight = 0.0, 1.0
        for action in plan:  # if a lucky effect fails to come, the policy goes on from there
            if env.over or not env.action_masks()[action]:
                break
            self._step(env, action)
        return env

    @staticmethod
    def _step(env: _PlanEnv, action: int) -> None:
        env.earned += env.weight * env.step(action)[1]
        env.weight *= GAMMA

    def _finish(self, envs: list[_PlanEnv]) -> None:
        """Play all battles on side by side, so that the policy answers for all of them at once."""
        while going := [e for e in envs if not e.over and (self.critic is None or e.eng.turn < self.last_turn)]:
            masks = np.stack([e.action_masks() for e in going])
            for e, action in zip(going, self.runner.best_actions(np.stack([e.observe() for e in going]), masks), strict=True):
                self._step(e, int(action))

    def _values(self, envs: list[_PlanEnv]) -> list[float]:
        if self.critic is None:
            return [self._outcome(e) for e in envs]
        values = [e.earned for e in envs]
        if going := [i for i, e in enumerate(envs) if not e.over]:
            for i, rest in zip(going, self.critic(np.stack([envs[i].observe() for i in going])), strict=True):
                values[i] += envs[i].weight * float(rest)
        return values

    @staticmethod
    def _outcome(env: _PlanEnv) -> float:
        """A win is what counts. How fast it came, or how far a lost battle got, only decides between equals."""
        eng = env.eng
        if eng.state == "win":
            return 1.0 - 0.005 * eng.turn
        waves = [sum(e.max_hp + sum(e.break_bars) for e in w) for w in eng.waves]
        left = sum(waves[eng.wave_idx + 1:]) + sum(e.hp + sum(e.break_bars[e.bars_broken:]) for e in eng.enemies if e.alive)
        return 0.2 * (1 - min(left / max(sum(waves), 1), 1.0))

    def best(self) -> Plan:
        scores = self.scores()
        return max(scores, key=scores.__getitem__)

    def scores(self) -> dict[Plan, float]:
        """What every candidate is worth. Those that drop out early are judged by fewer battles and get no better than
        the worst one that stayed, so that luck cannot make them the best."""
        self._find_candidates()
        plans, values = list(self.found), {p: [] for p in self.found}
        if len(plans) == 1:
            return {plans[0]: 0.0}  # nothing to compare it with
        final: dict[Plan, float] = {}
        played = 0
        for keep, battles in self.rounds:
            plans.sort(key=lambda p: -np.mean(values[p]) if values[p] else 0.0)
            plans, out = plans[:keep], plans[keep:]
            final.update((p, float(np.mean(values[p])) if values[p] else -np.inf) for p in out)
            jobs = [(p, self._start(p, k)) for p in plans for k in range(played, played + battles)]
            self._finish([env for _, env in jobs])
            for (p, _), value in zip(jobs, self._values([env for _, env in jobs]), strict=True):
                values[p].append(value)
            played += battles
            results = {env.eng.state for _, env in jobs}
            if self.critic is None and len(results) == 1:
                break  # won or lost whatever we do: more battles would only measure speed
        stayed = {p: float(np.mean(values[p])) for p in plans}
        worst = min(stayed.values())
        return stayed | {p: min(v, worst) for p, v in final.items() if v > -np.inf}


def plan_turn_to_the_end(env: FGOSimEnv, runner: PolicyRunner, *, rounds: tuple[tuple[int, int], ...] = ROUNDS,
                         seed: int = 0, critic: Callable[[np.ndarray], np.ndarray] | None = None, turns: int = 2,
                         cards_only: bool = False) -> list[int]:
    """Like lookahead.plan_turn_with_lookahead: the actions for the rest of this turn; `env` is left untouched.

    `cards_only` plans no skills for this turn; the turns after it may use them.

    With `critic` (a batch of observations -> expected returns) battles stop after `turns` turns, this one included. It
    has to be used with the rewards it was trained on, so `env` needs the same `speed_clear_mode`.
    """
    if env.eng.state != "ongoing" or env.terminated or env.truncated:
        return []
    return list(_ToTheEnd(env, runner, rounds, seed, critic, turns, cards_only).best())
