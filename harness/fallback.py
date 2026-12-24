"""Local card choice used whenever the bridge is off, unreachable or unusable.

Mirrors FGA's default card priority: effective before neutral before resisted, then Buster > Arts > Quick.
"""
from __future__ import annotations

from .client import CardChain, CardPick
from .state import Hand, HandCard

_COLOR = {"B": 2, "A": 1, "Q": 0}


def _priority(c: HandCard) -> tuple:
    return (not c.stunned, c.affinity, _COLOR.get(c.card or "", -1), c.crit_pct or 0, -c.index)


def choose_cards(hand: Hand) -> CardChain:
    nps = [CardPick("np", s) for s, ready in enumerate(hand.np_ready) if ready]
    faces = [CardPick("card", c.index) for c in sorted(hand.cards, key=_priority, reverse=True)]
    return CardChain(tuple((nps + faces)[:3]))
