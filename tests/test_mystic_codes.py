"""The pictures of the Mystic Codes, and which one is the best to wear."""
from harness import mystic_codes as mc


def test_the_simulator_knows_all_that_can_be_chosen():
    from simulator import MYSTIC_CODES

    assert set(mc.PRIORITY) == set(mc.KEYS.values()) == set(mc.NAMES) <= set(MYSTIC_CODES)
    assert mc.best_of(["chaldea", "atlas_50", "combat_uniform"]) == "combat_uniform" and mc.best_of(["atlas_50"]) is None
    assert mc.owned({"mystic_codes": {"chaldea": 6, "atlas_50": 1}}) == ["chaldea"] and mc.owned({}) == []


def test_every_picture_is_recognised():
    for name, sample in mc.samples().items():
        assert mc.which(sample) == name.split("+")[0]
