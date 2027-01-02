"""Pictures of servants and craft essences from Atlas Academy, kept in a local folder to recognise the icons of the game's lists.

    python -m harness.face_cache            # download what is missing, about 4,000 small images

The pictures belong to the game, so the folder is not committed. Each servant has one face per ascension stage and one
per costume, because the list shows whichever the player has set.
"""
from __future__ import annotations

import argparse
import json
import logging
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger("harness")

INDEX_URL = "https://api.atlasacademy.io/export/{region}/basic_servant.json"
CE_URL = "https://api.atlasacademy.io/export/{region}/basic_equip.json"
MATERIAL_URL = "https://api.atlasacademy.io/basic/{region}/svt/search?type={kind}"
MATERIALS = ("combineMaterial", "statusUp")  # embers, and Fou that raise ATK or HP
FACE_URL = "https://static.atlasacademy.io/{region}/Faces/{name}"
DEFAULT_DIR = Path(__file__).resolve().parent.parent / "harness_cache"
STAGES = 4  # ascension faces: 0 = first art to 3 = final art
WORKERS = 6
ATTEMPTS = 5
PNG_MAGIC = b"\x89PNG"
MORE = "moreFaces"  # in our copy of the index, see `with_more`


# Mash in the armour that she wears since the second part of the story
ORTENAUS = {f"f_{n}.png" for n in (8001400, 8001500, 8001510, 8001900, 8002000)}


@dataclass(frozen=True)
class Face:
    collection_no: int  # 0 = a material
    name: str
    class_name: str
    rarity: int
    file: str  # e.g. "f_1001000.png"
    is_bond: bool = False  # a craft essence that a servant gives at bond level 10. The game does not count it on the tab of its list

    @property
    def spec(self) -> str:
        """For `find_servant`. Mash fights with other skills since the second part of the story."""
        return "mash_base" if self.collection_no == 1 and self.file not in ORTENAUS else str(self.collection_no)


def _get(url: str) -> bytes | None:
    """The body, or None if there is no such file. Retries, because the server answers 503 now and then."""
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "python-client"})
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                return None
            error: Exception = exc
        except OSError as exc:
            error = exc
        time.sleep(1.5 ** attempt)
    raise OSError(f"{url}: {error}")


def faces_of(index: list[dict[str, Any]]) -> list[Face]:
    """Every face that the index of Atlas Academy leads to. Bosses that cannot be owned are left out."""
    out = []
    for row in index:
        if row["type"] not in ("normal", "heroine") or not row["collectionNo"]:
            continue
        files = [f"f_{row['id']}{stage}.png" for stage in range(STAGES)]
        files += [f"f_{c['battleCharaId']}0.png" for c in (row.get("costume") or {}).values()]
        files += row.get(MORE, [])
        out += [Face(row["collectionNo"], row["name"], row["className"], row["rarity"], f) for f in dict.fromkeys(files)]
    return out


def with_more(index: list[dict[str, Any]], servants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The index with the portraits that only the long list of `servants` names. 467 (François Prelati) is two people, and the game
    shows both on one card."""
    more = {s["id"]: [url.rsplit("/", 1)[1] for kind, urls in s["extraAssets"]["faces"].items() if kind not in ("ascension", "costume")
                      for url in urls.values()] for s in servants}
    return [row | {MORE: files} if (files := more.get(row["id"])) else row for row in index]


def materials_of(index: list[dict[str, Any]]) -> list[Face]:
    return [Face(0, row["name"], row["className"], row["rarity"], row["face"].rsplit("/", 1)[1]) for row in index]


def _is_bond(row: dict[str, Any]) -> bool:
    """`flag` is only the first one that Atlas Academy knows, and for 2533 (約束の未来へ) it is "unknown"."""
    return "svtEquipFriendShip" in (row.get("flag"), *row.get("flags", ()))


def ces_of(index: list[dict[str, Any]]) -> list[Face]:
    """All craft essences, also those that only give experience."""
    return [Face(row["collectionNo"], row["name"], "", row["rarity"], row["face"].rsplit("/", 1)[1], _is_bond(row))
            for row in index if row["collectionNo"]]


INDEXES = {"servants": ("basic_servant.json", faces_of), "materials": ("materials.json", materials_of),
           "ces": ("basic_equip.json", ces_of)}


def load_faces(folder: str | Path = DEFAULT_DIR, region: str = "KR", *, kind: str = "servants") -> list[tuple[Face, Path]]:
    """The faces of one `kind` of INDEXES in the cache, with their files. Raises FileNotFoundError if nothing was
    downloaded yet."""
    root = Path(folder) / region.lower()
    file, parse = INDEXES[kind]
    index = root / file
    if not index.is_file():
        raise FileNotFoundError(f"{index} is missing. Download it with: python -m harness.face_cache")
    faces = parse(json.loads(index.read_text(encoding="utf-8")))
    return [(f, p) for f in faces if (p := root / "faces" / f.file).is_file()]


def update(folder: str | Path = DEFAULT_DIR, region: str = "KR", *, retry: bool = False) -> tuple[int, int, list[str]]:
    """Refresh the index and download the faces that are missing. Returns (new, already there, not on the server).

    `retry` also asks again for the pictures that the server did not have before."""
    root = Path(folder) / region.lower()
    (root / "faces").mkdir(parents=True, exist_ok=True)
    faces = []
    for file, parse in INDEXES.values():
        if file == "materials.json":
            urls = [MATERIAL_URL.format(region=region, kind=kind) for kind in MATERIALS]
        else:
            urls = [(CE_URL if file == "basic_equip.json" else INDEX_URL).format(region=region)]
        rows = [row for url in urls for row in json.loads(_get(url) or "[]")]
        if not rows:
            raise OSError(f"Atlas Academy has no {file} for {region}")
        # `harness.game_data update` gets it before
        if file == "basic_servant.json" and (long := Path(folder) / "atlas" / f"nice_servant_{region}.json").is_file():
            rows = with_more(rows, json.loads(long.read_text(encoding="utf-8")))
        (root / file).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        faces += parse(rows)
    # Costume entries that only change the figure in battle have no portrait. They are asked for once.
    absent_file = root / "absent.json"
    absent = set(json.loads(absent_file.read_text(encoding="utf-8"))) if absent_file.is_file() and not retry else set()
    wanted = [f for f in faces if f.file not in absent and not (root / "faces" / f.file).is_file()]

    def fetch(face: Face) -> bool:
        data = _get(FACE_URL.format(region=region, name=face.file))
        if data is None or not data.startswith(PNG_MAGIC):
            return False
        part = root / "faces" / f"{face.file}.part"
        part.write_bytes(data)
        part.replace(root / "faces" / face.file)  # never leaves half a picture behind
        return True

    with ThreadPoolExecutor(WORKERS) as pool:
        done = list(pool.map(fetch, wanted))
    absent |= {f.file for f, ok in zip(wanted, done) if not ok}
    absent_file.write_text(json.dumps(sorted(absent)), encoding="utf-8")
    here = sum((root / "faces" / f.file).is_file() for f in faces)
    return sum(done), here - sum(done), sorted(absent)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download the servant portraits for the roster scanner")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--region", default="KR", choices=("KR", "NA", "JP"))
    parser.add_argument("--retry-absent", action="store_true", help="ask again for pictures the server did not have")
    args = parser.parse_args()
    new, old, missing = update(args.dir, args.region, retry=args.retry_absent)
    print(f"New: {new}, already there: {old}, not on the server: {len(missing)}")


if __name__ == "__main__":
    main()
