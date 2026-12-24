"""Stress test and speed benchmark: python -m simulator.benchmark [battles]"""
import math
import sys
from time import perf_counter

import numpy as np

from .engine import BattleEngine
from .formulas import ATTRIBUTE_AFFINITY, CLASS_ATK_MOD
from .models import CARD_BUFF, Enemy
from .mystic_codes import MYSTIC_CODES
from .servant_pool import SERVANT_POOL, load_preset

MAX_TURNS = 300
_POOLS = [[load_preset(key, level) for key in SERVANT_POOL] for level in (1, 2, 5)]  # one per NP gauge limit


def random_setup(seed: int) -> dict:
    """Random 1-6 servant party, mystic code and 1-3 waves; keyword arguments for BattleEngine.reset."""
    rng = np.random.default_rng(seed)
    classes = list(CLASS_ATK_MOD)
    waves = [[Enemy(name="enemy", class_name=classes[rng.integers(len(classes))], max_hp=int(rng.integers(10000, 120000)),
                    atk=int(rng.integers(3000, 11000)), charge_max=int(rng.integers(2, 6)), hits=int(rng.integers(1, 5)),
                    np_aoe=bool(rng.integers(2)), crit_rate=float(rng.choice([0.1, 0.3, 0.6])),
                    attribute=[None, *ATTRIBUTE_AFFINITY][rng.integers(6)],
                    death_rate=float(rng.random()), passives=SERVANT_POOL["heracles"].passives if rng.integers(2) else (),
                    traits=SERVANT_POOL["artoria"].traits if rng.integers(2) else frozenset(),
                    cards=tuple(CARD_BUFF)[:3], max_actions=int(rng.integers(1, 4)))
              for _ in range(rng.integers(1, 4))] for _ in range(rng.integers(1, 4))]
    return dict(party=[_POOLS[rng.integers(3)][i] for i in rng.permutation(len(SERVANT_POOL))[:rng.integers(1, 7)]], waves=waves, seed=seed,
                mystic_code=[None, *MYSTIC_CODES.values()][rng.integers(3)])


def play_random(eng: BattleEngine, seed: int, after_turn=lambda result: None) -> int:
    """Play random valid actions to the end; returns the number of turns."""
    rng = np.random.default_rng(seed)
    turns = 0
    while eng.state == "ongoing":
        if turns >= MAX_TURNS:
            raise RuntimeError(f"battle {seed} did not finish in {MAX_TURNS} turns")
        ally = next(i for i, s in enumerate(eng.party) if s.alive)
        for servant, skill in eng.get_valid_skills():
            # A skill can stun or seal its own user, so check again.
            if rng.random() < 0.4 and (servant, skill) in eng.get_valid_skills():
                eng.use_skill(servant, skill, ally)
        for skill in eng.get_valid_master_skills():
            if rng.random() < 0.2:
                eng.use_master_skill(skill, ally)
        swaps = eng.get_valid_order_changes()
        if swaps and rng.random() < 0.3:
            eng.order_change(*swaps[rng.integers(len(swaps))])
        valid = eng.get_valid_cards()
        after_turn(eng.execute_cards([valid[i] for i in rng.permutation(len(valid))[:3]]))
        turns += 1
    return turns


def fingerprint(seed: int, enable_logging: bool = True) -> list:
    """Every turn's HP / NP / charge / stars / damage, checked for impossible values."""
    eng, history = BattleEngine(enable_logging), []

    def check(r) -> None:
        units = [*eng.party, *eng.reserve, *(e for wave in eng.waves for e in wave)]
        numbers = [r.total_damage, r.stars_gained, *r.np_gained, *(u.hp for u in units),
                   *(s.np for s in eng.party + eng.reserve), *(c.stars for c in eng.hand)]
        if not all(math.isfinite(x) and x >= 0 for x in numbers) or any(u.hp > u.max_hp for u in units):
            raise AssertionError(f"battle {seed} turn {r.turn}: bad state {numbers}")
        history.append((numbers, [e.charge for e in eng.enemies], r.state, r.log))

    eng.reset(**random_setup(seed))
    play_random(eng, seed, check)
    return history


def stress(battles: int) -> None:
    for seed in range(battles):
        if fingerprint(seed) != fingerprint(seed):
            raise AssertionError(f"battle {seed} is not deterministic")


def ms_per_battle(battles: int, enable_logging: bool = True) -> float:
    eng, setups = BattleEngine(enable_logging), [random_setup(s) for s in range(battles)]
    start = perf_counter()
    for seed, setup in enumerate(setups):
        eng.reset(**setup)
        play_random(eng, seed)
    return (perf_counter() - start) * 1000 / battles


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    stress(n)
    print(f"stress: {n} battles x2, no errors, NaN, negative HP or endless battles; deterministic")
    for logging in (True, False):
        best = min(ms_per_battle(n, logging) for _ in range(5))
        print(f"speed: {best:.2f} ms/battle (best of 5, logging {'on' if logging else 'off'})")
