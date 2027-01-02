"""What the app needs for the Japanese server beside the files for the Korean one.

    python -m harness.japan android/app/src/main/assets [--fresh]     # a step of `harness.game_data update`

The portraits are the same on both servers, and Japan has all cards of Korea and more. So most of this is only what Korea does not
have yet, and the app adds it to its own files. Names are Korean where there is one, because they are for the player. What the app
compares with the screen is Japanese, and is used instead of the Korean file.

    added to those for Korea, in servers/Jp
        account/catalog.json, account/costs.json, account/command_codes.json, account/pictures, faces/faces.bin, faces/ces.bin
    instead of them, in servers/Jp
        account/battle_names.json, faces/name_letters.bin, quests/letters.bin, quests/free_quests.json, quests/missions.json,
        quests/mission_letters.bin
    quests/names.json       the Japanese name of every quest that the other files know, by its number
    Jp/items, Jp/command_codes      added to those in Kr
    Jp/banners                      instead of them

There are no pictures of buttons and digits here. Those have to be cut from the Japanese game.

Needs the free font `quest_row.JAPANESE_FONT`, which every Android has: `adb pull /system/fonts/NotoSansCJK-Regular.ttc harness_cache/fonts`.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import battle_names, missions, port_account, port_codes, port_menus, quest_row, side_quests
from . import spirit_list as sl
from .face_cache import CE_URL, DEFAULT_DIR, FACE_URL, INDEX_URL, PNG_MAGIC, WORKERS, Face, _get, ces_of, faces_of, load_faces, with_more
from .materials import ITEM_KEYS

ROOT = Path(__file__).resolve().parent.parent
CACHE = DEFAULT_DIR / "jp"
FOLDER = "servers/Jp"
# Materials that came after the Korean ones, with their pictures from FGA. It has none of 6564 (創生の真珠) and 6565 (黎溟琥珀)
NEW_ITEMS = {6561: ("divine_lens", "신채의 렌즈"), 6562: ("holy_water_of_destiny", "천명의 성수"), 6563: ("reliquary", "유령함")}
CODE_URL = "https://api.atlasacademy.io/export/JP/basic_command_code.json"
DRAWABLES = ROOT / "android/app/src/main/res/drawable"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _text(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


# -- the cards -------------------------------------------------------------------------------------
def _list(name: str, url: str, fresh: bool) -> list[dict[str, Any]]:
    """A list of Atlas Academy, from the cache unless it has to be new"""
    file = CACHE / f"{name}.json"
    if fresh or not file.exists():
        if not (data := _get(url)):
            raise OSError(f"Atlas Academy has no {name} for Japan")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    return _json(file)


def fetch_faces(everybody: list[dict[str, Any]], fresh: bool = False) -> tuple[list[tuple[Face, Path]], list[tuple[Face, Path]]]:
    """The portraits of servants and of craft essences that Korea does not have. Downloads what is missing."""
    (CACHE / "faces").mkdir(parents=True, exist_ok=True)
    absent_file = CACHE / "absent.json"
    absent = set(_json(absent_file)) if absent_file.exists() else set()

    def fetch(face: Face) -> None:
        path = CACHE / "faces" / face.file
        if path.exists() or face.file in absent:
            return
        data = _get(FACE_URL.format(region="JP", name=face.file))
        if data is None or not data.startswith(PNG_MAGIC):
            absent.add(face.file)  # a costume that only changes the figure in a battle
            return
        part = path.with_suffix(".part")
        part.write_bytes(data)
        part.replace(path)

    out = []
    for name, url, parse, kind in (("basic_servant", INDEX_URL, faces_of, "servants"), ("basic_equip", CE_URL, ces_of, "ces")):
        rows = _list(name, url.format(region="JP"), fresh)
        here = {face.file for face, _ in load_faces(kind=kind)}
        new = [face for face in parse(with_more(rows, everybody) if kind == "servants" else rows) if face.file not in here]
        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(fetch, new))
        out.append([(face, path) for face in new if (path := CACHE / "faces" / face.file).is_file()])
    absent_file.write_text(json.dumps(sorted(absent)), encoding="utf-8")
    return out[0], out[1]


def first_faces(faces: Iterable[tuple[Face, Path]], known: set[int]) -> dict[int, tuple[Face, Path]]:
    """By collection number, without those that Korea has"""
    out: dict[int, tuple[Face, Path]] = {}
    for face, path in faces:
        if face.collection_no not in known:
            out.setdefault(face.collection_no, (face, path))
    return dict(sorted(out.items()))


def pack_servants(faces: list[tuple[Face, Path]]) -> bytes:
    return port_menus.pack_faces(sl.FaceMatcher(faces))


def costs(servants: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """In the form of `port_account.costs`"""
    items = {"": 0}
    keys = ITEM_KEYS | {number: key for number, (key, _) in NEW_ITEMS.items()}

    def step(cost: dict[str, Any]) -> list[int]:
        parts = ((items.setdefault(key, len(items)), i["amount"]) for i in cost["items"] for key in [keys.get(i["item"]["id"], "")])
        return [cost["qp"], *(v for part in parts for v in part)]

    rows = {str(s["collectionNo"]): [[step(cost) for _, cost in sorted(s[kind].items(), key=lambda c: int(c[0]))]
                                     for kind in ("ascensionMaterials", "skillMaterials")] for s in servants}
    return {"items": list(items), "servants": rows}


def new_codes(rows: list[dict[str, Any]], known: set[int]) -> dict[int, tuple[int, str]]:
    """Collection number -> (id, name) of the command codes that Korea does not have"""
    return {r["collectionNo"]: (r["id"], r["name"]) for r in rows if r["collectionNo"] not in known}


# -- the quests ------------------------------------------------------------------------------------
def plain(name: str) -> str:
    """With the usual space, which is the only one that the app knows"""
    return name.replace("\u3000", " ").strip()


def quest_names(wars: Iterable[dict[str, Any]], known: set[int]) -> dict[str, str]:
    found = {q["id"]: plain(q["name"]) for war in wars for spot in war["spots"] for q in spot["quests"] if q["id"] in known}
    return {str(number): name for number, name in sorted(found.items())}


def known_quests(assets: Path) -> set[int]:
    """Those whose battles the app knows"""
    keys = [battle["key"] for file in (assets / "story").glob("war_*.json") for battle in _json(file)["battles"]]
    keys += [battle["key"] for quest in _json(assets / "decks" / "quests.json")["quests"] for battle in quest["battles"]]
    return {int(key.partition("/")[0]) for key in keys}


def free_quests(wars: list[dict[str, Any]], traits: set[int]) -> list[dict[str, Any]]:
    """As `missions.summary`, with the enemies of NA, or else of Japan"""
    def load(entry: tuple[dict, dict, dict]) -> tuple[int, dict[str, Any] | None]:
        quest = entry[2]
        if (file := missions.CACHE / "free" / f"{quest['id']}.json").exists():
            return quest["id"], _json(file)
        try:  # Most of the others are here already, because Korea has them before NA
            return quest["id"], side_quests.battle(quest["id"], quest["phases"][-1])
        except OSError:  # Atlas Academy answers 500 for some. The next run asks again
            return quest["id"], None

    listed = missions.free_quests(wars)
    with ThreadPoolExecutor(missions.WORKERS) as pool:
        battles = {number: battle for number, battle in pool.map(load, listed) if battle}
    if missing := [quest["name"] for _, _, quest in listed if quest["id"] not in battles]:
        print(f"No enemies are known for {', '.join(missing)}")
    print(f"{len(battles)} of {len(listed)} free quests")
    out = missions.summary(wars, battles, traits)
    for place in (place for war in out for place in war["places"]):
        for named in (place, *place["quests"]):
            named["name"] = plain(named["name"])
    return out


def banners(wars: list[dict[str, Any]], known: set[int]) -> dict[str, bytes]:
    def draw(war: dict[str, Any]) -> tuple[str, bytes] | None:
        file = missions.cached(f"jp/banner/{war['id']}.png", war["banner"])
        if file is None:
            return None
        picture = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        return f"{war['id']}.png", cv2.imencode(".png", missions.bar(picture))[1].tobytes()

    with ThreadPoolExecutor(missions.WORKERS) as pool:
        return dict(filter(None, pool.map(draw, (war for war in wars if war["id"] in known and war.get("banner")))))


# -- the missions ----------------------------------------------------------------------------------
# As `missions.SENTENCES`. Seen in the game on 2027-01-01 or in the data of Atlas Academy, but for the one about 属性, which is the
# Korean one. How the game asks for classes, drops and servants in the party is not known, and the app says so if it does
SENTENCES = (
    ("EnemyTrait", "「{trait}」の力を持つ敵を{n}体倒せ"),
    ("EnemyTrait", "「{trait}」特性を持つ敵を{n}体倒せ"),
    ("EnemyTrait", "「{trait}」属性を持つ敵を{n}体倒せ"),
    ("EnemyServant", "「{trait}」の力を持つサーヴァントを{n}騎倒せ"),
    ("Servants", "サーヴァントを{n}騎倒せ"),
    ("Anybody", "敵を{n}体倒せ(一部ボス、"),
    ("All", "今週のマスターミッションをすべてクリアせよ"),
)
# The Japanese word and the Korean one, which the player sees
TRAITS = {"天": "천", "地": "지", "人": "인", "人型": "인간형", "機械": "기계", "神性": "신성", "超巨大": "초거대", "男性": "남성", "女性": "여성",
          "竜": "용", "魔性": "마성", "死霊": "사령", "猛獣": "맹수", "巨人": "거인", "ローマ": "로마", "王": "왕", "秩序": "질서", "混沌": "혼돈",
          "中立": "중립", "善": "선", "悪": "악", "人間": "인간", "魔獣": "마수", "妖精": "요정"}
ATTRIBUTES = ("天", "地", "人")
DAILY = re.compile(r"(?:(\S)の修練場|宝物庫の扉を開け)")
TRAINING = {"剣": "saber", "弓": "archer", "槍": "lancer", "騎": "rider", "術": "caster", "殺": "assassin", "狂": "berserker"}
# Dark letters with a white edge on light blue, measured on five sentences at 1920x1080
LETTERS = missions.Look(ROOT / quest_row.JAPANESE_FONT, size=28.1, weight=500, fill=25, line=245,
                        digits=ROOT / "android/app/src/main/assets/Jp/item_digits", digit_scale=0.784, digit_width=0.72)


def mission_traits() -> dict[str, int]:
    return {word: missions.TRAITS[korean] for word, korean in TRAITS.items()}


def counted_traits() -> set[int]:
    """The numbers that a mission can ask for"""
    ids = mission_traits()
    return {*ids.values(), missions.ANYBODY, missions.SERVANT, *(missions.SERVANT_WITH + ids[word] for word in ATTRIBUTES)}


def daily_quests(wars: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """Those with something for the missions, as in `missions.update`"""
    out = []
    for kind, class_name, level, quest in missions.daily_quests(wars, now, DAILY, TRAINING):
        name = f"daily/{quest['id']}.json"
        file = (missions.cached(name, f"{missions.API}/nice/NA/quest/{quest['id']}/1")
                or missions.cached(f"jp/{name}", f"{missions.API}/nice/JP/quest/{quest['id']}/1"))
        battle = _json(file) if file else {}
        if any(stage["enemies"] for stage in battle.get("stages", ())):
            classes, found = missions.enemies(battle, counted_traits())
            out.append({"kind": kind, "className": class_name, "level": level, "ap": quest["consume"], "classes": classes,
                        "traits": found, "drops": missions.drops(battle)})
    return out


def mission_files(wars: list[dict[str, Any]], now: float) -> dict[str, bytes]:
    traits = mission_traits()
    words = "".join(sentence for _, sentence in SENTENCES) + "".join(traits) + "0123456789"
    chars = "".join(sorted(set(re.sub(r"{\w+}", "", words))))
    return {
        f"{FOLDER}/quests/missions.json": _text({
            "size": LETTERS.size, "isDark": True, "start": 16.0, "sentences": [{"kind": kind, "text": text} for kind, text in SENTENCES],
            "classes": {}, "traits": traits, "names": TRAITS, "daily": daily_quests(wars, now)}),
        f"{FOLDER}/quests/mission_letters.bin": missions.pack_letters(chars, LETTERS)}


# -- the files -------------------------------------------------------------------------------------
def build(assets: Path, say: Callable[[str], None] = print, fresh: bool = False) -> dict[str, bytes]:
    """Every file by its name in the assets"""
    korean = _json(assets / "account" / "catalog.json")
    has_servant, has_ce = ({row[0] for row in korean[kind]} for kind in ("servants", "ces"))
    everybody = [s for s in _json(missions.CACHE / "nice_servant_JP.json") if s["type"] in battle_names.OWNED and s["collectionNo"] > 0]
    numbers = {s["collectionNo"] for s in everybody}

    servants, ces = fetch_faces(everybody, fresh)
    # Somebody can have come out since the servants were downloaded
    if late := sorted({f.collection_no for f, _ in servants} - numbers):
        say(f"Left out, because their skills are not here yet: {late}. Run `harness.game_data update` for them")
    servants = [(face, path) for face, path in servants if face.collection_no in numbers]
    new_servants, new_ces = first_faces(servants, has_servant), first_faces(ces, has_ce)
    say(f"{len(new_servants)} servants and {len(new_ces)} craft essences that Korea does not have")

    out: dict[str, bytes] = {}
    out[f"{FOLDER}/account/catalog.json"] = _text({
        "servants": [[n, f.name, f.class_name.lower(), f.rarity, Path(f.file).stem] for n, (f, _) in new_servants.items()],
        "ces": [[n, f.name, f.rarity, Path(f.file).stem, int(f.is_bond)] for n, (f, _) in new_ces.items()],
        "materials": [],
        "items": [list(item) for item in NEW_ITEMS.values()]})
    has_costs = _json(assets / "account" / "costs.json")["servants"].keys()
    out[f"{FOLDER}/account/costs.json"] = _text(costs(
        s for s in sorted(everybody, key=lambda s: s["collectionNo"]) if str(s["collectionNo"]) not in has_costs or s["collectionNo"] not in has_servant))
    out[f"{FOLDER}/faces/faces.bin"] = pack_servants(servants)
    # The number is the place in `ces` above
    out[f"{FOLDER}/faces/ces.bin"] = port_account.pack([(n, path) for n, (_, path) in enumerate(new_ces.values(), start=1)], port_account.CE_SIZE)
    for faces, side in ((new_servants, port_account.SERVANT_PICTURE), (new_ces, port_account.CE_PICTURE)):
        for face, path in faces.values():
            picture = cv2.resize(port_account._read(path), (side, side), interpolation=cv2.INTER_AREA)
            out[f"{FOLDER}/account/pictures/{Path(face.file).stem}.webp"] = cv2.imencode(
                ".webp", picture, [cv2.IMWRITE_WEBP_QUALITY, port_account.QUALITY])[1].tobytes()

    codes = new_codes(_list("basic_command_code", CODE_URL, fresh), {int(n) for n in _json(assets / "account" / "command_codes.json")})
    out[f"{FOLDER}/account/command_codes.json"] = _text({str(n): name for n, (_, name) in sorted(codes.items())})
    folder = CACHE / "codes"
    folder.mkdir(exist_ok=True)
    for number, (code, _) in codes.items():
        if not (file := folder / f"{code}.png").is_file():
            file.write_bytes(_get(port_codes.URL.format(code)) or b"")
        picture = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
        out[f"Jp/command_codes/{number}.png"] = cv2.imencode(".png", port_codes.icon(picture))[1].tobytes()
    for key, _ in NEW_ITEMS.values():
        out[f"Jp/items/{key}.png"] = (DRAWABLES / f"mat_{key}.png").read_bytes()
    say(f"{len(codes)} command codes")

    names = battle_names.names(everybody)
    out[f"{FOLDER}/{battle_names.NAMES}"] = _text(names)
    out[f"{FOLDER}/{battle_names.LETTERS}"] = battle_names.pack_letters((c for name in names for c in name), is_japanese=True)

    wars = _json(missions.cached("jp/nice_war.json", f"{missions.API}/export/JP/nice_war.json", fresh))
    out |= mission_files(wars, time.time())
    listed = free_quests(wars, counted_traits())
    known = known_quests(assets)
    quests = quest_names(wars, known)
    if missing := sorted(known - {int(n) for n in quests}):
        say(f"Japan has no name for {len(missing)} quests: {missing[:10]}")
    out[f"{FOLDER}/quests/free_quests.json"] = _text(listed)
    out[f"{FOLDER}/quests/names.json"] = _text(quests)
    shown = [*quests.values(), *(n for war in listed for place in war["places"] for n in (place["name"], *(q["name"] for q in place["quests"])))]
    with tempfile.TemporaryDirectory() as temporary:
        count = quest_row.write_letters(Path(temporary), shown, quest_row.open_font(quest_row.EM, quest_row.WEIGHT, is_japanese=True))
        out[f"{FOLDER}/quests/letters.bin"] = port_menus.pack_letters(Path(temporary))
    say(f"{len(names)} names in battles, {len(quests)} names of quests, {count} letters")
    chapters = {war["id"] for war, _, _ in missions.free_quests(wars)}
    out |= {f"Jp/banners/{name}": data for name, data in banners(wars, chapters).items()}
    return out


def write(assets: Path, fresh: bool = False) -> dict[str, float]:
    """Returns the size of what was written, in MB."""
    files = build(assets, fresh=fresh)
    for folder in (FOLDER, "Jp/banners", "Jp/items", "Jp/command_codes"):
        shutil.rmtree(assets / folder, ignore_errors=True)
    size: dict[str, float] = {}
    for name, data in files.items():
        (assets / name).parent.mkdir(parents=True, exist_ok=True)
        (assets / name).write_bytes(data)
        folder = Path(name).parent.as_posix()
        size[folder] = size.get(folder, 0) + len(data) / 1e6
    return size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.japan", description=__doc__.splitlines()[0])
    parser.add_argument("assets", type=Path, help="app/src/main/assets of the app")
    parser.add_argument("--fresh", action="store_true", help="get the lists of Atlas Academy again")
    args = parser.parse_args(argv)
    for folder, size in write(args.assets, args.fresh).items():
        print(f"{size:6.2f} MB  {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
