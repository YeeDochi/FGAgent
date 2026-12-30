"""Pictures of the Mystic Codes, to tell which one a Master wears and which ones there are.

    python -m harness.mystic_codes          # draw them again, from the icons of Atlas Academy

The game shows the same icon on the party screen and on that of the Master Equipment. There is one for each gender of the
Master. All that are out are kept, also those that the simulator does not know: without them, one of these could be taken
for the known one that looks the most like it.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any

import cv2
import numpy as np

from .face_cache import WORKERS, _get
from .vision import ASSETS

URL = "https://api.atlasacademy.io/export/{region}/nice_mystic_code.json"
REGIONS = "KR", "JP"  # the later ones only for what the first does not have yet
FOLDER = ASSETS / "Kr" / "mystic_codes"
# Numbers at Atlas Academy -> keys of simulator.MYSTIC_CODES
KEYS = {1: "chaldea", 20: "combat_uniform", 30: "mages_association", 40: "atlas_academy", 110: "arctic", 210: "decisive_battle",
        440: "normal_chaldea"}
OTHER = "atlas_"  # and the number, for all others
# Which one to wear, the best first, as agreed in section 47 of docs/GOAL_AND_REQUIREMENTS.md
PRIORITY = ("decisive_battle", "normal_chaldea", "combat_uniform", "arctic", "chaldea", "atlas_academy", "mages_association")
NAMES = {"decisive_battle": "결전용 칼데아 제복", "normal_chaldea": "노멀 칼데아 제복", "combat_uniform": "칼데아 전투복",
         "arctic": "극지용 칼데아 제복", "chaldea": "칼데아", "atlas_academy": "아틀라스원 제복", "mages_association": "마술협회 제복"}

SIZE = 56  # pixels of an icon on the party screen, which is 720 pixels high
MIN_ALPHA = 0.98  # the background shines through the edge
# The right one scores 0.97, and 0.80 to 0.88 with our button over a part of it. Of the others, the two white uniforms are the
# most alike with 0.77. The next one is another code by 0.2 or more
MIN_SCORE, MIN_LEAD = 0.80, 0.12


def drawn(icon: np.ndarray) -> np.ndarray:
    """An icon with its transparency as a sample in gray, where black pixels do not count."""
    small = cv2.resize(icon.astype(np.float32), (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small[..., :3], cv2.COLOR_BGR2GRAY)
    return np.where(small[..., 3] >= MIN_ALPHA * 255, np.clip(np.round(gray), 1, 255), 0).astype(np.uint8)


def name_of(number: int) -> str:
    return KEYS.get(number, f"{OTHER}{number}")


@lru_cache(maxsize=1)
def samples() -> dict[str, np.ndarray]:
    """By the names of their files: the key, a "+", and the gender"""
    return {file.stem: cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
            for file in sorted(FOLDER.glob("*.png"))}


def _score(area: np.ndarray, sample: np.ndarray) -> float:
    if area.shape[0] < sample.shape[0] or area.shape[1] < sample.shape[1]:
        return 0.0
    scores = cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED, mask=(sample > 0).astype(np.uint8))
    scores[~np.isfinite(scores)] = 0  # an area of one colour
    return float(scores.max())


def which(area: np.ndarray) -> str | None:
    """The Mystic Code in a gray picture where its icon has the SIZE. One that the simulator does not know starts with OTHER.
    None if it is not certain."""
    best: dict[str, float] = {}
    for name, sample in samples().items():
        key = name.split("+")[0]
        best[key] = max(best.get(key, 0.0), _score(area, sample))
    ranked = sorted(best, key=best.__getitem__, reverse=True)
    if len(ranked) < 2 or best[ranked[0]] < MIN_SCORE or best[ranked[0]] - best[ranked[1]] < MIN_LEAD:
        return None
    return ranked[0]


def is_known(key: str | None) -> bool:
    return key in PRIORITY


def owned(roster: Mapping[str, Any]) -> list[str]:
    """What the roster says, which is a list of keys or has the levels too. Empty if they were never read."""
    return [key for key in roster.get("mystic_codes") or () if is_known(key)]


def best_of(keys: Iterable[str]) -> str | None:
    there = set(keys)
    return next((key for key in PRIORITY if key in there), None)


def update() -> list[str]:
    """Draws the samples of all that are out. Returns their names."""
    icons: dict[str, str] = {}
    for region in REGIONS:
        for code in json.loads(_get(URL.format(region=region)) or "[]"):
            for gender, url in code["extraAssets"]["item"].items():
                icons.setdefault(f"{name_of(code['id'])}+{gender}", url)
    if not icons:
        raise OSError("Atlas Academy has no list of Mystic Codes")
    FOLDER.mkdir(parents=True, exist_ok=True)
    names = sorted(icons)
    with ThreadPoolExecutor(WORKERS) as pool:
        files = dict(zip(names, pool.map(lambda name: _get(icons[name]), names)))
    for name, data in files.items():
        if data:
            picture = drawn(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED))
            (FOLDER / f"{name}.png").write_bytes(cv2.imencode(".png", picture)[1].tobytes())
    samples.cache_clear()
    return [name for name, data in files.items() if data]


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="python -m harness.mystic_codes", description=__doc__.splitlines()[0]).parse_args(argv)
    done = update()
    print(f"{len(done)} pictures: {FOLDER}")
    if missing := [key for key in KEYS.values() if not any(name.startswith(f"{key}+") for name in done)]:
        print(f"Atlas Academy has none for {', '.join(missing)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
