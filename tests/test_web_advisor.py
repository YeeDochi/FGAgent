"""Tests for the Web UI server (`web_advisor.py`) and the trace replay benchmark (`scripts/replay_traces.py`)."""
from __future__ import annotations

import copy
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from server import advisor
from server.advisor import SAMPLE_STATE, PolicyRunner, build_env_from_state_dict
from server.bridge_server import DEFAULT_LOOKAHEAD_CANDIDATES, BridgeContext, decide
from laplace.lookahead import plan_turn_with_lookahead
from scripts.replay_traces import compare_models_on_traces, print_report
from server import web_advisor
from simulator.story_quests import list_story_quests
from battle_setup import read_setup
from server.web_advisor import create_server, describe_actions, flatten_actions

# Not the default model: test_recommend_with_lookahead needs a policy that spends more skills than the planner
MODEL = Path("models/archive/fgo_sim_ppo_best.onnx")
BREAK_MODEL = Path("models/archive/fgo_sim_ppo_break_best.onnx")

pytestmark = pytest.mark.skipif(not MODEL.exists(), reason="ONNX model not exported yet")


@pytest.fixture(scope="module")
def runner():
    return PolicyRunner(MODEL)


@pytest.fixture(scope="module")
def traces_dir(tmp_path_factory, runner):
    """Written by the real bridge recorder: two turns of one battle, then a line cut short."""
    path = tmp_path_factory.mktemp("web") / "traces"
    ctx = BridgeContext(runner, record_dir=path)
    for turn in (4, 5):
        request = dict(copy.deepcopy(SAMPLE_STATE), battle_id="battle_01", turn=turn, stars=turn * 3)
        ctx.record(request, decide(request, runner))
    with (path / "battle_01.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"request": {"par')
    (path.parent / "secret.jsonl").write_text("{}", encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def base_url(traces_dir):
    server = create_server("127.0.0.1", 0, MODEL, traces_dir)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def call(url, body=None):
    """(status, parsed JSON) of a GET, or of a POST when there is a body."""
    data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_index_page(base_url):
    with urllib.request.urlopen(base_url + "/", timeout=10) as r:
        assert r.status == 200 and r.headers["Content-Type"].startswith("text/html")
        page = r.read().decode("utf-8")
    assert "실시간 전황 추천" in page and "실전 로그 뷰어" in page and "Battle advisor" in page
    assert "덱 편성 (Deck Builder)" in page and "최적 6인 덱 탐색" in page and "battle.json 복사" in page
    assert "수읽기 모드 (Lookahead)" in page and "어펜드 5" in page and "개념예장" in page and "Lookahead mode" in page
    assert "보스 모의전 & 육성 추천" in page and "샘플 뉴비 계정으로 테스트" in page
    assert "http://" not in page and "https://" not in page  # works offline, loads nothing external


def test_servant_search_and_profile(base_url):
    code, body = call(base_url + "/api/servants?q=oberon")
    assert code == 200 and body["count"] == 1
    oberon = body["servants"][0]
    assert (oberon["name"], oberon["collection_no"]) == ("Oberon", 316)

    code, body = call(base_url + "/api/servants?limit=500")
    assert body["count"] == call(base_url + "/api/meta")[1]["servants_indexed"] > 400

    # Nicknames the plain name search does not know
    assert "Altria Caster" in [s["name"] for s in call(base_url + "/api/servants?q=castoria")[1]["servants"]]
    waver = call(base_url + "/api/servants?q=waver")[1]["servants"][0]

    for spec in (oberon["spec"], waver["spec"]):
        code, profile = call(f"{base_url}/api/servants/{spec}")
        assert code == 200 and profile["max_hp"] > 0 and len(profile["skills"]) == 3 and len(profile["deck"]) == 5
    assert call(base_url + "/api/servants/nobody")[0] == 404
    assert call(base_url + "/api/servants?limit=x")[0] == 400


def test_recommend_matches_bridge_decision(base_url, runner):
    code, body = call(base_url + "/api/recommend", SAMPLE_STATE)
    assert code == 200 and body["latency_ms"] > 0

    steps = body["steps"]
    expected = flatten_actions(decide(SAMPLE_STATE, runner))
    assert [s["raw_action"] for s in steps] == [a["raw_action"] for a in expected]
    assert [s["confidence"] for s in steps] == [a["confidence"] for a in expected]
    assert all(s["type"] in ("card", "np") for s in steps[-3:])
    assert max(len(s["alternatives"]) for s in steps) == 3
    for s in steps:
        assert all(0 < alt["confidence"] <= s["confidence"] for alt in s["alternatives"])
        assert s["raw_action"] not in [alt["raw_action"] for alt in s["alternatives"]]


def test_recommend_with_lookahead(base_url, runner):
    def wave(hp):
        return [{"name": f"e{i}", "class_name": "saber", "hp": hp, "max_hp": hp} for i in range(3)]

    state = {
        "turn": 1, "wave": 1, "total_waves": 3, "mystic_code": "combat_uniform",
        "party": [{"name": "arcueid", "append2": 10, "append5": 1, "ce": "golden_sumo"}, {"name": "koyan"}, {"name": "koyan"}],
        "reserve": [{"name": "waver", "ce": None}],
        "enemies": wave(15_000), "remaining_waves": [wave(20_000), wave(25_000)],
        "hand": [{"servant_idx": i % 3, "card": c, "stars": 0} for i, c in enumerate("BAQBA")],
    }
    url = base_url + "/api/recommend"
    plain = call(url, state)[1]
    code, body = call(url, dict(state, lookahead=True))
    assert code == 200 and body["lookahead_used"] and not plain["lookahead_used"]
    assert body["warnings"] == []

    raw = [s["raw_action"] for s in body["steps"]]
    planned = plan_turn_with_lookahead(build_env_from_state_dict(state), runner, num_candidates=DEFAULT_LOOKAHEAD_CANDIDATES)
    assert raw == planned == [a["raw_action"] for a in flatten_actions(body["decision"])]
    assert len(raw) < len(plain["steps"])  # skills are saved for the later waves
    assert [s["confidence"] for s in body["steps"]] == [a["confidence"] for a in flatten_actions(body["decision"])]
    for s in body["steps"]:
        assert s["raw_action"] not in [alt["raw_action"] for alt in s["alternatives"]] and len(s["alternatives"]) <= 3

    cards = call(url, dict(state, lookahead=True, cards_only=True))[1]
    assert len(cards["steps"]) == 3 and all(s["type"] in ("card", "np") for s in cards["steps"])
    unknown = dict(state, party=[{"name": "arcueid", "ce": "excalibur"}, *state["party"][1:]])
    assert any("excalibur" in w for w in call(url, unknown)[1]["warnings"])
    assert call(url, dict(state, lookahead="yes"))[0] == 422
    assert call(url, dict(state, remaining_waves=[[]]))[0] == 422


def test_recommend_cards_only_and_defeated_units(base_url, runner):
    state = copy.deepcopy(SAMPLE_STATE)
    state["party"][0].update(hp=0, alive=False)
    state["enemies"][0].update(hp=0, alive=False)
    state["cards_only"] = True
    code, body = call(base_url + "/api/recommend", state)
    assert code == 200
    raw = [s["raw_action"] for s in body["steps"]]
    assert len(raw) == 3 and min(raw) >= 48 and 53 not in raw  # the defeated servant cannot use its NP
    assert raw == [a["raw_action"] for a in flatten_actions(decide(state, runner))]
    assert all(alt["raw_action"] >= 48 for s in body["steps"] for alt in s["alternatives"])
    assert any("target_idx" in w for w in body["warnings"])


def test_recommend_rejects_bad_input(base_url):
    url = base_url + "/api/recommend"
    assert call(url, b"{not json")[0] == 400
    assert call(url, [1, 2])[0] == 400
    assert call(url, {})[0] == 422
    unknown = dict(SAMPLE_STATE, party=[{"name": "nobody"}])
    code, body = call(url, unknown)
    assert code == 422 and "nobody" in body["detail"]
    assert call(base_url + "/api/nope")[0] == 404


def test_steps_follow_order_change():
    """After swapping slot 2 with reserve 0, slot 2 is the newcomer and its entered card color no longer applies."""
    raw = [36 + 2 * 3 + 0, 18, 49, 48, 55]
    response = {"actions": [{"raw_action": a, "confidence": 0.5} for a in raw]}
    swap, skill, swapped_card, kept_card, np_card = describe_actions(SAMPLE_STATE, response)
    assert (swap["leaves"], swap["enters"]) == ("Cu Chulainn", "Altria Caster")
    assert skill["actor"] == swapped_card["actor"] == np_card["actor"] == "Altria Caster"
    assert swapped_card["card_replaced"] and swapped_card["card"] is None
    assert not kept_card["card_replaced"] and kept_card["card"] == "B"


def _roster(*extra):
    names = ("arcueid", "koyan", "waver", "castoria", "arash", "mash", "316", *extra)
    return {"servants": [{"name": n, "np_level": 2, "skill_levels": [10, 8, 6], "level_scale": 0.9,
                          "append2_level": 10, "append5_level": 6} for n in names],
            "ce_pool": ["kaleidoscope_mlb", "golden_sumo", "black_grail_mlb"]}


WAVES = [[{"class_name": "lancer", "max_hp": 15_000}] * 3,
         [{"name": "Boss", "class_name": "lancer", "max_hp": 60_000, "break_bars": [30_000], "np_aoe": True}]]


def test_deck_search_custom_waves(base_url, tmp_path, monkeypatch):
    harness_config = tmp_path / "harness_config.json"
    harness_config.write_text(json.dumps({"party": ["mash"], "adb_serial": "phone", "append2": [3], "ces": ["prisma_cosmos"]}), encoding="utf-8")
    monkeypatch.setattr(web_advisor, "HARNESS_CONFIG_PATH", harness_config)
    request = {"roster": _roster("37"), "waves": WAVES, "budget": 6}  # 37 is a second copy of waver
    code, body = call(base_url + "/api/deck-search", request)
    assert code == 200 and body["budget"] == 6 and body["keeps_harness_settings"]

    decks = body["decks"]
    assert [d["rank"] for d in decks] == [1, 2, 3]
    assert [d["score"] for d in decks] == sorted((d["score"] for d in decks), reverse=True)
    assert decks[0]["win_rate"] > 0
    for d in decks:
        assert 0 <= d["win_rate"] <= 1
        assert d["avg_turns"] >= len(WAVES) if d["win_rate"] else d["avg_turns"] is None
        assert len(d["frontline"]) == len(d["reserve"]) == 3
        members = d["frontline"] + d["reserve"]
        assert d["party"] == [m["name"] for m in members] and len(set(d["party"])) == 6
        assert all(m["np_level"] == 2 and m["skill_levels"] == [10, 8, 6] for m in members)
        ces = [m["ce"] for m in members if m["ce"]]
        assert len(ces) == len(set(ces)) and set(ces) <= set(request["roster"]["ce_pool"])
        config = read_setup(d["harness_config"])
        assert config.party == [m["key"] for m in members] and d["harness_config"]["adb_serial"] == "phone"
        assert all((m["append2_level"], m["append5_level"]) == (10, 6) for m in members)
        assert (config.append2, config.append5) == ([10] * 6, [6] * 6)  # not those of the old party
        assert config.ces == [m["ce"] or "" for m in members]
        assert [[e["max_hp"] for e in w] for w in config.waves] == [[15_000] * 3, [60_000]]
    assert json.loads(harness_config.read_text(encoding="utf-8"))["party"] == ["mash"]  # only read, never written

    again = call(base_url + "/api/deck-search", request)[1]
    assert again["decks"] == decks


def test_deck_search_random_roster_and_quest(base_url, tmp_path, monkeypatch):
    monkeypatch.setattr(web_advisor, "HARNESS_CONFIG_PATH", tmp_path / "missing.json")
    meta = call(base_url + "/api/meta")[1]
    assert "shinjuku_moriarty" in [q["key"] for q in meta["quests"]] and len(meta["craft_essences"]) > 5
    assert {"key": "kaleidoscope", "name": "Kaleidoscope", "hp": 0, "starting_np": 80} in meta["craft_essences"]
    assert len(meta["append2_np"]) == 11 and (meta["append2_np"][0], meta["append2_np"][10]) == (0, 20)
    code, roster = call(base_url + "/api/random-roster?size=12&seed=3")
    assert code == 200 and len(roster["servants"]) == 12
    assert call(base_url + "/api/random-roster?size=0")[0] == 400

    code, body = call(base_url + "/api/deck-search", {"roster": roster, "quest": "shinjuku_moriarty", "budget": 3})
    assert code == 200 and len(body["decks"]) == 3 and not body["keeps_harness_settings"]
    assert all(len(d["party"]) == 6 and 0 <= d["avg_progress"] <= 1 for d in body["decks"])


def test_deck_search_plays_by_the_rules_of_the_quest(runner, monkeypatch):
    seen = []
    search = web_advisor.search_best_deck
    monkeypatch.setattr(web_advisor, "search_best_deck", lambda *args, **kw: seen.append(kw) or search(*args, **kw))
    rules = {"field_traits": ("fieldCity",), "disable_order_change": False}
    web_advisor.deck_search({"roster": _roster(), "quest": "shinjuku_moriarty", "budget": 1}, runner)
    assert {k: seen[0][k] for k in rules} == rules
    web_advisor.deck_search({"roster": _roster(), "waves": WAVES, "budget": 1}, runner)
    assert not rules.keys() & seen[1].keys()


@pytest.mark.parametrize("quest, field, no_order_change", [
    ("data/quest_shinjuku_moriarty.json", ("fieldCity",), False), ("lb1_ivan", ("fieldAir",), True)])
def test_advisor_quest_plays_by_the_rules_of_the_quest(quest, field, no_order_change, monkeypatch, capsys):
    envs = []
    make = advisor.FGOSimEnv
    monkeypatch.setattr(advisor, "FGOSimEnv", lambda **kw: envs.append(make(**kw)) or envs[-1])
    monkeypatch.setattr("sys.argv", ["advisor.py", "--quest", quest, "--model", str(MODEL)])
    advisor.main()
    [env] = envs
    assert env.custom_field_traits == field
    assert env.action_masks()[36:45].any() != no_order_change
    assert "AI 추천" in capsys.readouterr().out


@pytest.mark.parametrize("change, message", [
    ({"waves": None}, "quest"),
    ({"quest": "shinjuku_moriarty"}, "either"),
    ({"waves": None, "quest": "../secret"}, "unknown quest"),
    ({"waves": []}, "1 to 3 waves"),
    ({"waves": [[{"class_name": "lancer", "max_hp": 1}] * 4]}, "1 to 3 enemies"),
    ({"waves": [[{"class_name": "lancer", "max_hp": 0}]]}, "max_hp"),
    ({"waves": [[{"class_name": "knight", "max_hp": 1}]]}, "class_name"),
    ({"budget": 10_000}, "budget"),
    ({"roster": None}, "roster"),
    ({"roster": {"servants": [{"name": "nobody"}]}}, "nobody"),
    ({"roster": {"servants": [{"name": "waver"}] * 6}}, "6 different"),
    ({"roster": {"servants": [{"name": "waver"}] * 501}}, "at most 500"),
])
def test_deck_search_rejects_bad_input(base_url, change, message):
    code, body = call(base_url + "/api/deck-search", {"roster": _roster(), "waves": WAVES} | change)
    assert code == 422 and message in body["detail"]


def test_deck_search_takes_a_harness_roster(base_url):
    """Both formats describe the same account, so the decks are the same."""
    old = _roster()
    for s in old["servants"]:
        del s["level_scale"]
    rich = {"version": 1, "updated_at": "2026-07-01T12:00:00", "ces": old["ce_pool"], "servants": [
        {"name": s["name"], "np_level": 2, "skill_levels": [10, 8, 6], "append2": 10, "append5": 6} for s in old["servants"]]}
    url, request = base_url + "/api/deck-search", {"waves": WAVES, "budget": 2}
    code, body = call(url, request | {"roster": rich})
    assert code == 200 and body["decks"] == call(url, request | {"roster": old})[1]["decks"]
    assert body["decks"][0]["frontline"][0]["append2_level"] == 10

    rich["servants"][0]["level"] = 1
    low = web_advisor.load_account(rich)[0][0].servant
    assert low.atk < 0.25 * web_advisor.load_account(old)[0][0].servant.atk
    assert call(url, request | {"roster": rich})[0] == 200


def test_story_quests(base_url):
    code, body = call(base_url + "/api/story-quests")
    assert code == 200 and body["count"] == len(body["quests"]) == 12
    assert [q["key"] for q in body["quests"]] == [q.key for q in list_story_quests()]
    for q in body["quests"]:
        assert q.keys() == {"key", "title", "chapter", "gimmicks_summary", "recommended_classes", "disable_order_change"}
        assert q["title"] and q["chapter"] and q["gimmicks_summary"] and isinstance(q["recommended_classes"], list)
    quests = {q["key"]: q for q in body["quests"]}
    assert quests["camelot_gawain"]["recommended_classes"] == ["archer"]
    assert quests["lb1_ivan"]["disable_order_change"] and not quests["camelot_gawain"]["disable_order_change"]


def test_orchestrate_sample_account(base_url):
    request = {"quest": "camelot_gawain", "friends": ["castoria"], "win_threshold": 1.0, "n_eval": 2, "lookahead": False}
    code, body = call(base_url + "/api/orchestrate", request)
    assert code == 200 and body["decision"] == "FARM_AND_LEVEL" and body["quest"] == "camelot_gawain"
    assert body["sample_roster"] and body["n_eval"] == 2 and body["win_threshold"] == 1.0
    assert Path(body["model"]) == MODEL  # the server was started with this one
    assert 0 <= body["current_win_rate"] < 1 and 0 <= body["current_progress"] <= 1 and len(body["best_party"]) == 6
    plan = body["upgrade_plan"]
    assert plan and plan == sorted(plan, key=lambda p: (-p["delta_win_rate"], -p["delta_progress"]))
    assert all(p["servant"] and p["reason"] and p["from_level"] < p["to_level"] for p in plan)


def test_orchestrate_own_harness_roster(base_url):
    roster = {"version": 1, "updated_at": "2026-07-01T12:00:00", "ces": ["kaleidoscope_mlb", "golden_sumo", "black_grail_mlb"],
              "servants": [{"name": n, "level": 100, "np_level": 5, "skill_levels": [10, 10, 10], "append2": 10, "append5": 10}
                           for n in ("Gilgamesh", "Tristan", "castoria", "merlin", "koyan", "waver", "Euryale")]}
    request = {"quest": "camelot_gawain", "roster": roster, "win_threshold": 0.2}
    code, body = call(base_url + "/api/orchestrate", request)
    assert code == 200 and body["decision"] == "FIGHT" and not body["sample_roster"]
    assert body["win_rate"] >= 0.2 and body["avg_turns"] >= 1 and body["upgrade_plan"] == []
    assert all((m["level"], m["append2"], m["friend"]) == (100, 10, False) for m in body["best_party"])


def test_orchestrate_uses_the_model_of_the_planner_by_default(monkeypatch):
    calls = []
    monkeypatch.setattr(web_advisor, "plan_quest_attempt", lambda *args, **kw: calls.append((args, kw)) or {"decision": "FIGHT"})
    body = web_advisor.orchestrate({"quest": "lb1_ivan", "lookahead": True, "friends": [{"name": "waver", "ce": "kaleidoscope"}]})
    [(args, kw)] = calls
    assert args == (web_advisor.SAMPLE_ROSTER, "lb1_ivan", web_advisor.default_plan_model(), 0.8, 5, True, 0)
    assert kw == {"friends": [{"name": "waver", "ce": "kaleidoscope"}]} and body["model"] == args[2]


@pytest.mark.parametrize("change, message", [
    ({"quest": None}, "unknown quest"),
    ({"quest": "data/quest_shinjuku_moriarty.json"}, "unknown quest"),  # no files of the server
    ({"quest": ["camelot_gawain"]}, "unknown quest"),
    ({"roster": "roster.json"}, "must be an object"),
    ({"roster": {}}, "at least one servant"),
    ({"roster": {"servants": [{"name": "waver", "level": 200}]}}, "level must"),
    ({"roster": {"servants": [{"name": "waver"}]}}, "6 different"),
    ({"roster": {"servants": [{"name": "waver"}] * 501}}, "at most 500"),
    ({"friends": "castoria"}, "friends"),
    ({"friends": ["castoria"] * 13}, "at most 12"),
    ({"friends": ["nobody"]}, "nobody"),
    ({"win_threshold": 80}, "win_threshold"),
    ({"win_threshold": "0.8"}, "win_threshold"),
    ({"n_eval": 1000}, "n_eval"),
    ({"lookahead": "yes"}, "lookahead"),
])
def test_orchestrate_rejects_bad_input(base_url, change, message):
    code, body = call(base_url + "/api/orchestrate", {"quest": "camelot_gawain"} | change)
    assert code == 422 and message in body["detail"]


def test_trace_list_and_detail(base_url):
    code, body = call(base_url + "/api/traces")
    assert code == 200
    assert [(f["name"], f["turns"], f["bad_lines"]) for f in body["traces"]] == [("battle_01.jsonl", 2, 1)]

    code, trace = call(base_url + "/api/traces/battle_01.jsonl")
    assert code == 200 and trace["bad_lines"] == 1
    assert [turn["request"]["turn"] for turn in trace["turns"]] == [4, 5]
    first = trace["turns"][0]
    assert first["names"]["party"][0] == "Altria Pendragon"
    assert [s["raw_action"] for s in first["steps"]] == [a["raw_action"] for a in flatten_actions(first["response"])]

    for name in ("missing.jsonl", "../secret.jsonl", "..%2Fsecret.jsonl", "..%5Csecret.jsonl"):
        assert call(f"{base_url}/api/traces/{name}")[0] == 404


def test_traces_without_directory(tmp_path):
    server = create_server("127.0.0.1", 0, MODEL, tmp_path / "not_created_yet")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert call(f"http://127.0.0.1:{server.server_address[1]}/api/traces")[1]["traces"] == []
    finally:
        server.shutdown()
        server.server_close()


def test_compare_model_with_itself(traces_dir):
    res = compare_models_on_traces(traces_dir, MODEL, MODEL)
    assert res["total_turns"] == res["card_chain_turns"] == 2 and res["unreadable_lines"] == 1
    for key in ("full_plan_agreement_pct", "first_action_agreement_pct", "card_chain_agreement_pct"):
        assert res[key] == 100.0
    assert res["diffs"] == [] and res["confidence_delta"] == 0.0
    assert res["avg_latency_ms_a"] > 0 and res["avg_latency_ms_b"] > 0


@pytest.mark.skipif(not BREAK_MODEL.exists(), reason="break-bar model not exported")
def test_compare_two_models(traces_dir, capsys):
    res = compare_models_on_traces([traces_dir / "battle_01.jsonl"], MODEL, BREAK_MODEL)
    assert res["total_turns"] == 2
    assert res["full_plan_agreement_pct"] == 100.0 * (2 - len(res["diffs"])) / 2
    assert res["diffs"]  # these two models are known to disagree on the sample battle
    for d in res["diffs"]:
        i = d["first_diff_step"] - 1
        raw_a, raw_b = ([v["raw_action"] for v in d[k]] for k in ("plan_a", "plan_b"))
        assert raw_a[:i] == raw_b[:i] and raw_a[i : i + 1] != raw_b[i : i + 1]
    print_report(res)
    out = capsys.readouterr().out
    assert "Total turns evaluated     2" in out and "Different decisions" in out


def test_compare_skips_rejected_requests_and_empty_traces(tmp_path):
    trace = tmp_path / "bad.jsonl"
    trace.write_text(json.dumps({"request": {"party": []}, "response": {}}) + "\n", encoding="utf-8")
    res = compare_models_on_traces(trace, MODEL, MODEL)
    assert res["total_turns"] == 0 and len(res["skipped"]) == 1 and res["full_plan_agreement_pct"] is None
    print_report(res)
    with pytest.raises(FileNotFoundError):
        compare_models_on_traces(tmp_path / "missing.jsonl", MODEL, MODEL)
