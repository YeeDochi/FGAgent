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
from server.advisor import PolicyRunner, resolve_default_model
from server.bridge_server import BridgeContext, make_handler
from harness.client import BridgeClient
from harness.config import BridgeConfig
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

    send.url = f"http://127.0.0.1:{server.server_address[1]}"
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


def test_harness_client_gets_the_recommendation(post):
    config = BridgeConfig(url=post.url, api_key="secret")
    answer = BridgeClient(config).recommend_support([ARCUEID, "koyan"], ["oberon", "nobody"], use_lookahead=False)
    check_rankings(answer["rankings"], 1)
    assert answer["recommended"]["class_name"] == "pretender" and len(answer["warnings"]) == 1
    assert BridgeClient(config).recommend_support(["nobody"]) is None  # HTTP 400
    assert BridgeClient(BridgeConfig(url=post.url)).recommend_support(["mash"]) is None  # HTTP 401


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
