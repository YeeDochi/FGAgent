"""The command codes of the Korean server for the Android app: their icons and names.

    python -m harness.port_codes        # downloads what is missing (about 25 KB each) from Atlas Academy

The names come from the data of the engine (`chaldeas/data`). The app looks for the icons on the command cards in the
details of a servant (`CodeReader.kt`), so they are as large as there, on a screen that is 1080 pixels high.
"""
from __future__ import annotations

import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .face_cache import DEFAULT_DIR, WORKERS, _get

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "chaldeas" / "data"
OUT = ROOT / "android" / "app" / "src" / "main" / "assets"
URL = "https://static.atlasacademy.io/JP/CommandCodes/c_{}.png"
SIZE = 56


def codes() -> dict[int, tuple[int, str]]:
    """Collection number -> (id, Korean name) of all codes that are out in Korea."""
    out, names = set(), {}
    for file in ("mappingData.3.json", "mappingPatch.json"):  # the patch is newer
        data = json.loads((DATA / file).read_text(encoding="utf-8"))
        out |= set(data["cc_release"].get("KR", []))
        names |= {jp: name["KR"] for jp, name in data["cc_names"].items() if name.get("KR")}
    rows = json.loads((DATA / "commandCodes.json").read_text(encoding="utf-8"))
    return {r["collectionNo"]: (r["id"], names.get(r["name"], r["name"])) for r in rows if r["id"] in out}


def icon(picture: np.ndarray) -> np.ndarray:
    """As large as on a card. Black is what is transparent, so what is black in the icon is a little brighter."""
    alpha = picture[:128, :128, 3:].astype(np.float32) / 255
    small = cv2.resize(np.dstack([picture[:128, :128, :3] * alpha, alpha]), (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    colors = np.clip(small[..., :3] / np.maximum(small[..., 3:], 1e-3), 1, 255).round().astype(np.uint8)
    colors[small[..., 3] <= 0.9] = 0
    return colors


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(prog="python -m harness.port_codes", description=__doc__.splitlines()[0]).parse_args(argv)
    known, cache, pictures = codes(), DEFAULT_DIR / "kr" / "codes", OUT / "Kr" / "command_codes"
    cache.mkdir(parents=True, exist_ok=True)

    def load(number: int) -> np.ndarray:
        code = known[number][0]
        file = cache / f"{code}.png"
        if not file.is_file():
            data = _get(URL.format(code))
            if data is None:
                raise FileNotFoundError(URL.format(code))
            file.write_bytes(data)
        return icon(cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED))

    with ThreadPoolExecutor(WORKERS) as pool:
        icons = dict(zip(known, pool.map(load, known), strict=True))
    shutil.rmtree(pictures, ignore_errors=True)
    pictures.mkdir(parents=True)
    for number, picture in icons.items():
        (pictures / f"{number}.png").write_bytes(cv2.imencode(".png", picture)[1].tobytes())
    names = {str(n): name for n, (_, name) in sorted(known.items())}
    (OUT / "account" / "command_codes.json").write_text(json.dumps(names, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(f"{len(icons)} command codes")


if __name__ == "__main__":
    main()
