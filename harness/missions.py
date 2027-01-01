"""What the app needs to fill the weekly master missions by itself: which quests have which enemies, and how the missions read.

    python -m harness.missions check                                 # whether Atlas Academy has something new
    python -m harness.missions update android/app/src/main/assets    # get it, and write the files of the app

The app reads the missions from the screen, so nothing has to be done from week to week. This is for new chapters, whose free
quests have to be known, and for missions with a word or a sentence that was not there before: `update` tells about both.

`update` writes
    quests/free_quests.json (also here in assets/story)   the free quests of all chapters: place on the map, AP, enemies, materials
    quests/missions.json          the sentences of the missions, what their words stand for, and the enemies and materials of the
                                  daily quests
    quests/mission_letters.bin    small pictures of their letters
    Kr/banners                    the banners of the chapters on the Terminal
Chapters and names come from the Korean server, enemies from NA. What was downloaded stays in `harness_cache/atlas`, and the
enemies of a quest are not downloaded again unless `--all` is given.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import quest_row
from .materials import ITEM_KEYS

API = "https://api.atlasacademy.io"
AGENT = "atlas-quest-downloader/1.0"
CACHE = Path(__file__).resolve().parent.parent / "harness_cache" / "atlas"
WORKERS, ATTEMPTS, TIMEOUT = 4, 3, 60
MAIN_WARS = range(100, 1000)  # the main story. Events and the Chaldea Gate have other numbers

# -- the missions ----------------------------------------------------------------------------------
# {trait}, {class}, {classes} are words of the tables below, {n} is how much is asked, {m} any number
SENTENCES = (
    ("EnemyTrait", "“{trait}” 특성을 가진 적을 {n}마리 처치"),
    ("EnemyTrait", "“{trait}” 의 힘을 가진 적을 {n}마리 처치"),
    ("EnemyClass", "“{classes}” 클래스의 적 중 하나를 {n}마리 처치"),
    ("EnemyClass", "“{class}” 클래스의 적을 {n}마리 처치"),
    ("Servant", "“{trait}” 특성을 가진 서번트를 {m}기 이상 편성해서 퀘스트를 {n}회 클리어"),
    ("Drops", "전리품으로 ‘휘석’, ‘마석’, ‘비석’, ‘피스’, ‘모뉴먼트’ 중 하나를 {n}개 획득"),
    ("All", "이번 주 마스터 미션을 모두 클리어"),
)
CLASSES = {"세이버": "saber", "아처": "archer", "랜서": "lancer", "라이더": "rider", "캐스터": "caster", "어쌔신": "assassin",
           "버서커": "berserker"}
# Ids of Atlas Academy. Those that the Korean missions had already are certain, and the others are the usual words of the game
TRAITS = {"천": 200, "지": 201, "인": 202, "인간형": 2001, "기계": 2781, "신성": 2000, "초거대": 2076, "남성": 1, "여성": 2,
          "용": 2002, "마성": 2019, "사령": 1002, "맹수": 2005, "야수": 2005, "거인": 2666, "로마": 2004, "왕": 2113, "질서": 300,
          "혼돈": 301, "중립": 302, "선": 303, "악": 304, "서번트": 1000, "인간": 1001,
          "마수": 1004, "요정": 1177}
KILLED_TRAIT, KILLED_CLASS = 2, 14  # kinds of conditions in the data
QUOTED = re.compile(r"[“\"”]([^“\"”]*)[“\"”]")

# The letters have a dark edge and stand on light blue. Measured on four sentences at 1920x1080
SIZE, WEIGHT, STROKE, SOFT = 27.5, 350, 2.5, 0.7
SPACE = 0.4  # width of a space, in parts of the size
TO_720, EDGE, CELL_H, TOP = 2 / 3, 3, 24, 3  # pixels at height 720: around the ink, of a letter, and above the line of the font
GROUND, FILL, LINE = 160, 235, 20
ZOOM = 8


@dataclass(frozen=True)
class Look:
    """The letters of the missions on a server. @param digits a folder with pictures of them, if those of the font are too different, each
    at `digit_scale` of its size there, and `digit_width` from one to the next, in parts of `size`"""
    font: str | Path
    size: float
    weight: int
    fill: int = FILL
    line: int = LINE
    digits: Path | None = None
    digit_scale: float = 1.0
    digit_width: float = 0.0


KOREAN = Look(quest_row.FONT, SIZE, WEIGHT)


def sentence_letters(words: Iterable[str]) -> str:
    text = "".join(sentence for _, sentence in SENTENCES) + "".join(words) + "”, “0123456789"
    return "".join(sorted(set(re.sub(r"{\w+}", "", text)) - {" "}))


def pack_letters(chars: str, look: Look = KOREAN) -> bytes:
    """The same format as `port_menus.pack_letters`, for letters with an edge around them."""
    from PIL import Image, ImageFont

    font = ImageFont.truetype(str(look.font), round(look.size * ZOOM))
    font.set_variation_by_axes([look.weight])
    scale, side = TO_720 / ZOOM, round(look.size * ZOOM / 2)
    height = round(CELL_H / scale)
    parts = [quest_row_magic(), struct.pack(">HB", len(chars), CELL_H)]
    for char in chars:
        plain, edged = Image.new("L", (4 * side, height)), Image.new("L", (4 * side, height), GROUND)
        at = side, -round(TOP / scale)
        advance = font.getlength(char)
        if look.digits and char.isdigit():
            plain, edged, advance = _digit(char, look, edged.size, font.getbbox(char, anchor="ls"), font.getmetrics()[0] + at[1], side)
        else:
            _write(plain, edged, at, char, font, look)
        columns = np.flatnonzero(np.array(plain).max(axis=0) > 90)
        left, right = int(columns[0]), int(columns[-1]) + 1
        edge = round(EDGE / scale)
        soft = cv2.GaussianBlur(np.array(edged), (0, 0), SOFT / scale)[:, left - edge : right + edge]
        width = round((right - left) * scale) + 2 * EDGE
        small = cv2.resize(soft, (width, CELL_H), interpolation=cv2.INTER_AREA)
        em = look.size * ZOOM
        parts += [struct.pack(">HfffB", ord(char), (left - side) / em, (right - left) / em, advance / em, width),
                  small.tobytes()]
    return b"".join(parts)


def _write(plain: Any, edged: Any, at: tuple[int, int], char: str, font: Any, look: Look) -> None:
    from PIL import ImageDraw

    ImageDraw.Draw(plain).text(at, char, font=font, fill=255)
    ImageDraw.Draw(edged).text(at, char, font=font, fill=look.fill, stroke_width=round(STROKE * ZOOM), stroke_fill=look.line)


def _digit(char: str, look: Look, size: tuple[int, int], box: tuple[int, int, int, int], baseline: int, left: int) -> tuple[np.ndarray, np.ndarray, float]:
    """The same as `_write` with the picture of a digit, whose lower end stands on the line. @return also how wide it is"""
    picture = cv2.imread(str(look.digits / f"{char}.png"), cv2.IMREAD_GRAYSCALE)
    ink = cv2.resize(picture, None, fx=look.digit_scale * ZOOM, fy=look.digit_scale * ZOOM, interpolation=cv2.INTER_CUBIC) > 150
    rows = np.flatnonzero(ink.any(axis=1))
    ink = ink[rows[0]:rows[-1] + 1]
    plain = np.zeros(size[::-1], np.uint8)
    advance = look.digit_width * look.size * ZOOM
    x, y = left + round((advance - ink.shape[1]) / 2), baseline + box[3] - ink.shape[0]
    top, start = max(y, 0), max(-y, 0)
    plain[top:top + ink.shape[0] - start, x:x + ink.shape[1]] = ink[start:] * np.uint8(255)
    around = cv2.dilate(plain, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * round(STROKE * ZOOM) + 1,) * 2))
    edged = np.where(plain > 0, look.fill, np.where(around > 0, look.line, GROUND)).astype(np.uint8)
    return plain, edged, advance


def quest_row_magic() -> bytes:
    from .port_menus import LETTER_MAGIC

    return LETTER_MAGIC


def learn(groups: list[dict[str, Any]], known: dict[str, int]) -> tuple[dict[str, int], list[str]]:
    """The words of the weekly missions with their ids, and the sentences that no pattern fits."""
    words, strange = dict(known), []
    patterns = [re.compile("^" + re.sub(r"\\{(\w+)\\}", lambda m: r"\d+" if m[1] in "nm" else r".+", re.escape(sentence)))
                for _, sentence in SENTENCES]
    for mission in (m for group in groups for m in group["missions"] if m["type"] == "weekly"):
        name = mission["name"].replace("\n", " ")
        if not any(p.match(name) for p in patterns):
            strange.append(name)
        for detail in (d for c in mission["conds"] for d in c.get("details") or ()):
            ids = [t["id"] if isinstance(t, dict) else t for t in detail["targetIds"]]
            if detail["missionCondType"] == KILLED_TRAIT and len(ids) == 1 and len(found := QUOTED.findall(name)) == 1:
                words[found[0]] = ids[0]
    return words, strange


# -- the quests ------------------------------------------------------------------------------------
def free_quests(wars: list[dict[str, Any]]) -> list[tuple[dict, dict, dict]]:
    """War, place and quest of every free quest that can be repeated. In the Ordeal Call some belong to an event."""
    return [(war, spot, quest) for war in wars if war["id"] in MAIN_WARS for spot in war["spots"] for quest in spot["quests"]
            if quest["type"] == "free" and quest["afterClear"] == "repeatLast" and not quest["name"].startswith("[")]


# Missions of Japan that ask for more than one trait get a number of their own, which Atlas Academy does not use
ANYBODY, SERVANT, SERVANT_WITH = 0, 1000, 1_000_000  # every enemy, the trait of servants, and that added to another trait


def enemies(battle: dict[str, Any], ids: set[int]) -> tuple[dict[str, int], dict[str, int]]:
    """How many there are of each class and of each of these traits. Summoned ones do not count for the missions."""
    foes = [e for stage in battle.get("stages", ()) for e in stage["enemies"] if e["deck"] == "enemy"]
    traits: Counter[str] = Counter()
    for own in ({t["id"] for t in e["traits"]} for e in foes):
        own |= {ANYBODY} | ({SERVANT_WITH + i for i in own} if SERVANT in own else set())
        traits.update(str(i) for i in own & ids)
    return dict(sorted(Counter(e["svt"]["className"] for e in foes).items())), dict(sorted(traits.items(), key=lambda t: int(t[0])))


MIN_RUNS = 100  # how many players have to have counted what they got


def drops(battle: dict[str, Any]) -> dict[str, float]:
    """How many of each material one clear brings on average, by its picture in `assets/items`. Players of NA have counted that."""
    found: Counter[str] = Counter()
    for drop in battle.get("drops") or ():
        if drop["type"] == "item" and drop["runs"] >= MIN_RUNS and (key := ITEM_KEYS.get(drop["objectId"])):
            found[key] += drop["num"] * drop["dropCount"] / drop["runs"]
    return {key: rate for key, count in sorted(found.items()) if (rate := round(count, 3))}


GATE = 1002  # the daily quests of the Chaldea Gate
TRAINING = {"검": "saber", "궁": "archer", "창": "lancer", "기": "rider", "술": "caster", "살": "assassin", "광": "berserker"}
DAILY = re.compile(r"^(?:(\S)의 수련장|보물창고의 문을 열어라)《")


def daily_quests(wars: list[dict[str, Any]], now: float, names: re.Pattern[str] = DAILY,
                 training: dict[str, str] = TRAINING) -> list[tuple[str, str | None, int, dict]]:
    """Kind, class, level and quest of the training grounds and the doors to QP. Campaigns have others with the same enemies."""
    found = {}
    for quest in sorted((q for w in wars if w["id"] == GATE for s in w["spots"] for q in s["quests"]), key=lambda q: q["id"]):
        if (name := names.search(quest["name"])) and quest["openedAt"] <= now < quest["closedAt"]:
            class_name = training.get(name[1]) if name[1] else None
            if name[1] and not class_name:
                continue
            found["Training" if class_name else "Qp", class_name, int(quest["recommendLv"])] = quest
    return [(*key, quest) for key, quest in found.items()]


def summary(wars: list[dict[str, Any]], battles: dict[int, dict[str, Any]], ids: set[int]) -> list[dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for war, spot, quest in free_quests(wars):
        if quest["id"] not in battles:
            continue
        classes, traits = enemies(battles[quest["id"]], ids)
        entry = out.setdefault(war["id"], {"war": war["id"], "name": war["longName"].replace("\n", " "), "places": {}})
        place = entry["places"].setdefault(spot["id"], {"name": spot["name"], "map": spot["mapId"], "x": round(spot["x"]),
                                                        "y": round(spot["y"]), "quests": []})
        place["quests"].append({"id": quest["id"], "name": quest["name"], "ap": quest["consume"],
                                "level": int(re.match(r"\d*", str(quest["recommendLv"]))[0] or 0), "classes": classes, "traits": traits,
                                "drops": drops(battles[quest["id"]])})
    return [entry | {"places": list(entry["places"].values())} for _, entry in sorted(out.items())]


# -- the banners -----------------------------------------------------------------------------------
BANNER_SCALE = 1.88 / 3  # from a picture of Atlas to a screen that is 360 pixels high
BAR = slice(-95, -28), slice(40, 410)  # only the bar: emblems, NEXT and numbers hang over its ends


def bar(banner: np.ndarray) -> np.ndarray:
    return cv2.resize(cv2.cvtColor(banner[BAR], cv2.COLOR_BGR2GRAY), None, fx=BANNER_SCALE, fy=BANNER_SCALE, interpolation=cv2.INTER_AREA)


# -- downloads -------------------------------------------------------------------------------------
def download(url: str) -> bytes | None:
    """`None` if there is no such thing"""
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                data = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    import gzip

                    data = gzip.decompress(data)
                return data
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if attempt == ATTEMPTS - 1:
                raise
        except OSError:
            if attempt == ATTEMPTS - 1:
                raise
        time.sleep(2.0 ** (attempt + 1))
    return None


def cached(name: str, url: str, fresh: bool = False) -> Path | None:
    path = CACHE / name
    if fresh or not path.exists():
        if (data := download(url)) is None:
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def versions() -> dict[str, str]:
    info = json.loads(download(f"{API}/info") or b"{}")
    return {region: info[region]["hash"] for region in ("KR", "NA")}


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")


def update(assets: Path, everything: bool = False) -> None:
    now = versions()
    wars = _json(cached("nice_war.json", f"{API}/export/KR/nice_war.json", fresh=True))
    groups = _json(cached("nice_master_mission.json", f"{API}/export/KR/nice_master_mission.json", fresh=True))

    table = assets / "quests" / "missions.json"
    before = {**TRAITS, **(_json(table)["traits"] if table.exists() else {})}
    traits, strange = learn(groups, before)
    for word in sorted(set(traits) - set(before)):
        print(f"new word: {word} = {traits[word]}")
    for sentence in strange:
        print(f"UNKNOWN SENTENCE, add it to SENTENCES: {sentence}")

    quests = free_quests(wars)
    with ThreadPoolExecutor(WORKERS) as pool:
        files = list(pool.map(lambda q: cached(f"free/{q[2]['id']}.json", f"{API}/nice/NA/quest/{q[2]['id']}/{q[2]['phases'][-1]}",
                                               fresh=everything), quests))
        daily = daily_quests(wars, time.time())
        gate = list(pool.map(lambda q: cached(f"daily/{q[-1]['id']}.json", f"{API}/nice/NA/quest/{q[-1]['id']}/1", fresh=everything), daily))
    battles = {quest["id"]: _json(file) for (_, _, quest), file in zip(quests, files) if file}
    listed = summary(wars, battles, set(traits.values()))
    missing = sorted({war["id"] for war, _, quest in quests if quest["id"] not in battles})
    print(f"{len(battles)} of {len(quests)} free quests in {len(listed)} chapters" +
          (f". NA does not have all of {', '.join(map(str, missing))} yet" if missing else ""))

    # Also those whose quests are not known yet. No mission is looked for there, but the app remembers where nothing is left
    known = [war for war in wars if any(war["id"] == other["id"] for other, _, _ in quests)]
    folder = assets / "Kr" / "banners"
    folder.mkdir(parents=True, exist_ok=True)
    for war in known:
        file = cached(f"banner/{war['id']}.png", war["banner"], fresh=everything)
        picture = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        (folder / f"{war['id']}.png").write_bytes(cv2.imencode(".png", bar(picture))[1].tobytes())

    for path in (quest_row.FOLDER / quest_row.FREE_QUESTS, assets / "quests" / quest_row.FREE_QUESTS):
        write_json(path, listed)
    grounds = []
    for (kind, class_name, level, quest), file in zip(daily, gate):
        if file and any(stage["enemies"] for stage in _json(file).get("stages", ())):
            classes, found = enemies(_json(file), set(traits.values()))
            grounds.append({"kind": kind, "className": class_name, "level": level, "ap": quest["consume"], "classes": classes, "traits": found,
                            "drops": drops(_json(file))})
    print(f"{len(grounds)} of {len(daily)} daily quests")
    write_json(table, {"source": now, "sentences": [{"kind": kind, "text": text} for kind, text in SENTENCES],
                       "classes": CLASSES, "traits": traits, "daily": grounds})
    chars = sentence_letters([*CLASSES, *traits])
    (assets / "quests" / "mission_letters.bin").write_bytes(pack_letters(chars))
    print(f"{len(chars)} letters of missions. Now draw those of the quests: python -m harness.quest_row, then port_menus letters")


def check(assets: Path) -> bool:
    """Whether there is something new"""
    table = assets / "quests" / "missions.json"
    old = _json(table).get("source", {}) if table.exists() else {}
    now = versions()
    for region, version in now.items():
        print(f"{region}: {version}" + ("" if old.get(region) == version else f" (here: {old.get(region, 'nothing')})"))
    return now != old


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "update"))
    parser.add_argument("assets", type=Path, nargs="?", default=Path("android/app/src/main/assets"))
    parser.add_argument("--all", action="store_true", help="also download what is here already")
    args = parser.parse_args(argv)
    if args.command == "check":
        print("There is something new" if check(args.assets) else "Nothing is new")
    else:
        update(args.assets, args.all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
