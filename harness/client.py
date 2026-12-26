"""HTTP client for the bridge. Every failure mode surfaces as BridgeError so callers can fall back."""
from __future__ import annotations

import http.client
import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Sequence

from .config import BridgeConfig, EnemyConfig

log = logging.getLogger("harness")

SCHEMA_VERSION = "1.0"
MAX_RESPONSE = 1_000_000


class BridgeError(RuntimeError):
    pass


@dataclass(frozen=True)
class ServantSkill:
    servant: int
    skill: int
    target: int | None


@dataclass(frozen=True)
class MasterSkill:
    skill: int
    target: int | None


@dataclass(frozen=True)
class OrderChange:
    front: int
    back: int


@dataclass(frozen=True)
class SetTarget:
    enemy: int


@dataclass(frozen=True)
class CardPick:
    kind: str  # "card" (index = hand position) or "np" (index = field slot)
    index: int


@dataclass(frozen=True)
class CardChain:
    cards: tuple[CardPick, ...]


Action = ServantSkill | MasterSkill | OrderChange | SetTarget | CardChain


def _index(obj: dict, key: str, size: int, optional: bool = False) -> int | None:
    v = obj.get(key)
    if v is None and optional:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < size:
        raise BridgeError(f"Invalid {key}={v!r} in {obj.get('type') or obj.get('kind')}")
    return v


def parse_action(a: Any) -> Action:
    if not isinstance(a, dict):
        raise BridgeError(f"Action is not an object: {a!r}")
    kind = a.get("type")
    if kind == "servant_skill":
        return ServantSkill(
            _index(a, "servant_idx", 3), _index(a, "skill_idx", 3), _index(a, "ally_target_idx", 3, optional=True)
        )
    if kind == "master_skill":
        return MasterSkill(_index(a, "skill_idx", 3), _index(a, "ally_target_idx", 3, optional=True))
    if kind == "order_change":
        return OrderChange(_index(a, "front_idx", 3), _index(a, "back_idx", 3))
    if kind == "set_target":
        return SetTarget(_index(a, "enemy_idx", 3))
    if kind == "card_chain":
        cards = a.get("cards")
        if not isinstance(cards, list) or len(cards) != 3:
            raise BridgeError("card_chain must hold exactly 3 cards")
        picks = []
        for c in cards:
            if not isinstance(c, dict) or c.get("kind") not in ("card", "np"):
                raise BridgeError(f"Invalid card in chain: {c!r}")
            is_np = c["kind"] == "np"
            picks.append(CardPick(c["kind"], _index(c, "servant_idx" if is_np else "hand_idx", 3 if is_np else 5)))
        if len(set(picks)) != 3:
            raise BridgeError("card_chain repeats a card")
        return CardChain(tuple(picks))
    raise BridgeError(f"Unknown action type: {kind!r}")


def wave_specs(waves: Sequence[Sequence[EnemyConfig]]) -> list[list[dict]]:
    """Configured waves in the format of the bridge's "remaining_waves" and "quest_waves"."""
    return [
        [
            {
                "name": e.name,
                "class_name": e.class_name,
                "max_hp": e.max_hp,
                "charge_max": e.charge_max,
                "break_bars": list(e.break_bars),
                "np_aoe": e.np_aoe,
                **({"source": e.source} if e.source else {}),
            }
            for e in wave
        ]
        for wave in waves
    ]


class BridgeClient:
    def __init__(self, cfg: BridgeConfig) -> None:
        self.cfg = cfg
        self.last_response: dict | list | None = None  # raw JSON of the last call, for the debug recorder
        # A system proxy must not intercept calls to the local server.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _call(self, path: str, body: dict | None = None, timeout: float | None = None, versioned: bool = True) -> dict:
        self.last_response = None
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            headers["X-API-Key"] = self.cfg.api_key
        req = urllib.request.Request(self.cfg.url + path, data=data, headers=headers)
        try:
            with self._opener.open(req, timeout=self.cfg.timeout_s if timeout is None else timeout) as resp:
                parsed = json.loads(resp.read(MAX_RESPONSE).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read(500).decode("utf-8", "replace")
            raise BridgeError(f"HTTP {exc.code}: {detail}") from exc
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise BridgeError(f"{type(exc).__name__}: {exc}") from exc
        self.last_response = parsed
        if not isinstance(parsed, dict):
            raise BridgeError("Response is not a JSON object")
        if versioned and parsed.get("schema_version") != SCHEMA_VERSION:
            raise BridgeError(f"Unsupported schema_version {parsed.get('schema_version')!r}")
        return parsed

    def health(self) -> dict:
        return self._call("/v1/health")

    def recommend_support(self, my_servants: list, candidates: list | None = None, use_lookahead: bool = True,
                          timeout: float = 15.0, quest_waves: list | None = None) -> dict | None:
        """Friend supports for this party, best first ("recommended", "rankings"). None if the bridge cannot tell.

        Every candidate plays whole battles, so this takes seconds and has its own timeout. Without `quest_waves`
        (see `wave_specs`) they play the server's default farming quest.
        """
        body = {"my_servants": my_servants, "use_lookahead": use_lookahead}
        if candidates:
            body["candidates"] = candidates
        if quest_waves:
            body["quest_waves"] = quest_waves
        try:
            return self._call("/v1/recommend-support", body, timeout, versioned=False)  # the answer has no version
        except BridgeError as exc:
            log.warning("The bridge did not recommend a support: %s", exc)
            return None

    def decide(self, state: dict) -> tuple[list[Action], list[str]]:
        resp = self._call("/v1/decide", state)
        if resp.get("battle_id") != state["battle_id"]:
            raise BridgeError("Response belongs to another battle")
        actions = resp.get("actions")
        if not isinstance(actions, list):
            raise BridgeError("Response has no action list")
        return [parse_action(a) for a in actions], [str(w) for w in resp.get("warnings") or []]
