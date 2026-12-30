"""The icons of all buffs, for the rows on the battle screen and the windows that list them (`BuffIconReader.kt` in the app).

    python -m harness.port_buffs        # downloads what is missing (about 5 KB each) from Atlas Academy

A file is named after what its icon can stand for, the most frequent first, and its number: "DEF_UP+DAMAGE_CUT-301.png".
The kinds are those of `BuffKind` in the app. "OTHER" is all that no model asks for. Which buffs have which icon comes from
all skills and Noble Phantasms in the data of Atlas Academy (`harness_cache/atlas/nice_servant_JP.json`).

The right icon has a score of 0.93 or more on the screen. Icons that look more alike than that nearly always mean the same.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import Counter, defaultdict
from collections.abc import Iterator

import cv2
import numpy as np

from .face_cache import DEFAULT_DIR, _get
from .port_codes import OUT

URL = "https://static.atlasacademy.io/JP/BuffIcons/bufficon_{}.png"
KINDS = {
    "upAtk": "ATK_UP", "downAtk": "ATK_DOWN", "upNpdamage": "NP_DMG_UP", "downNpdamage": "NP_DMG_DOWN",
    "upDefence": "DEF_UP", "downDefence": "DEF_DOWN",
    "upCriticaldamage": "CRIT_DMG_UP", "downCriticaldamage": "CRIT_DMG_DOWN",
    "upDamage": "POWER_UP", "upDamageIndividuality": "POWER_UP", "upDamageIndividualityActiveonly": "POWER_UP",
    "upDefencecommandall": "CARD_RES_UP", "downDefencecommandall": "CARD_RES_DOWN",
    "addDamage": "DAMAGE_PLUS", "subSelfdamage": "DAMAGE_CUT", "addSelfdamage": "DAMAGE_TAKEN_PLUS",
    "pierceDefence": "IGNORE_DEF", "pierceSubdamage": "IGNORE_DAMAGE_CUT", "upChagetd": "OVERCHARGE_UP",
    "reduceHp": "HP_DRAIN", "regainNp": "NP_REGEN", "addMaxhp": "MAX_HP_UP", "upHate": "TAUNT",
    "avoidance": "EVADE", "invincible": "INVULN", "specialInvincible": "SPECIAL_INVULN",
    "guts": "GUTS", "gutsRatio": "GUTS", "donotSkill": "SKILL_SEAL", "donotNoble": "NP_SEAL",
}
CARDS = {"cardBuster": "BUSTER_UP", "cardArts": "ARTS_UP", "cardQuick": "QUICK_UP"}
SIZE = 44
ON_SCREEN = 35.5 * 2 / 3  # pixels on a screen that is 720 high, where they are the smallest

# The digits of the windows are those of the skill levels, but smaller. Measured on screenshots.
DIGIT_SCALE = 0.9 * 2 / 3


def buffs(data: object) -> Iterator[dict]:
    if isinstance(data, dict):
        if "type" in data and "BuffIcons" in str(data.get("icon")):
            yield data
        data = list(data.values())
    if isinstance(data, list):
        for part in data:
            yield from buffs(part)


def kind(buff: dict) -> str:
    if buff["type"] == "upCommandall":
        cards = [trait["name"] for trait in buff.get("ckSelfIndv", [])]
        return CARDS.get(cards[0], "OTHER") if len(cards) == 1 else "OTHER"
    if buff["type"] == "donotAct":  # stunned, petrified, a pig or asleep. Nobody of them can act
        return "CHARM" if any(trait["name"] == "buffCharm" for trait in buff.get("vals", [])) else "STUN"
    return KINDS.get(buff["type"], "OTHER")


def icon(picture: np.ndarray) -> np.ndarray:
    """Blurred as much as it is on the screen, so that single pixels can be compared. Black is what is transparent."""
    if picture.shape != (SIZE, SIZE, 4):
        raise ValueError(f"Another size than before: {picture.shape}")
    alpha = picture[..., 3:].astype(np.float32) / 255
    blurred = cv2.GaussianBlur(np.dstack([picture[..., :3] * alpha, alpha]), (0, 0), (SIZE / ON_SCREEN - 1) / 2)
    colors = np.clip(blurred[..., :3] / np.maximum(blurred[..., 3:], 1e-3), 1, 255).round().astype(np.uint8)
    colors[blurred[..., 3] <= 0.9] = 0
    return colors


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(prog="python -m harness.port_buffs", description=__doc__.splitlines()[0]).parse_args(argv)
    cache, pictures = DEFAULT_DIR / "buff_icons", OUT / "Kr" / "buffs"
    cache.mkdir(parents=True, exist_ok=True)
    kinds: dict[int, Counter] = defaultdict(Counter)
    for buff in buffs(json.loads((DEFAULT_DIR / "atlas" / "nice_servant_JP.json").read_text("utf-8"))):
        kinds[int(re.search(r"_(\d+)\.png", buff["icon"])[1])][kind(buff)] += 1
    icons = {}
    for number, counts in sorted(kinds.items()):
        file = cache / f"bufficon_{number}.png"
        if not file.is_file():
            data = _get(URL.format(number))
            if data is None:
                raise FileNotFoundError(URL.format(number))
            file.write_bytes(data)
        names = "+".join(name for name, _ in counts.most_common())
        icons[f"{names}-{number}"] = icon(cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED))
    shutil.rmtree(pictures, ignore_errors=True)
    pictures.mkdir(parents=True)
    for name, picture in icons.items():
        (pictures / f"{name}.png").write_bytes(cv2.imencode(".png", picture)[1].tobytes())

    # "title", "turn" and "times" in the same folder were cut out of screenshots
    digits, window = OUT / "Kr" / "detail_digits", OUT / "Kr" / "buff_window"
    window.mkdir(parents=True, exist_ok=True)
    for digit in range(10):
        picture = cv2.imread(str(digits / f"level_{digit}.png"), cv2.IMREAD_GRAYSCALE)
        small = cv2.resize(picture, None, fx=DIGIT_SCALE, fy=DIGIT_SCALE, interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(window / f"{digit}.png"), small)
    print(f"{len(icons)} icons of buffs")


if __name__ == "__main__":
    main()
