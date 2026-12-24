"""Build data/np_variants.json: the NPs that skills like Emiya's Circuit Connect can switch to.

    python -m simulator.fetch_np_variants <nice_servant.json> [more files]

Servant data trimmed to the strongest version of each NP does not hold them, so this needs the full Atlas Academy export
(https://api.atlasacademy.io/export/NA/nice_servant.json). A servant found in several files is taken from the first one.
Only needed when servants are added; the simulator itself never goes online.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .fetch_trigger_skills import _trim

OUT_PATH = Path(__file__).with_name("data") / "np_variants.json"


def variants(servant: dict) -> list[dict]:
    """The other NPs that the servant's latest NP belongs together with, in the order the game offers them."""
    by_id = {n["id"]: n for n in servant["noblePhantasms"]}
    if not by_id:
        return []
    own = max(by_id.values(), key=lambda n: n["priority"])
    return [by_id[i] for i in (own.get("script") or {}).get("tdTypeChangeIDs", ()) if i != own["id"] and i in by_id]


def _trim_np(data: dict) -> dict:
    out = {k: data[k] for k in ("priority", "name", "card", "npDistribution", "npGain")}
    # Unlike "svals", which _trim shortens, every Overcharge level is kept as it is
    out["functions"] = [_trim(f) | {k: f[k] for k in ("svals", "svals2", "svals3", "svals4", "svals5") if k in f}
                        for f in data["functions"]]
    return out


def main(paths: list[str]) -> None:
    table: dict[int, list[dict]] = {}
    for path in paths:
        for servant in json.loads(Path(path).read_text(encoding="utf-8")):
            if servant["collectionNo"] not in table and (found := variants(servant)):
                table[servant["collectionNo"]] = [_trim_np(n) for n in found]
    lines = ",\n".join(f'"{i}": {json.dumps(table[i], ensure_ascii=False, separators=(",", ":"))}' for i in sorted(table))
    OUT_PATH.write_text("{\n" + lines + "\n}\n", encoding="utf-8", newline="\n")
    print(f"saved NPs of {len(table)} servants -> {OUT_PATH} ({OUT_PATH.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main(sys.argv[1:])
