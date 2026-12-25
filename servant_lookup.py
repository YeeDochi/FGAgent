"""Fast servant lookup by preset key, Atlas name, collectionNo, ID, or common FGO nickname."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from simulator import SERVANT_POOL, Servant, load_preset
from simulator.servant_pool import STORY_FORMS, parse_servant

FULL_NA_DB_PATH = Path("data/atlas_servants_na.json")
FALLBACK_DB_PATH = Path("data/atlas_servants_60.json")

# Common FGO community nicknames / FGA user shorthand -> canonical Atlas NA name or preset key
ALIASES: dict[str, str] = {
    "artoria": "artoria",
    "saber": "artoria",
    "seiba": "artoria",
    "castoria": "altria_caster",
    "altria caster": "altria_caster",
    "artoria caster": "altria_caster",
    "waver": "zhuge_liang",
    "zhuge liang": "zhuge_liang",
    "el-melloi ii": "zhuge_liang",
    "herc": "heracles",
    "cu": "cu_chulainn",
    "jalter": "jeanne_alter",
    "jeanne alter": "jeanne_alter",
    "ushi": "ushiwakamaru",
    "mash": "mash",
    "mashu": "mash",
    "koyan": "Koyanskaya of Light",
    "koyanskaya": "Koyanskaya of Light",
    "koyan light": "Koyanskaya of Light",
    "koyan dark": "Koyanskaya of Dark",
    "oberon": "Oberon",
    "vortigern": "Oberon",
    "merlin": "Merlin",
    "lady avalon": "Lady Avalon",
    "proto merlin": "Lady Avalon",
    "skadi": "Scáthach-Skadi",
    "caster skadi": "Scáthach-Skadi",
    "summer skadi": "Scáthach-Skadi (Ruler)",
    "ruler skadi": "Scáthach-Skadi (Ruler)",
    "morgan": "Morgan",
    "gil": "Gilgamesh",
    "arash": "Arash",
    "spishtar": "Space Ishtar",
    "junao": "Arjuna (Alter)",
    "arjuna alter": "Arjuna (Alter)",
    "godjuna": "Arjuna (Alter)",
    "melusine": "Mélusine",
    "arcueid": "Archetype: Earth",
    "arc": "Archetype: Earth",
    "arcueid brunestud": "Archetype: Earth",
    "kama": "Kama",
    "muramasa": "Senji Muramasa",
    "tamamo": "Tamamo-no-Mae",
    "reines": "Sima Yi (Reines)",
    "nero bride": "Nero Claudius (Bride)",
    "chen gong": "Chen Gong",
    "gong": "Chen Gong",
    "habbycat": "Habetrot",
    "habetrot": "Habetrot",
    "xu fu": "Xu Fu",
    "xufu": "Xu Fu",
    "tez": "Tezcatlipoca",
    "kuku": "Kukulcan",
    "aesc": "Aesc the Rain Witch",
    "tonelico": "Aesc the Rain Witch",
    "summer ibuki": "Ibuki-Douji (Berserker)",
    "ibuki": "Ibuki-Douji",
}

# The same for STORY_FORMS. Apart from the others, because rosters (deck_builder.load_roster) only know final forms.
STORY_ALIASES: dict[str, str] = {
    "mash_base": "mash_base",
    "mash_part1": "mash_base",
    "part1_mash": "mash_base",
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


class ServantIndex:
    """Lazy-loaded index over the full trimmed Atlas Academy NA servant database."""

    def __init__(self) -> None:
        self._loaded = False
        self._records: list[dict[str, Any]] = []
        self._by_name: dict[str, dict[str, Any]] = {}
        self._by_norm: dict[str, dict[str, Any]] = {}
        self._by_col: dict[int, dict[str, Any]] = {}
        self._by_id: dict[int, dict[str, Any]] = {}

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        path = FULL_NA_DB_PATH if FULL_NA_DB_PATH.exists() else FALLBACK_DB_PATH
        if not path.exists():
            return
        self._records = json.loads(path.read_text(encoding="utf-8"))
        for rec in self._records:
            name = rec.get("name", "")
            low = name.lower()
            if low not in self._by_name:
                self._by_name[low] = rec
            n = _norm(name)
            if n and n not in self._by_norm:
                self._by_norm[n] = rec
            if "collectionNo" in rec:
                self._by_col[int(rec["collectionNo"])] = rec
            if "id" in rec:
                self._by_id[int(rec["id"])] = rec

    @property
    def count(self) -> int:
        self._ensure_loaded()
        return len(self._records)

    def resolve(self, spec: str | int, np_level: int = 1, **growth: Any) -> Servant:
        """Resolve a servant from preset key, nickname, collectionNo, Atlas ID, or English name.

        `growth`: what else parse_servant takes, such as skill_levels.
        """
        np_level = max(1, min(5, int(np_level)))
        if isinstance(spec, int):
            self._ensure_loaded()
            rec = self._by_col.get(spec) or self._by_id.get(spec)
            if rec is not None:
                return parse_servant(rec, np_level=np_level, **growth)
            raise ValueError(f"Unknown servant id/collectionNo: {spec}")

        key = spec.strip()
        if not key:
            raise ValueError("Empty servant specification")

        # 1. Numeric string -> collectionNo or id
        if key.isdigit():
            return self.resolve(int(key), np_level=np_level, **growth)

        # 2. Direct preset key
        if key in SERVANT_POOL:
            return load_preset(key, np_level=np_level, **growth)

        # 3. Alias table
        low = key.lower()
        if low in STORY_ALIASES:
            return load_preset(STORY_ALIASES[low], np_level=np_level, **growth)
        if low in ALIASES:
            mapped = ALIASES[low]
            if mapped in SERVANT_POOL:
                return load_preset(mapped, np_level=np_level, **growth)
            low = mapped.lower()

        # 4. Full Atlas DB exact / normalized lookup
        self._ensure_loaded()
        rec = self._by_name.get(low) or self._by_norm.get(_norm(low))
        if rec is not None:
            return parse_servant(rec, np_level=np_level, **growth)

        raise ValueError(
            f"Unknown servant '{spec}'. Use a preset key ({sorted([*SERVANT_POOL, *STORY_FORMS])}), "
            f"collectionNo, nickname, or Atlas Academy NA name."
        )

    def search(self, query: str = "", limit: int = 15) -> list[dict[str, Any]]:
        self._ensure_loaded()
        q = query.strip().lower()
        qn = _norm(q)
        matches = []
        for rec in self._records:
            name = rec.get("name", "")
            col = rec.get("collectionNo", 0)
            if (
                not q
                or q in name.lower()
                or (qn and qn in _norm(name))
                or (q.isdigit() and int(q) == col)
            ):
                matches.append(
                    {
                        "collection_no": col,
                        "id": rec.get("id", 0),
                        "name": name,
                        "class_name": rec.get("className", ""),
                        "rarity": rec.get("rarity", 0),
                    }
                )
                if len(matches) >= limit:
                    break
        return matches


SERVANT_INDEX = ServantIndex()


def find_servant(spec: str | int, np_level: int = 1, **growth: Any) -> Servant:
    return SERVANT_INDEX.resolve(spec, np_level=np_level, **growth)
