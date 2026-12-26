"""Copies the controller's pages (`harness/ui`) into the Android app, which shows the same ones.

    python -m harness.port_ui OUT        (OUT: android/app/src/main/assets/laplace)

There is one source for the screens of both: change them here, then run this. In the app `LaplaceApi.kt` answers the calls
of the pages, as `harness/app.py` does on the PC.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from .app import UI

LEFT_OUT = {".webmanifest"}  # for installing the page from a browser


def copy_pages(out: Path) -> list[str]:
    """Names of the files that were new or different. Files that the pages no longer have are removed."""
    out.mkdir(parents=True, exist_ok=True)
    pages = {p.name: p for p in UI.iterdir() if p.is_file() and p.suffix not in LEFT_OUT}
    for old in out.iterdir():
        if old.is_file() and old.name not in pages:
            old.unlink()
    changed = []
    for name, page in sorted(pages.items()):
        if not (out / name).is_file() or (out / name).read_bytes() != page.read_bytes():
            shutil.copyfile(page, out / name)
            changed.append(name)
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy the controller's pages into the Android app")
    parser.add_argument("out", type=Path, help="app/src/main/assets/laplace of the app")
    changed = copy_pages(parser.parse_args().out)
    print("Copied: " + ", ".join(changed) if changed else "Nothing has changed")


if __name__ == "__main__":
    main()
