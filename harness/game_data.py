"""The game data of the app as one file that installed apps can download, so that a new servant doesn't need a new APK.

    python -m harness.game_data status     # whether Atlas Academy has something new
    python -m harness.game_data update     # get it, and make all files of the app from it again
    python -m harness.game_data pack       # one zip of them in dist/game-data, with a new version if something is different
    python -m harness.game_data publish    # put that on GitHub, where every installed app finds it

`update` runs the scripts for the servants, the story battles, the parties, the pictures and the missions one after the other. It
never trains a model. What changed can be looked at with `git diff` before `pack`. See docs/GAME_UPDATE.md.

The app looks at `version.json` of the release, says that there is something new, and downloads the zip only when the player
taps the button for it. It takes a zip only if its `schema` is its own: when the code of the app needs files of another form,
SCHEMA here and in `GameDataStore.kt` go up together, and those who have the old app get told that they need the new one.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import urllib.request
import zipfile
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets"
OUT = ROOT / "dist" / "game-data"  # not in git
CACHE = ROOT / "harness_cache" / "atlas"

SCHEMA = 4
STAMP = "game_data.json"  # which version the files are. Also in the app, for the files that come with it
VERSION = "version.json"
REPOSITORY, TAG = "YeeDochi/Laplace", "game-data"

API = "https://api.atlasacademy.io"
AGENT = "atlas-quest-downloader/1.0"
SERVER_WITH_ALL = "JP"  # some skills and Noble Phantasms are only there yet

# What can change without the code: the same list as in GameDataStore.kt. Pictures of buttons and digits belong to the code.
CONTENTS = ("account/*.json", "account/pictures/*.webp", "ai/*.json", "ai/*.onnx", "decks/*.json", "faces/*.bin", "quests/*.json",
            "quests/*.bin", "story/war_*.json", "Kr/banners/*.png", "Kr/ces/*.png", "Kr/command_codes/*.png",
            "Kr/items/*.png", "Kr/mystic_codes/*.png",
            # What `harness.japan` makes
            "Jp/banners/*.png", "Jp/command_codes/*.png", "Jp/items/*.png", "servers/Jp/account/*.json", "servers/Jp/account/pictures/*.webp",
            "servers/Jp/faces/*.bin", "servers/Jp/quests/*.json", "servers/Jp/quests/*.bin")
JAPAN = "servers/Jp/account/catalog.json"
NEEDED = ("account/catalog.json", "account/costs.json", "ai/models.json", "ai/fgo_android_tables.json", "decks/decks.json", "decks/story.json",
          "decks/quests.json", "faces/faces.bin", "faces/ces.bin", "faces/materials.bin", "quests/letters.bin",
          "account/battle_names.json", "faces/name_letters.bin",
          "quests/missions.json", "quests/mission_letters.bin", "quests/free_quests.json",
          JAPAN, "servers/Jp/account/costs.json", "servers/Jp/account/command_codes.json", "servers/Jp/account/battle_names.json",
          "servers/Jp/faces/faces.bin", "servers/Jp/faces/ces.bin", "servers/Jp/faces/name_letters.bin", "servers/Jp/quests/letters.bin",
          "servers/Jp/quests/names.json", "servers/Jp/quests/missions.json", "servers/Jp/quests/mission_letters.bin",
          "servers/Jp/quests/free_quests.json")


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# -- status ----------------------------------------------------------------------------------------
def upstream() -> dict[str, str]:
    """The versions that Atlas Academy has now, by server"""
    request = urllib.request.Request(f"{API}/info", headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=60) as answer:
        info = json.load(answer)
    return {region: info[region]["hash"] for region in ("KR", "NA", SERVER_WITH_ALL)}


def status(assets: Path) -> bool:
    """Whether Atlas Academy has something newer than the files"""
    here = _json(assets / STAMP).get("source", {}) if (assets / STAMP).exists() else {}
    now = upstream()
    for region, version in now.items():
        print(f"{region}: {version}" + ("" if here.get(region) == version else f" (here: {here.get(region, 'not known')})"))
    return now != here


# -- update ----------------------------------------------------------------------------------------
def new_wars(chapters: Iterable[int], folder: Path) -> list[int]:
    """Those of the main story whose battles are not here yet"""
    return sorted(war for war in chapters if not (folder / f"war_{war}.json.gz").exists())


def servants_of(region: str) -> Path:
    return CACHE / f"nice_servant_{region}.json"


def steps(assets: Path) -> list[tuple[str, list[str]]]:
    """What to run, in this order: each one needs what those before it have written"""
    out, compared = assets.as_posix(), "android/scripts/src/test/resources"
    # What is in both counts as in the first
    servants, newer = str(servants_of("NA")), str(servants_of(SERVER_WITH_ALL))
    return [
        ("Servants", ["-m", "scripts.build_servant_db"]),
        ("Noble Phantasms with more than one form", ["-m", "simulator.fetch_np_variants", servants, newer]),
        ("Skills that others start", ["-m", "simulator.fetch_trigger_skills", servants, newer]),
        ("Materials, and skills before their upgrades", ["scripts/fetch_rankup_and_mats.py", servants]),
        ("Names and portraits", ["-m", "harness.face_cache"]),
        ("Names in battles", ["-m", "harness.battle_names", out]),
        ("Quests of the missions, and banners", ["-m", "harness.missions", "update", out]),
        ("Story battles", ["-m", "harness.game_data", "wars"]),
        ("Story battles for the app", ["-m", "harness.story_battles"]),
        ("Battles outside the story", ["-m", "harness.side_quests"]),
        ("Letters of the quests", ["-m", "harness.quest_row"]),
        ("Letters for the app", ["-m", "harness.port_menus", "letters", f"{out}/quests/letters.bin"]),
        ("Faces for the app", ["-m", "harness.port_menus", "faces", f"{out}/faces/faces.bin"]),
        ("Pictures for the app", ["-m", "harness.port_menus", "pictures", f"{out}/Kr"]),
        ("Lists for the app", ["-m", "harness.port_account", "assets", out]),
        ("Servants and craft essences for parties", ["-m", "harness.atlas_cards"]),
        ("Parties for the app", ["-m", "harness.port_decks", "assets", out]),
        # After everything that is for Korea: most of it is only what Korea does not have
        ("What the Japanese server has", ["-m", "harness.japan", out, "--fresh"]),
        ("Battle tables for the app", ["scripts/export_android_tables.py", "--tables", f"{out}/ai/fgo_android_tables.json"]),
        # What Python makes of the new files. The tests of the app have to get the same
        ("Moves to compare the app with", [f"{compared}/ai/export_policy_parity.py", f"{out}/ai/fgo_sim_ppo_v9_best.onnx"]),
        ("Moves with all 1,611 inputs", [f"{compared}/ai/export_rich_parity.py", f"{out}/ai/fgo_sim_token_v1_best.onnx"]),
        ("Parties to compare the app with", ["-m", "harness.port_decks", "samples", f"{compared}/decks"]),
    ]


def run(arguments: list[str]) -> None:
    # Korean Windows could not print Japanese names otherwise
    subprocess.run([sys.executable, "-X", "utf8", *arguments], cwd=ROOT, check=True)


def fetch_wars() -> None:
    """The battles of chapters that are new in Korea. `harness.missions` has downloaded the list of them."""
    from .missions import MAIN_WARS

    known = [war["id"] for war in _json(CACHE / "nice_war.json") if war["id"] in MAIN_WARS]
    missing = new_wars(known, ROOT / "data" / "story_quests")
    if missing:
        run(["scripts/build_story_db.py", "--wars", *map(str, missing)])
    else:
        print("no new chapter")


def update(assets: Path, start: int = 1) -> None:
    source = upstream()
    CACHE.mkdir(parents=True, exist_ok=True)
    wanted = [(region, "nice_servant", servants_of(region)) for region in ("KR", "NA", SERVER_WITH_ALL)]
    wanted += [(SERVER_WITH_ALL, name, CACHE / f"{name}.json") for name in ("nice_equip", "NiceClassRelation", "NiceClassAttackRate")]
    for region, name, file in wanted:
        if start == 1 or not file.exists():
            print(f"Downloading {name} of {region} ...", flush=True)
            request = urllib.request.Request(f"{API}/export/{region}/{name}.json", headers={"User-Agent": AGENT})
            with urllib.request.urlopen(request, timeout=300) as answer:
                file.write_bytes(answer.read())
    todo = steps(assets)
    for number, (title, arguments) in enumerate(todo, 1):
        if number < start:
            continue
        print(f"[{number}/{len(todo)}] {title}", flush=True)
        try:
            run(arguments)
        except subprocess.CalledProcessError as error:
            raise SystemExit(f"This step went wrong. After it is repaired, go on with: update --from {number}") from error
    for file in sorted((ROOT / "harness" / "assets" / "story").glob("war_*.json")):
        (assets / "story" / file.name).write_bytes(content(file))
    stamp = _json(assets / STAMP) if (assets / STAMP).exists() else {}
    write_stamp(assets, {**stamp, "source": source})


# -- pack ------------------------------------------------------------------------------------------
def content(file: Path) -> bytes:
    """Git may have changed the ends of the lines on this PC, which must not count as a change."""
    data = file.read_bytes()
    return data.replace(b"\r\n", b"\n") if file.suffix == ".json" else data


def files_of(assets: Path) -> dict[str, bytes]:
    found = {file.relative_to(assets).as_posix(): content(file) for pattern in CONTENTS for file in assets.glob(pattern)}
    if missing := [name for name in NEEDED if name not in found]:
        raise SystemExit(f"Not in {assets}: {', '.join(missing)}")
    return dict(sorted(found.items()))


def digest(files: dict[str, bytes]) -> str:
    total = hashlib.sha256()
    for name, data in files.items():
        total.update(f"{name}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return total.hexdigest()


def counts_of(files: dict[str, bytes]) -> dict[str, int]:
    catalog, japan = (json.loads(files[name]) for name in ("account/catalog.json", JAPAN))

    def in_japan(kind: str) -> int:
        """All cards there, so that one that comes to Korea doesn't count as new again"""
        return len({row[0] for row in (*catalog[kind], *japan[kind])})

    return {
        "서번트": len(catalog["servants"]),
        "개념예장": len(catalog["ces"]),
        "스토리 전투": sum(len(json.loads(data)["battles"]) for name, data in files.items() if name.startswith("story/")),
        "프리 퀘스트": sum(len(place["quests"]) for war in json.loads(files["quests/free_quests.json"]) for place in war["places"]),
        "일본 서버의 서번트": in_japan("servants"),
        "일본 서버의 개념예장": in_japan("ces"),
    }


def summary(old: dict[str, int], new: dict[str, int]) -> str:
    """What the player reads beside the button"""
    more = [f"{name} {new[name] - old[name]}개" for name in new if new[name] > old.get(name, new[name])]
    return f"{', '.join(more)} 추가" if more else "서번트와 퀘스트 정보를 바로잡음"


def next_version(last: int, today: date) -> int:
    """Year, month, day, and two digits for the case that there is another one on the same day"""
    return max(int(f"{today:%Y%m%d}01"), last + 1)


def write_stamp(assets: Path, stamp: dict[str, Any]) -> None:
    (assets / STAMP).write_text(json.dumps(stamp, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def pack(assets: Path, out: Path, note: str = "", today: date | None = None) -> dict[str, Any] | None:
    """Returns what is in `version.json`, or `None` if all files are those of the last version"""
    files = files_of(assets)
    old = _json(assets / STAMP) if (assets / STAMP).exists() else {}
    now = {"content": digest(files), "counts": counts_of(files)}
    if old.get("content") == now["content"] and old.get("schema") == SCHEMA:
        return None
    version = next_version(old.get("version", 0), today or date.today())
    write_stamp(assets, {"schema": SCHEMA, "version": version, **now, "source": old.get("source", {})})

    out.mkdir(parents=True, exist_ok=True)
    file = out / f"game-data-{version}.zip"
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in (files | {STAMP: content(assets / STAMP)}).items():
            archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    data = file.read_bytes()
    offer = {"schema": SCHEMA, "version": version, "file": file.name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
             "summary": note or summary(old.get("counts", {}), now["counts"])}
    (out / VERSION).write_text(json.dumps(offer, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return offer


# -- publish ---------------------------------------------------------------------------------------
def gh(*arguments: str) -> bool:
    return subprocess.run(["gh", *arguments, "--repo", REPOSITORY]).returncode == 0


def publish(out: Path, github: Callable[..., bool] = gh) -> None:
    """The zip first, and what points to it only when it is there, so that no app ever finds half of it"""
    if not (out / VERSION).exists():
        raise SystemExit("There is nothing to publish. Run `pack` first")
    offer = _json(out / VERSION)
    file = out / offer["file"]
    if not re.fullmatch(r"game-data-\d{10}\.zip", offer["file"]) or hashlib.sha256(file.read_bytes()).hexdigest() != offer["sha256"]:
        raise SystemExit(f"{file} is not what {VERSION} says. Run `pack` again")
    if not github("release", "view", TAG, "--json", "tagName") and not github(
            "release", "create", TAG, "--title", "게임 데이터", "--latest=false",
            "--notes", "라플라스 앱이 받아 쓰는 게임 데이터입니다. 앱의 ‘받기’ 버튼으로 받습니다."):
        raise SystemExit("GitHub did not take the release")
    for part in (file, out / VERSION):
        if not github("release", "upload", TAG, str(part), "--clobber"):
            raise SystemExit(f"GitHub did not take {part.name}")
    print(f"Version {offer['version']} is on GitHub")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("status", "update", "wars", "pack", "publish"))
    parser.add_argument("--from", type=int, default=1, dest="start", help="with update: the number of the step to go on with")
    parser.add_argument("--note", default="", help="with pack: what the player reads instead of what was added")
    parser.add_argument("--exit-code", action="store_true", help="with status: 1 if there is something new")
    args = parser.parse_args(argv)
    if args.command == "status":
        is_new = status(ASSETS)
        print("There is something new" if is_new else "Nothing is new")
        return int(is_new and args.exit_code)
    if args.command == "update":
        update(ASSETS, args.start)
    elif args.command == "wars":
        fetch_wars()
    elif args.command == "publish":
        publish(OUT)
    elif offer := pack(ASSETS, OUT, args.note):
        print(f"Version {offer['version']}: {offer['size'] / 1e6:.1f} MB, {offer['summary']}: {OUT}")
    else:
        print("All files are those of the last version")
    return 0


if __name__ == "__main__":
    sys.exit(main())
