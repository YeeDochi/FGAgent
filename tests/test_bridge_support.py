"""Friend support recommender: recommend_support() and POST /v1/recommend-support."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from sheba import deck_builder as db
from server.advisor import PolicyRunner, build_env_from_state_dict, resolve_default_model
from server.bridge_server import BridgeContext, _normalize_request, decide, make_handler
from sheba.servant_lookup import find_servant
from simulator import CRAFT_ESSENCES, Enemy

ARCUEID = {"name": "arcueid", "append5": 1}
EASY = [[{"class_name": "saber", "max_hp": 5_000}]]


@pytest.fixture(scope="module")
def runner():
    try:
        return PolicyRunner(resolve_default_model(None))
    except FileNotFoundError:
        pytest.skip("no exported model")


@pytest.fixture
def decks(monkeypatch):
    """The decks that recommend_support plays."""
    seen, evaluate = [], db.evaluate_deck
    monkeypatch.setattr(db, "evaluate_deck", lambda deck, *args: seen.append(deck) or evaluate(deck, *args))
    return seen


def names(servants):
    return [s.name for s in servants]


def check_rankings(rankings, count):
    assert [r["rank"] for r in rankings] == list(range(1, count + 1))
    keys = [(-r["win_rate"], -r["three_turn_rate"], r["avg_turns"] or float("inf"), -r["avg_damage_ratio"]) for r in rankings]
    assert keys == sorted(keys)
    for r in rankings:
        assert 0 <= r["three_turn_rate"] <= r["win_rate"] <= 1 and 0 <= r["avg_damage_ratio"] <= 1
        assert (r["avg_turns"] is None) == (r["win_rate"] == 0)
        assert r["name"] and r["reason"]
        assert r["class_name"] == find_servant(r["name"]).class_name
    json.dumps(rankings, allow_nan=False)


# ---------- recommend_support ----------


def test_arcueid_koyanskaya_party(runner):
    start = time.perf_counter()
    rankings = db.recommend_support([ARCUEID, "koyan"], ["koyan", "castoria", "skadi", "merlin"], policy_runner=runner)
    assert time.perf_counter() - start < 5
    check_rankings(rankings, 4)
    assert {r["candidate"] for r in rankings} == {"koyan", "castoria", "skadi", "merlin"}


def test_lookahead_finds_the_double_koyanskaya_loop(runner):
    rankings = db.recommend_support([ARCUEID, "koyan"], ["castoria", "skadi", "koyan"], policy_runner=runner, use_lookahead=True)
    check_rankings(rankings, 3)
    assert rankings[0]["candidate"] == "koyan"
    assert (rankings[0]["three_turn_rate"], rankings[0]["avg_turns"]) == (1.0, 3.0)
    assert rankings[1]["three_turn_rate"] < 1
    assert "2/2 within 3 turns" in rankings[0]["reason"] and "COOLDOWN_DOWN" in rankings[0]["reason"]


@pytest.mark.parametrize("party", [
    ["spishtar", "castoria"], ["cu", "skadi"], ["arcueid", "koyan"], ["mash"],
    ["arcueid", "koyan", "waver", "castoria", "mash"],
])
def test_all_kinds_of_parties(runner, party):
    check_rankings(db.recommend_support(party, ["koyan", "castoria", "skadi"], policy_runner=runner), 3)


def test_default_candidates_and_runner(runner):
    warnings = []
    rankings = db.recommend_support(["arcueid", "koyan"], warnings=warnings)
    check_rankings(rankings, len(db.META_SUPPORTS))
    assert {r["name"] for r in rankings} == set(db.META_SUPPORTS) and warnings == []
    assert db.recommend_support(["arcueid", "koyan"], []) == rankings  # repeatable, and an empty list is no list


def test_servant_specs_are_applied(runner, decks):
    spec = {"name": "arcueid", "ce": "black_grail_mlb", "append2": 10, "append5": 3, "skill_levels": [10, 9, 1], "np_level": 5}
    friend = {"name": "koyan", "ce": "kaleidoscope_mlb", "np_level": None}
    db.recommend_support([spec, "waver"], [friend], EASY, runner, n_eval=1)
    arcueid, waver, koyan = decks[0].equipped()
    assert (arcueid.append2_level, arcueid.append5_level, arcueid.skill_levels, arcueid.np_level) == (10, 3, (10, 9, 1), 5)
    assert arcueid.ce == CRAFT_ESSENCES["black_grail_mlb"] and koyan.ce == CRAFT_ESSENCES["kaleidoscope_mlb"]
    assert waver == find_servant("waver")  # nothing given: the same servant as everywhere else


@pytest.mark.parametrize("party, slot, expected", [
    (["arcueid"], 2, ["arcueid", "merlin"]),
    (["arcueid", "koyan"], 2, ["arcueid", "koyan", "merlin"]),
    (["arcueid", "koyan"], 0, ["merlin", "arcueid", "koyan"]),
    (["arcueid", "koyan", "waver", "mash", "skadi"], 2, ["arcueid", "koyan", "merlin", "waver", "mash", "skadi"]),
    (["arcueid", "koyan", "waver", "mash", "skadi", "oberon"], 1, ["arcueid", "merlin", "waver", "mash", "skadi", "oberon"]),
])
def test_support_starts_in_the_front_line(runner, decks, party, slot, expected):
    db.recommend_support(party, ["merlin"], EASY, runner, n_eval=1, support_slot=slot)
    assert names(decks[0].party) == [find_servant(n).name for n in expected]


def test_unusable_and_repeated_candidates_are_left_out(runner):
    warnings = []
    rankings = db.recommend_support(["arcueid"], ["nobody", "koyan", "Koyanskaya of Light", {"name": "koyan", "ce": "golden_sumo"}],
                                    EASY, runner, n_eval=1, warnings=warnings)
    check_rankings(rankings, 2)  # the same servant with a CE is another support
    assert len(warnings) == 1 and "candidates[0] (nobody)" in warnings[0]


def test_quest_waves(runner):
    objects = [[Enemy(name="Enemy0", class_name="saber", max_hp=5_000, atk=5_000)]]
    ours = db.recommend_support(["arcueid"], ["koyan"], objects, runner)
    assert ours[0]["win_rate"] == ours[0]["three_turn_rate"] == 1
    warnings = []
    hopeless = db.recommend_support(["mash"], ["merlin"], [[{"class_name": "??", "max_hp": 10**8, "atk": 10**6}]], runner,
                                    n_eval=1, warnings=warnings)
    check_rankings(hopeless, 1)
    assert hopeless[0]["win_rate"] == 0 and "shielder" in warnings[0]


@pytest.mark.parametrize("kwargs, message", [
    ({"my_servants": []}, "1 to 6"),
    ({"my_servants": "arcueid"}, "list"),
    ({"my_servants": ["mash"] * 7}, "1 to 6"),
    ({"my_servants": ["arcueid", "nobody"]}, r"my_servants\[1\] \(nobody\)"),
    ({"my_servants": [None]}, "needs a name"),
    ({"my_servants": [{"name": "mash", "ce": "excalibur"}]}, "excalibur"),
    ({"my_servants": [{"name": "mash", "append_5": 1}]}, "unknown key.*append_5"),
    ({"my_servants": [{"name": "mash", "append5": 11}]}, "append"),
    ({"my_servants": [{"name": "mash", "np_level": "5"}]}, "whole numbers"),
    ({"my_servants": [{"name": "mash", "skill_levels": [10]}]}, "skill_levels"),
    ({"candidates": ["nobody"]}, "no usable support"),
    ({"candidates": "koyan"}, "candidates"),
    ({"quest_waves": [[]]}, r"quest_waves\[0\]"),
    ({"quest_waves": [[{"class_name": "saber"}]]}, "max_hp"),
    ({"quest_waves": [[{"class_name": "saber", "max_hp": "many"}]]}, r"quest_waves\[0\]\[0\]"),
    ({"n_eval": 0}, "n_eval"),
    ({"n_eval": True}, "n_eval"),
    ({"support_slot": 3}, "support_slot"),
])
def test_bad_input(kwargs, message):
    with pytest.raises(ValueError, match=message):
        db.recommend_support(**{"my_servants": ["mash"], "policy_runner": object()} | kwargs)


# ---------- POST /v1/recommend-support ----------


@pytest.fixture
def post(runner):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(BridgeContext(runner, api_key="secret")))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def send(body, key="secret"):
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/v1/recommend-support",
                                     data=json.dumps(body).encode(), headers={"X-API-Key": key}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    yield send
    server.shutdown()
    server.server_close()


def test_http_recommendation(post):
    status, body = post({"my_servants": [ARCUEID, "koyan"], "candidates": ["koyan", "castoria", "nobody"],
                         "quest_waves": None, "n_eval": 2, "use_lookahead": False})
    assert status == 200
    check_rankings(body["rankings"], 2)
    assert body["recommended"] == body["rankings"][0] and body["elapsed_ms"] > 0
    assert len(body["warnings"]) == 1


def test_http_recommendation_of_a_class_that_is_not_in_every_list(post):
    status, answer = post({"my_servants": [ARCUEID, "koyan"], "candidates": ["oberon", "nobody"], "use_lookahead": False})
    assert status == 200
    check_rankings(answer["rankings"], 1)
    assert answer["recommended"]["class_name"] == "pretender" and len(answer["warnings"]) == 1


def test_http_waves_as_a_program_sends_them(post, decks):
    """With all fields, also those that have their usual value."""
    enemy = {"name": "Moriarty", "class_name": "archer", "max_hp": 218960, "charge_max": 3, "break_bars": [177905], "np_aoe": False}
    boss = {"name": "Boss", "class_name": "lancer", "max_hp": 60000, "charge_max": 4, "break_bars": [], "np_aoe": False}
    waves, warnings = [[enemy, {**enemy, "np_aoe": True}], [boss]], []
    parsed = db._support_waves(waves, warnings)
    assert [[e.max_hp for e in w] for w in parsed] == [[218960, 218960], [60000]] and not warnings
    assert parsed[0][0].break_bars == (177905,)
    member = {"name": "arcueid", "np_level": 2, "skill_levels": [7, 10, 1]}
    assert db._support_member(member, "x")[0].skill_levels == (7, 10, 1)
    status, answer = post({"my_servants": [member, "koyan"], "candidates": ["merlin"], "quest_waves": waves, "n_eval": 1, "use_lookahead": False})
    assert status == 200 and not answer["warnings"]
    assert post({"my_servants": ["mash"], "candidates": ["merlin"], "n_eval": 1, "use_lookahead": False})[0] == 200  # the usual quest


def test_the_server_accepts_enemies_whose_hp_nobody_could_read(runner):
    out = decide({"party": [{"name": n} for n in ("artoria", "zhuge_liang", "cu_chulainn")], "enemies": [{}]}, runner)
    assert out["actions"][-1]["type"] == "card_chain"
    assert any("hp omitted" in w for w in out["warnings"])


def fight(**over):
    return {"party": [{"name": n} for n in ("artoria", "zhuge_liang", "cu_chulainn")],
            "enemies": [{"name": n, "class_name": "archer", "hp": 20_000} for n in ("a", "b")], **over}


@pytest.mark.parametrize("percent", [[30, 30, 20, 20, 20], [0] * 5, [100] * 5, [80, 0, 0, 0, 0]])
def test_stars_are_on_the_cards_as_in_training(percent):
    """The simulator deals them before the model acts, so it has never seen any in the engine's own counter."""
    hand = [{"card": "B", "servant_idx": 0, "crit_pct": n} for n in percent]
    state, _ = _normalize_request(fight(hand=hand, stars=0))
    env = build_env_from_state_dict(state)
    assert env.eng.stars == 0 and [c.stars * 10 for c in env.eng.hand] == percent


def test_a_hand_that_was_read_wrongly_is_repaired():
    hand = [{"card": "B", "servant_idx": 1}] * 3 + [{"card": "?", "servant_idx": 1}, {"card": "A", "servant_idx": 7}]
    state, warnings = _normalize_request(fight(hand=hand))
    assert [(c["card"], c["servant_idx"]) for c in state["hand"]] == [("B", 1)] * 4 + [("A", 0)]
    assert any("hand[3]" in w for w in warnings) and any("hand[4]" in w for w in warnings)


def test_the_dead_do_not_act_and_are_no_target(runner):
    request = fight(target_idx=0)
    request["party"][1]["alive"] = request["enemies"][0]["alive"] = False
    state, warnings = _normalize_request(request)
    assert state["target_idx"] == 1 and any("target_idx 0" in w for w in warnings)
    assert (state["party"][1]["hp"], state["enemies"][0]["hp"]) == (0, 0)
    actions = decide(request, runner)["actions"]
    assert actions and not any(a.get("servant_idx") == 1 for a in actions)


def test_locked_master_skills_are_never_planned(runner):
    """The app and other clients send 99 for a skill that is not there."""
    out = decide(fight(master_cooldowns=[99] * 3, reserve=[{"name": "mash"}]), runner)
    assert out["actions"] and not {"master_skill", "order_change"} & {a["type"] for a in out["actions"]}


def test_http_support_slot(post, decks):
    for body in ({"my_servants": ["arcueid", "koyan"], "support_slot": 0},
                 {"my_servants": [{"name": "arcueid", "support_slot": 0}, "koyan"]}):
        assert post(body | {"candidates": ["merlin"], "quest_waves": EASY, "n_eval": 1})[0] == 200
        assert names(decks.pop().party)[0] == "Merlin"


@pytest.mark.parametrize("body", [
    {}, {"my_servants": []}, {"my_servants": None}, {"my_servants": ["nobody"]}, {"my_servants": [{"ce": "golden_sumo"}]},
    {"my_servants": ["mash"], "use_lookahead": "yes"}, {"my_servants": ["mash"], "candidates": ["nobody"]}, ["mash"],
])
def test_http_bad_request(post, body):
    status, answer = post(body)
    assert status == 400 and answer["error"] == "invalid_request" and answer["detail"]


def test_http_needs_the_api_key(post):
    assert post({"my_servants": ["mash"]}, key="wrong")[0] == 401
