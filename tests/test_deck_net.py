import math

import numpy as np
import pytest
import torch

from sheba import deck_builder as db
from sheba import deck_net as dn
from env.fgo_sim_env import get_servant_pool
from sheba.servant_lookup import find_servant
from simulator import CRAFT_ESSENCES, Enemy, load_quest
from simulator.quests import load_quest_rules

HAS_POLICY = any((dn.ROOT / "models").glob("fgo_sim_ppo_v*_best.onnx"))
needs_policy = pytest.mark.skipif(not HAS_POLICY, reason="no ONNX battle model")
INDEX = {name: i for i, name in enumerate(dn.FEATURE_NAMES)}
NO_CES = [None] * 6


def _enemy(class_name, hp=100_000, **kwargs):
    return Enemy(name=class_name, class_name=class_name, max_hp=hp, atk=9000, **kwargs)


def _waves(class_name="lancer"):
    return [[_enemy(class_name, 40_000) for _ in range(3)], [_enemy(class_name, 200_000, np_aoe=True)]]


def _party(*names):
    return [find_servant(n) for n in names]


def _get(features, name):
    return float(features[INDEX[name]])


@pytest.fixture(scope="module")
def party():
    return _party("arcueid", "koyan", "waver", "castoria", "arash", "mash")


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    """(dataset, checkpoint, report) of the smallest run that makes sense."""
    folder = tmp_path_factory.mktemp("deck_net")
    data = dn.collect_deck_dataset(16, "atlas_na_train", seed=3, out_path=folder / "decks.npz", n_eval=1, decks_per_quest=4)
    report = dn.train_deck_net(data, folder / "net.pt", epochs=5, verbose=False)
    return data, folder / "net.pt", report


# --- Encoder ----------------------------------------------------------------------------------------------------

def test_encoding_has_a_fixed_shape_and_is_finite(party):
    assert len(set(dn.FEATURE_NAMES)) == dn.INPUT_DIM
    quests = [_waves(), *(load_quest(q) for q in ("camelot_gawain", "lb6_cernunnos")), [[_enemy("ruler")]] * 5]
    for waves in quests:
        for deck, ces in ((party, NO_CES), (party, list(CRAFT_ESSENCES)[:6]), (party[:1], [None])):
            x = dn.encode_deck_quest(deck, ces, waves, ("fieldSunlight",))
            assert x.shape == (dn.INPUT_DIM,) and x.dtype == np.float32
            assert np.isfinite(x).all() and np.abs(x).max() < 20
    assert _get(x, "slot0.present") == 1 and _get(x, "slot1.present") == 0


def test_every_servant_can_be_encoded():
    pool = get_servant_pool("atlas_na_all")
    decks = [((pool + pool[:5])[i:i + 6], NO_CES) for i in range(0, len(pool), 6)]
    x = dn.DeckEncoder(load_quest("camelot_gawain"), ("fieldSunlight",)).encode(decks)
    assert np.isfinite(x).all() and np.abs(x).max() < 20


def test_a_batch_gives_the_same_as_single_decks(party):
    decks = [(party, NO_CES), (party[::-1], list(CRAFT_ESSENCES)[:6]), (party[:4], NO_CES[:4])]
    batch = dn.DeckEncoder(_waves()).encode(decks)
    np.testing.assert_array_equal(batch, [dn.encode_deck_quest(*deck, _waves()) for deck in decks])


def test_quest_features():
    waves = [[_enemy("saber", 30_000), _enemy("ruler", 10_000)], [_enemy("saber", 20_000, break_bars=(40_000,))]]
    x = dn.encode_deck_quest(_party("mash"), [None], waves, ("fieldCity",))
    assert _get(x, "quest.class_saber") == pytest.approx(0.9) and _get(x, "quest.class_ruler") == pytest.approx(0.1)
    assert _get(x, "quest.waves") == pytest.approx(2 / 3) and _get(x, "quest.break_bars") == pytest.approx(1 / 3)
    assert _get(x, "quest.wave1_enemies") == pytest.approx(2 / 3) and _get(x, "quest.wave2_enemies") == pytest.approx(1 / 3)
    assert _get(x, "quest.boss_hp") == pytest.approx(math.log10(60_000) / 6) and _get(x, "quest.crowd_hp") == pytest.approx(0.4)
    assert _get(x, "quest.field_fieldCity") == 1 and _get(x, "quest.field_fieldSunlight") == 0


def test_class_advantage_shows(party):
    archer = next(s for s in get_servant_pool("atlas_na_all") if s.class_name == "archer" and s.noble_phantasm.damage_mult > 0)
    deck = [archer, *_party("waver", "castoria")]
    good, bad = (dn.encode_deck_quest(deck, [None] * 3, _waves(c)) for c in ("saber", "lancer"))
    assert _get(good, "slot0.class_advantage") == 1.0 and _get(bad, "slot0.class_advantage") == 0.25  # 2.0 and 0.5, halved
    assert _get(good, "slot0.class_risk") < _get(bad, "slot0.class_risk")
    assert _get(good, "team.class_coverage") == 1 and _get(bad, "team.class_coverage") == 0
    assert _get(good, "slot0.np_share") > _get(bad, "slot0.np_share")


def test_ces_and_append_2_fill_the_gauge(party):
    plain = dn.encode_deck_quest(party, NO_CES, _waves())
    kaleido = dn.encode_deck_quest(party, ["kaleidoscope_mlb", *NO_CES[1:]], _waves())
    assert _get(plain, "slot0.start_np") == 0 and _get(kaleido, "slot0.start_np") == 1
    assert _get(kaleido, "slot0.np_ready") == 1 and _get(kaleido, "slot0.atk") > _get(plain, "slot0.atk")
    assert _get(kaleido, "slot1.start_np") == 0 and _get(kaleido, "team.start_np") == 1
    grown = db.load_roster({"servants": [{"name": "arcueid", "append2_level": 10}]})[0][0].servant
    assert _get(dn.encode_deck_quest([grown], [None], _waves()), "slot0.start_np") == pytest.approx(0.2)
    grail = dn.encode_deck_quest(party, ["black_grail_mlb", *NO_CES[1:]], _waves())
    assert _get(grail, "slot0.ce_np_dmg") == pytest.approx(0.8) and _get(grail, "slot0.np_share") > _get(plain, "slot0.np_share")


def test_support_buffs_only_count_for_the_right_color():
    buster = next(s for s in get_servant_pool("atlas_na_all")
                  if s.noble_phantasm.card_type.value == "B" and s.noble_phantasm.is_aoe and s.class_name == "archer")
    waves = [[_enemy("saber", 900_000) for _ in range(3)]]
    # Koyanskaya gives Buster, Castoria gives Arts; both charge the party
    match, clash = (dn.encode_deck_quest([buster, *_party(name)], [None] * 2, waves) for name in ("koyan", "castoria"))
    assert _get(match, "team.buster_synergy") > 0.3 and _get(clash, "team.buster_synergy") == 0
    assert _get(match, "slot0.np_share") == _get(clash, "slot0.np_share")  # without help they are the same
    assert _get(match, "slot0.np_share_with_help") > _get(match, "slot0.np_share")
    assert _get(clash, "team.battery") >= 0.5  # 30% for all and 20% for one
    fitting, other = (dn.encode_deck_quest([buster], [ce], waves) for ce in ("first_sunrise", "ocean_flyer"))
    assert _get(fitting, "slot0.ce_color") == pytest.approx(0.2) and _get(other, "slot0.ce_color") == 0


def test_long_battles_count_cooldowns_and_survival():
    koyan = db.load_roster({"servants": [{"name": "koyan", "skill_levels": lv} for lv in ([10] * 3, [1] * 3)]})[0]
    raised, fresh = (dn.encode_deck_quest([r.servant], [None], _waves()) for r in koyan)
    assert _get(raised, "slot0.cooldowns") < _get(fresh, "slot0.cooldowns")  # 2 turns less at level 10
    assert _get(raised, "slot0.np_rate") > _get(fresh, "slot0.np_rate") > 0
    weak, strong = ([[Enemy(name="", class_name="shielder", max_hp=300_000, atk=atk, max_actions=3)]] for atk in (4000, 16_000))
    easy, hard = (dn.encode_deck_quest(_party("mash", "waver", "arash"), [None] * 3, w) for w in (weak, strong))
    assert _get(easy, "team.endurance") > _get(hard, "team.endurance") and _get(easy, "team.margin") > _get(hard, "team.margin")
    assert _get(easy, "team.turns_needed") == _get(hard, "team.turns_needed")


def test_the_reserve_does_not_help_the_front_line(party):
    front = dn.encode_deck_quest(party, NO_CES, _waves())
    back = dn.encode_deck_quest([party[0], *party[3:], *party[1:3]], NO_CES, _waves())
    assert _get(back, "team.battery") < _get(front, "team.battery")
    assert _get(back, "team.battery_reserve") > _get(front, "team.battery_reserve")


def test_locked_skills_do_not_count():
    koyan, *others = _party("koyan", "waver", "arash")
    locked = db._without_skills(koyan, [1, 2, 3])
    x, plain, by_hand = (dn.encode_deck_quest([s, *others], [None] * 3, _waves()) for s in (locked, koyan, db.rated(locked)))
    np.testing.assert_array_equal(x, by_hand)  # the harness goes through `rated` itself, which must not change anything
    assert _get(x, "slot0.party_charge") == 0 < _get(plain, "slot0.party_charge")
    assert _get(x, "team.battery") < _get(plain, "team.battery")
    assert _get(x, "slot0.atk") == _get(plain, "slot0.atk")


def test_encoder_rejects_mistakes(party):
    with pytest.raises(ValueError, match="one CE"):
        dn.encode_deck_quest(party, [None], _waves())
    with pytest.raises(ValueError, match="excalibur"):
        dn.encode_deck_quest(party, ["excalibur", *NO_CES[1:]], _waves())
    with pytest.raises(ValueError, match="wave"):
        dn.encode_deck_quest(party, NO_CES, [])


# --- Network ----------------------------------------------------------------------------------------------------

def test_network_size_and_output():
    net = dn.DeckSynergyNet().eval()
    assert net.num_parameters == (dn.INPUT_DIM + 1) * 192 + 193 * 128 + 129 * 2
    out = net(torch.randn(7, dn.INPUT_DIM))
    assert out.shape == (7, 2) and ((out >= 0) & (out <= 1)).all()


def test_features_that_never_changed_in_training_are_ignored():
    x = torch.randn(20, dn.INPUT_DIM)
    x[:, 5] = 0.3
    net = dn.DeckSynergyNet().eval()
    net.fit_scale(x)
    changed = x.clone()
    changed[:, 5] = 9
    assert torch.equal(net(x), net(changed))


def test_shuffling_slots_is_the_same_as_encoding_another_order(party):
    x = torch.from_numpy(dn.encode_deck_quest(party, list(CRAFT_ESSENCES)[:6], _waves())).repeat(400, 1)
    mixed = dn._shuffle_slots(x, torch.Generator().manual_seed(0))
    start, end = dn.QUEST_DIM, dn.QUEST_DIM + 6 * dn.SLOT_DIM
    assert torch.equal(mixed[:, :start], x[:, :start]) and torch.equal(mixed[:, end:], x[:, end:])
    assert len(mixed.unique(dim=0)) == 36  # 3! orders of the front line x 3! of the reserve, which never mix
    order = (2, 0, 1, 3, 5, 4)
    again = torch.from_numpy(dn.encode_deck_quest([party[i] for i in order], [list(CRAFT_ESSENCES)[i] for i in order], _waves()))
    assert any(torch.allclose(row, again, atol=1e-5) for row in mixed)


def test_ranking_metrics():
    group = np.array([0, 0, 0, 1, 1])
    actual = np.array([1.0, 2.0, 3.0, 50.0, 40.0])
    assert dn.pairwise_accuracy(actual, actual, group) == 1 and dn.pairwise_accuracy(-actual, actual, group) == 0
    # Between quests it says nothing: the last two are wrong, however high they are
    assert dn.pairwise_accuracy(np.array([1, 2, 3, 40, 50]), actual, group) == pytest.approx(3 / 4)
    assert dn.pairwise_accuracy(np.zeros(5), actual, group) == 0.5
    assert math.isnan(dn.pairwise_accuracy(actual, np.ones(5), group))
    assert dn.spearman(np.array([1, 2, 2, 9]), np.array([10, 20, 20, 21])) == pytest.approx(1)
    assert dn.spearman(np.arange(5), -np.arange(5)) == pytest.approx(-1) and math.isnan(dn.spearman(np.ones(3), np.arange(3)))


def test_onnx_export_agrees_with_pytorch(tmp_path):
    ort = pytest.importorskip("onnxruntime")
    pytest.importorskip("onnx")
    net = dn.DeckSynergyNet().eval()
    x = torch.rand(9, dn.INPUT_DIM)
    net.fit_scale(x)
    dn.export_deck_net_onnx(net, tmp_path / "net.onnx")
    session = ort.InferenceSession(str(tmp_path / "net.onnx"), providers=["CPUExecutionProvider"])
    out = session.run(["win_and_strength"], {"features": x.numpy()})[0]
    np.testing.assert_allclose(out, net(x).detach().numpy(), atol=1e-5)


def test_calibration_corrects_the_chances_and_keeps_the_order(tmp_path):
    ort = pytest.importorskip("onnxruntime")
    pytest.importorskip("onnx")
    torch.manual_seed(0)
    net, x = dn.DeckSynergyNet().eval(), torch.randn(4000, dn.INPUT_DIM)
    truth = torch.sigmoid(net.logits(x) * 6 + torch.tensor([-1.5, 0.5])).detach()
    actual = torch.bernoulli(truth)
    before = net(x).detach().numpy()
    factor, shift = dn.fit_calibration(net, x[:3000], actual[:3000], torch.ones(3000))
    net.rescale_logits(factor, shift)
    after = net(x).detach().numpy()
    assert (factor > 0).all() and np.abs(after - truth.numpy()).mean() < 0.05 < np.abs(before - truth.numpy()).mean()
    for i in range(2):
        assert dn.spearman(before[3000:, i], after[3000:, i]) > 0.9999
        assert dn.calibration_error(after[3000:, i], actual[3000:, i].numpy()) < 0.06

    dn.export_deck_net_onnx(net, tmp_path / "net.onnx")
    assert [p.name for p in tmp_path.iterdir()] == ["net.onnx"]  # no weights in a second file
    session = ort.InferenceSession(str(tmp_path / "net.onnx"), providers=["CPUExecutionProvider"])
    [given], [made] = session.get_inputs(), session.get_outputs()
    assert (given.name, given.type, given.shape[1]) == ("features", "tensor(float)", 445) and made.name == "win_and_strength"
    out = session.run(None, {"features": x.numpy()})[0]
    assert out.shape == (4000, 2) and np.abs(out - after).max() < 1e-5
    np.testing.assert_allclose(dn.load_rater(tmp_path / "net.onnx")(x[:50].numpy()), after[:50], atol=1e-5)


def test_calibration_survives_decks_that_all_won():
    net, x = dn.DeckSynergyNet(), torch.randn(20, dn.INPUT_DIM)
    factor, shift = dn.fit_calibration(net, x, torch.ones(20, 2), torch.ones(20))
    assert torch.isfinite(factor).all() and torch.isfinite(shift).all() and (factor > 0).all()


def test_calibration_error():
    predicted = np.array([0.95, 0.95, 0.15, 0.15])
    assert dn.calibration_error(predicted, np.array([1, 0, 0, 0])) == pytest.approx((0.45 * 2 + 0.15 * 2) / 4)
    assert dn.calibration_error(np.array([0.0, 1.0]), np.array([0, 1])) == 0


# --- Decks and data ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["preset", *dn._POOLS])
def test_pools_are_those_of_the_battle_model(mode):
    names = [(d["name"], d["className"]) for d in dn._pool_records(mode)]
    assert names == [(s.name, s.class_name) for s in get_servant_pool(mode)]


def test_proposed_decks_are_legal_and_different():
    rng = np.random.default_rng(1)
    box = dn.sample_box(12, "atlas_na_train", rng)
    ces = ["golden_sumo", "golden_sumo", "kaleidoscope_mlb", "prisma_cosmos_mlb"]
    owned = {r.key: r.servant for r in box}
    decks = dn.propose_decks(box, ces, _waves(), 60, rng)
    assert len(decks) == 60 == len({(tuple(p.deck.keys), tuple(p.deck.ce_keys)) for p in decks})
    for p in decks:
        assert p.friend_slot is None and len(set(p.deck.keys)) == 6
        assert all(owned[key] is s for key, s in zip(p.deck.keys, p.deck.party, strict=True))
        assert all(p.deck.ce_keys.count(ce) <= ces.count(ce) for ce in set(ces))

    friend = (find_servant("koyan"), "black_grail_mlb")
    for p in dn.propose_decks(box, ces, _waves(), 30, rng, [friend]):
        assert p.friend_slot in (0, 1, 2) and (p.deck.party[p.friend_slot], p.deck.ce_keys[p.friend_slot]) == friend
        assert sum(key in owned for key in p.deck.keys) == 5


def test_proposals_end_when_a_small_roster_has_no_more_decks():
    box = dn.sample_box(6, "atlas_na_train", np.random.default_rng(0))
    assert 1 <= len(dn.propose_decks(box, [], _waves(), 2000, np.random.default_rng(0))) <= 720
    with pytest.raises(ValueError, match="at least 6"):
        dn.propose_decks(box[:5], [], _waves(), 5, np.random.default_rng(0))


def test_random_quests_are_of_all_kinds():
    rng = np.random.default_rng(0)
    quests = [dn.sample_quest(rng) for _ in range(80)]
    assert {kind for kind, _, _ in quests} == {"farming", "boss", "story"}
    assert all(waves and all(1 <= len(w) <= 3 and all(e.max_hp > 0 for e in w) for w in waves) for _, waves, _ in quests)
    assert any(rules["field_traits"] for kind, _, rules in quests if kind != "story")


def test_accounts_and_friends_look_like_real_ones():
    rng = np.random.default_rng(0)
    locked = {}
    for level in (12, 85):
        boxes = [dn.sample_account(level, "atlas_na_train", rng) for _ in range(12)]
        servants = [r.servant for box, _, _ in boxes for r in box]
        assert all(len({r.key for r in box}) == len(box) >= 8 for box, _, _ in boxes)
        locked[level] = np.mean([sk.min_stars >= db.NEVER_STARS for s in servants for sk in s.skills])
        for s in servants:  # skill 3 comes last, skill 1 is always there
            closed = [sk.min_stars >= db.NEVER_STARS for sk in s.skills[:3]]
            assert not closed[0] and closed[2] >= closed[1]
    assert locked[12] > 0.5 > locked[85]
    friends = [f for _ in range(10) for f in dn.sample_friends("atlas_na_train", rng)]
    assert len(friends) == 70 and np.mean([ce is None for _, ce in friends]) > 0.6
    assert min(s.atk for s, _ in friends) > 5000


@pytest.mark.parametrize("part", ["part1", "part2"])
def test_carry_battles(part):
    battles = {b["key"]: b for b in dn._main_story_battles()}
    if not battles:
        pytest.skip("no story database")
    share = np.mean([dn.is_held_out(b) for b in battles.values()])
    assert 0.1 < share < 0.3
    scene = dn._carry_scene(np.random.default_rng(1), "atlas_na_train", part, False, 10)
    assert scene.kind == f"carry_{part}" and scene.waves and len(scene.others) == 10
    assert len(scene.decks) >= 7
    for p in scene.decks:
        assert p.friend_slot == 2 and p.deck.keys[2].startswith("friend:") and len(p.deck.party) == len(p.deck.ce_keys) <= 6
        own = [key for key in p.deck.keys if not key.startswith("friend:")]
        assert len(set(own)) == len(own) == len(p.deck.party) - 1


# --- End to end -------------------------------------------------------------------------------------------------

@needs_policy
def test_dataset_and_training(trained):
    data, checkpoint, report = trained
    with np.load(data) as saved:
        assert saved["features"].shape == (16, dn.INPUT_DIM)
        assert np.bincount(saved["group"]).tolist() == [4, 4, 4, 4]
        assert ((saved["win_rate"] >= 0) & (saved["win_rate"] <= 1)).all()
        assert (np.isnan(saved["avg_turns"]) == (saved["win_rate"] == 0)).all()
        assert ((saved["score"] >= 0) & (saved["score"] <= dn.MAX_SCORE)).all()
    assert report["train_decks"] == 12 and report["val_decks"] == 4  # a whole quest
    assert len(report["train_loss"]) == 5 and report["train_loss"][-1] < report["train_loss"][0]
    assert math.isfinite(report["val_mse_win"]) and math.isfinite(report["val_mse_strength"])


@needs_policy
def test_carry_dataset_calibration_and_comparison(tmp_path):
    if not dn._main_story_battles():
        pytest.skip("no story database")
    kwargs = dict(seed=5, n_eval=1, decks_per_quest=3, carry_prob=0.8)
    plain = dn.collect_deck_dataset(12, out_path=tmp_path / "a.npz", **kwargs)
    report = dn.train_deck_net([plain, plain], tmp_path / "net.pt", epochs=2, calib_fraction=0.25, verbose=False)
    assert report["calibration"]["decks"] == 6 and report["val_decks"] == 6 and report["train_decks"] == 12
    assert all(f > 0 for f in report["calibration"]["factor"])
    with pytest.raises(ValueError, match="too few"):
        dn.train_deck_net(plain, tmp_path / "no.pt", calib_fraction=0.8, verbose=False)

    # The favourite of a model is among the decks played, and processes do not change what is played
    one, two = (dn.collect_deck_dataset(12, out_path=tmp_path / f"{n}.npz", picks_of=[tmp_path / "net.pt"], workers=n, **kwargs)
                for n in (1, 2))
    with np.load(one) as a, np.load(two) as b:
        assert {"carry_part1", "carry_part2", "carry_part1.5"} & set(a["kind"])
        for key in ("features", "win_rate", "score", "group"):
            np.testing.assert_array_equal(a[key], b[key])

    numbers = dn.compare_nets([tmp_path / "net.pt"], accounts=2, decks=2, n_eval=1, verbose=False)
    assert set(numbers) == {"part1", "part2", "overall"}
    [overall] = numbers["overall"].values()
    assert overall["picks"] == 4 and overall["decks"] == 8 and 0 <= overall["picked_predicted"] <= 1


@needs_policy
def test_checkpoint_survives_reloading(trained, tmp_path, monkeypatch):
    data, checkpoint, _ = trained
    with np.load(data) as saved:
        x = saved["features"]
    net = dn.load_deck_net(checkpoint)
    dn.save_deck_net(net, tmp_path / "copy.pt")
    for a, b in zip(net.predict(x), dn.load_deck_net(tmp_path / "copy.pt").predict(x), strict=True):
        np.testing.assert_array_equal(a, b)
    dn.train_deck_net(data, tmp_path / "again.pt", epochs=5, verbose=False)
    np.testing.assert_array_equal(net.predict(x)[1], dn.load_deck_net(tmp_path / "again.pt").predict(x)[1])

    with pytest.raises(FileNotFoundError, match="train"):
        dn.load_deck_net(tmp_path / "missing.pt")
    monkeypatch.setattr(dn, "FEATURE_NAMES", dn.FEATURE_NAMES[::-1])
    with pytest.raises(ValueError, match="other deck features"):
        dn.load_deck_net(checkpoint)
    with pytest.raises(ValueError, match="other deck features"):
        dn.train_deck_net(data, tmp_path / "no.pt", verbose=False)


@needs_policy
def test_select_best_deck_from_a_random_box(trained):
    rng = np.random.default_rng(5)
    box = [r.servant for r in dn.sample_box(12, "atlas_na_unseen", rng)]
    ces = [str(ce) for ce in rng.choice(list(CRAFT_ESSENCES), size=8)]
    waves, rules = load_quest("camelot_gawain"), load_quest_rules("camelot_gawain")
    result = dn.select_best_deck_with_net(box, ces, waves, trained[1], pool_samples=40, top_k=3, n_eval=1, **rules)

    assert len(result["party"]) == len(result["ces"]) == 6 and len(set(result["keys"])) == 6
    assert all(any(s is own for own in box) for s in result["party"]) and result["friend_slot"] is None
    assert all(ce is None or result["ces"].count(ce) <= ces.count(ce) for ce in result["ces"])
    assert result["decks_rated"] == 40 and result["battles"] == 3 == len(result["candidates"])
    actual = [c["actual"]["score"] for c in result["candidates"]]
    assert result["actual"]["score"] == max(actual) and actual == sorted(actual, reverse=True)
    assert 0 <= result["predicted"]["win_rate"] <= 1 and 0 <= result["predicted"]["score"] <= dn.MAX_SCORE
    # The reported numbers are those of the reported deck
    again = db.evaluate_deck(db.DeckCandidate(result["party"], result["ces"]), waves, dn.PolicyRunner(dn.default_policy()), 1, 0, **rules)
    assert again.score == result["actual"]["score"]


@needs_policy
def test_only_the_best_rated_decks_are_played(trained, monkeypatch):
    rng = np.random.default_rng(2)
    box, played = dn.sample_box(12, "atlas_na_train", rng), []
    rated = {}
    predict, evaluate = dn.DeckSynergyNet.predict, db.evaluate_deck
    monkeypatch.setattr(dn.DeckSynergyNet, "predict", lambda net, x: rated.setdefault("scores", predict(net, x)))
    monkeypatch.setattr(db, "evaluate_deck", lambda deck, *a, **k: played.append(deck) or evaluate(deck, *a, **k))
    result = dn.select_best_deck_with_net(box, [], [[_enemy("saber", 30_000)]], trained[1], pool_samples=30, top_k=4, n_eval=1)
    assert len(played) == 4
    guesses = sorted((c["predicted"]["score"] for c in result["candidates"]), reverse=True)
    np.testing.assert_allclose(guesses, np.sort(rated["scores"][1])[::-1][:4])


@needs_policy
def test_cli_trains_and_recommends(tmp_path, capsys):
    net, onnx = tmp_path / "net.pt", tmp_path / "net.onnx"
    pytest.importorskip("onnx")
    dn.main(["train", "--samples", "8", "--epochs", "2", "--n-eval", "1", "--save", str(net), "--onnx", str(onnx),
             "--dataset-out", str(tmp_path / "decks.npz")])
    assert f"{dn.DeckSynergyNet().num_parameters:,}" in capsys.readouterr().out and onnx.exists()
    dn.main(["recommend", "--quest", "camelot_gawain", "--model", str(net), "--pool-size", "12", "--samples", "20",
             "--top-k", "1", "--n-eval", "1"])
    out = capsys.readouterr().out
    assert "[추천 덱]" in out and out.count("전열") == 3 == out.count("후열") and "[프렌드]" in out
    with pytest.raises(SystemExit, match="missing.pt"):
        dn.main(["recommend", "--model", str(tmp_path / "missing.pt")])
