"""The curriculum of Trismegistus v3 on the Chaldeas engine: trismegistus/chaldeas_curriculum.py and train_v3_curriculum.py"""
import copy
import re
from pathlib import Path

import numpy as np
import pytest

if pytest.importorskip("chaldeas", exc_type=ImportError).__file__ is None:
    # The folder of the submodule is there, but empty
    pytest.skip("no engine, run git submodule update --init", allow_module_level=True)
from laplace import accounts as A  # noqa: E402
from laplace import stages as S  # noqa: E402
from trismegistus import chaldeas_curriculum as C  # noqa: E402
from trismegistus import train_v3_curriculum as T  # noqa: E402

pytestmark = [pytest.mark.skipif(not (S.FOLDER / "stages.json").exists(), reason="no quests, run python -m laplace.stages"),
              pytest.mark.filterwarnings("ignore:enemies will not act quite")]
KOTLIN = Path(__file__).parents[1] / "android"


@pytest.fixture(scope="module")
def pool():
    return S.Pool.load()


def plays(monkeypatch, won):
    """Battles with a result that is known"""
    results = iter(won)
    monkeypatch.setattr(C, "run_chaldeas_battle", lambda *a, **k: {
        "win_rate": float(next(results)), "avg_turn": 5.0, "avg_score": 0.5, "avg_progress": 0.5})


def begun(pool, stage, wanted=lambda env: True, **options):
    env = C.ChaldeasCurriculumEnv(pool, curriculum_stage=stage, **options)
    for seed in range(300):
        env.reset(seed=seed)
        if wanted(env):
            return env
    raise AssertionError("no such account")


def test_the_battles_follow_each_other_as_in_the_story(pool):
    env = begun(pool, 2)
    order = list(C._load_story()[0])
    places = [order.index(s.key) for s in [env.stages[0], *env.upcoming]]
    assert 3 <= len(env.stages) <= 8 and places == sorted(places)
    assert env.upcoming[:len(env.stages) - 1] == env.stages[1:]
    assert not any(s.held_out for s in env.story)
    assert all(s.held_out for s in C.ChaldeasCurriculumEnv(pool, held_out=True).story)


def test_the_model_sees_the_battles_to_come(pool):
    venv = T.VectorizedCurriculumEnv(pool, curriculum_stage=2)
    before, _ = venv.reset(seed=1)
    env = venv.env
    at = env.start + env.stage_idx
    env.story = [*env.story[:at + 1], *reversed(env.story[at + 1:])]  # the present battle stays
    after, _ = venv._encode()
    assert not np.array_equal(before, after)


def test_strength_is_that_of_the_party_rule(pool):
    env = begun(pool, 2)
    for s in env.account.servants[:6]:
        assert env.strengths(s, env.upcoming[:3]) == pytest.approx([A.strength(s, b.enemies) for b in env.upcoming[:3]], rel=1e-5)


def test_what_is_collected_is_what_was_missing_and_can_be_used(pool, monkeypatch):
    env = begun(pool, 1, lambda e: e.ahead_mode and any(e.best_source(i) for i in range(len(e.account.servants))))
    idx = next(i for i in range(len(env.account.servants)) if env.best_source(i))
    lack, source = env.missing(env.goal(idx)), env.best_source(idx)[0]
    stock, ap = dict(env.inv.materials), env.inv.ap_spent
    assert set(lack) & set(source.drops)
    for _ in range(40):  # drops are a matter of luck
        if env.goal(idx) is None or not env.best_source(idx):
            break
        env.step(("Collect", idx))
    gained = {k: n - stock.get(k, 0) for k, n in env.inv.materials.items() if n != stock.get(k, 0)}
    assert set(gained) & set(lack) and min(gained.values()) > 0 and env.inv.ap_spent > ap


def test_drops_are_right_on_average(pool):
    env = begun(pool, 1, lambda e: e.ahead_mode and e.best_source(0))
    source, _ = env.best_source(0)
    env.best_source = lambda *a: (source, C.MAX_COLLECT)
    before = dict(env.inv.materials)
    for _ in range(400):
        env.step(("Collect", 0))
    for key, rate in source.drops.items():
        assert (env.inv.materials[key] - before[key]) / 400 / C.MAX_COLLECT == pytest.approx(rate, rel=0.15)


def test_who_is_raised_costs_what_the_game_wants_and_changes_nothing_else(pool):
    env = begun(pool, 0)
    for _ in range(300):
        options = [a for a in env.legal_actions() if a[0] != "Fight"]
        if not options:
            break
        kind, arg = options[env.steps % len(options)]
        idx = arg[0] if kind == "RaiseSkill" else arg
        old, stock = copy.deepcopy(env.account.servants[idx]), copy.deepcopy(env.inv)
        env.since_fight = 0
        env.step((kind, arg))
        new = env.account.servants[idx]
        changed = {k for k in old if old[k] != new[k]}
        assert changed <= {"RaiseLevel": {"lv"}, "Ascend": {"limitCount", "skillIds"}, "RaiseSkill": {"skillLvs"}}[kind]
        assert all(a == b or a is None for a, b in zip(old["skillIds"], new["skillIds"], strict=True))
        assert new["lv"] <= env._asc_cap(new) and max(new["skillLvs"]) <= max(C.MAX_SKILL, *old["skillLvs"])
        assert env.inv.qp < stock.qp and min(env.inv.materials.values()) >= 0
        assert env.inv.embers < stock.embers if kind == "RaiseLevel" else env.inv.materials != stock.materials
        assert env.inv.materials.get("lore", 0) == stock.materials.get("lore", 0)


def test_feeding_takes_the_experience_of_the_game(pool):
    env = begun(pool, 0)
    idx = next(i for i, s in enumerate(env.account.servants) if env.embers_to_cap(i) > 2 * C.EMBERS_AT_ONCE)
    table = C._exp_table()[env._svt_info(env.account.servants[idx])["growthCurve"]]
    start = table[env.account.servants[idx]["lv"] - 1]
    for _ in range(2):  # what is left over counts for the next time
        env.step(("RaiseLevel", idx))
    level = env.account.servants[idx]["lv"]
    total = start + 2 * C.EMBERS_AT_ONCE * C.EMBER_EXP
    assert table[level - 1] <= total < table[level] and env.exp[idx] == total - table[level - 1]


def test_only_what_the_contract_allows(pool, monkeypatch):
    plays(monkeypatch, [0, 0, 0, 1, 0])
    env = begun(pool, 2, lambda e: not e.ahead_mode and any(e.can_feed(i) for i in range(len(e.account.servants))))
    kinds = lambda: {k for k, _ in env.legal_actions()}  # noqa: E731
    assert not kinds() & {"Farm", "Collect"}  # nothing was lost
    env.step(("Fight", None))
    assert {"Fight", "Farm"} <= kinds() and all(s.war is None for s in env.sources())  # the daily quests
    env.step(("Fight", None))
    env.step(("Fight", None))
    assert "Fight" not in kinds()
    env.step(("RaiseLevel", next(i for i in range(len(env.account.servants)) if env.can_feed(i))))
    assert "Fight" in kinds() and env.losses == 0 and env.defeats == 3
    env.step(("Fight", None))
    assert env.defeats == 0 and not kinds() & {"Farm", "Collect"}
    env.since_fight = C.STEPS_AFTER_WIN
    assert kinds() == {"Fight"}


def test_it_ends_after_too_many_defeats(pool, monkeypatch):
    plays(monkeypatch, [0] * C.MAX_DEFEATS)
    env = begun(pool, 2)
    assert [env.step(("Fight", None))[2] for _ in range(C.MAX_DEFEATS)] == [False] * (C.MAX_DEFEATS - 1) + [True]


def test_free_quests_only_of_finished_chapters(pool):
    env = begun(pool, 2, lambda e: e.ahead_mode and e.war_of[e.current_stage.key] > 102)
    now = env.wars.index(env.war_of[env.current_stage.key])
    wars = {s.war for s in env.sources()} - {None}
    assert wars and all(env.wars.index(w) < now for w in wars)


@pytest.mark.parametrize("stage", [0, 1, 2])
def test_the_mask_is_the_same_as_the_rules_of_the_environment(pool, stage):
    venv, rng = T.VectorizedCurriculumEnv(pool, curriculum_stage=stage), np.random.default_rng(stage)
    for seed in range(4):
        obs, mask = venv.reset(seed=seed)
        done = False
        while not done:
            assert np.isfinite(obs).all() and np.abs(obs).max() <= 2 and obs.shape == (T.OBS_DIM,)
            legal = [(k, a) for k, a in venv.env.legal_actions()
                     if a is None or isinstance(a, str) or (a[0] if isinstance(a, tuple) else a) in venv.slots]
            assert sorted(map(str, legal)) == sorted(str(venv._action_to_env(int(i))) for i in np.flatnonzero(mask))
            obs, mask, _, done, _ = venv.step(int(rng.choice(np.flatnonzero(mask))))


def test_the_teacher_raises_and_tries_again(pool, monkeypatch):
    plays(monkeypatch, [0, 1])
    venv = T.VectorizedCurriculumEnv(pool, curriculum_stage=0)
    venv.reset(seed=3)
    acts, done = [], False
    while not done:
        acts.append(T.RULES[T.TEACHER](venv, np.random.default_rng(0)))
        *_, done, info = venv.step(acts[-1])
    assert acts[0] == acts[-1] == 0 and 0 < len(acts) - 2 <= T.RAISES and 0 not in acts[1:-1] and info["campaign_cleared"]


def test_the_limits_are_those_of_the_app():
    def number(file, pattern):
        path = next(KOTLIN.glob(f"*/src/main/java/**/{file}.kt"))
        return int(re.search(pattern, path.read_text(encoding="utf-8"))[1].replace("_", ""))

    assert number("PrefsCore", r'"story_max_defeats", (\d+)') == C.MAX_DEFEATS
    assert number("Models", r"MAX_TIMES = ([\d_]+)") == C.MAX_COLLECT
    assert number("Comeback", r"MAX_RAISES = ([\d_]+)") == C.STEPS_AFTER_WIN
    assert number("SafetyRules", r"HIGHEST_SKILL = (\d+)") == C.MAX_SKILL
    assert number("GrowthPlanner", r"MIN_EMBERS = (\d+)") == C.MIN_EMBERS
