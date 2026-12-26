"""Formation and battle as one task: every battle starts with a party put together from whatever happens to be available.

The whole servant pool is there to choose from, but each battle hides most of it at random ("dropout"): what is left is the
player's own box, of any size, with uneven NP levels and growth, some craft essences, and the supports that others happen
to offer, who come with the levels and the craft essence their owner gave them. The mystic code changes as well.

Parties are of mixed quality on purpose. Half are picked by DeckNet, the rest by rules of thumb or by chance, so that the
policy and its critic see good and bad parties for the same quest.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np

from sheba import deck_builder as db
from sheba import deck_net as dn
from env.fgo_sim_env import FGOSimEnv
from simulator import CRAFT_ESSENCES, Servant
from simulator.servant_pool import parse_servant

CES = tuple(CRAFT_ESSENCES)
BOX_SIZES = 8, 80
MAX_OFFERS = 12
NO_SUPPORT_PROB = 0.1
NET_PROB, RULE_PROB = 0.5, 0.2  # who picks the party; otherwise chance does
CANDIDATES = 32  # parties DeckNet chooses from
GROWN_COPIES = 3  # differently raised copies of every servant to draw boxes from


def sample_offer(pool_mode: str, rng: np.random.Generator) -> tuple[Servant, str | None]:
    """A support as somebody shares it: often a well-known one, mostly well raised, with a CE that may not suit."""
    ce = str(rng.choice(CES))
    np_level, append2 = int(rng.choice([1, 2, 3, 5], p=[0.4, 0.2, 0.1, 0.3])), int(rng.choice([0, 10]))
    if rng.random() < 0.5:
        return db._support_member({"name": str(rng.choice(db.META_SUPPORTS)), "ce": ce, "np_level": np_level,
                                   "append2": append2}, "offer")
    records = dn._pool_records(pool_mode)
    return parse_servant(records[int(rng.integers(len(records)))], np_level=np_level, append2_level=append2,
                         fou_atk=1000, fou_hp=1000), ce


@lru_cache(maxsize=2)
def _available(pool_mode: str, seed: int) -> tuple[list[db.RosterEntry], list[tuple[Servant, str | None]]]:
    """Raised servants and offered supports to draw from. Raising is slow and takes memory, so the envs of a process share them."""
    rng = np.random.default_rng(seed)
    grown = [r for _ in range(GROWN_COPIES) for r in dn.sample_box(10**6, pool_mode, rng)]
    return grown, [sample_offer(pool_mode, rng) for _ in range(300)]


class DraftEnv(FGOSimEnv):
    """FGOSimEnv whose parties are formed for the quest. `ce_prob`, `append_prob` and `meta_prob` have no effect.

    `box_seed` decides how the servants are raised; a battle depends on it and on the seed of reset.
    """

    def __init__(self, *, pool_mode: str = "atlas_na_train", box_seed: int = 0, **kwargs: Any) -> None:
        super().__init__(pool_mode=pool_mode, **kwargs)
        self.pool = pool_mode, box_seed
        self.net = dn.load_deck_net(dn.DEFAULT_NET)
        self._story: Any = None
        self._waves: Any = None

    def _sample_party(self) -> list[Servant]:
        rng = self.np_random
        grown, shared = _available(*self.pool)
        # The quest comes first here: the party is meant for it. FGOSimEnv.reset asks for both of them afterwards.
        self._story = super()._sample_story_quest()
        self._waves = None if self._story or self.custom_waves is not None else super()._generate_waves()
        waves = self._story.build_waves() if self._story else self._waves or self.custom_waves
        self.mystic_code_key = str(rng.choice(["combat_uniform", "chaldea", "mages_association"], p=[0.6, 0.2, 0.2]))

        size = int(np.exp(rng.uniform(*np.log(BOX_SIZES))))
        box = [grown[int(i)] for i in rng.choice(len(grown), size=size, replace=False)]
        ces = [str(c) for c in rng.choice(CES, size=int(rng.integers(4, 21)))]
        n = 0 if rng.random() < NO_SUPPORT_PROB else int(rng.integers(1, MAX_OFFERS + 1))
        offers = [shared[int(i)] for i in rng.choice(len(shared), size=n, replace=False)]

        who = rng.random()
        decks = dn.propose_decks(box, ces, waves, CANDIDATES if who < NET_PROB else 1 if who < NET_PROB + RULE_PROB else 8, rng, offers)
        if who < NET_PROB:
            field = self._story.field_traits if self._story else self.custom_field_traits or ()
            features = dn.DeckEncoder(waves, field).encode([p.pair for p in decks])
            pick = int(self.net.predict(features)[1].argmax())
        else:
            pick = int(rng.integers(len(decks)))
        return decks[pick].deck.equipped()

    def _sample_story_quest(self) -> Any:
        return self._story

    def _generate_waves(self) -> Any:
        return self._waves
