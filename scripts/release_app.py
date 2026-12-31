"""Checks the release of the app, and puts it on GitHub.

    python scripts/release_app.py check     # is the built file really the one that may go out?
    python scripts/release_app.py publish   # only when the user says so. From then on, everybody can download it

docs/RELEASE.md has all steps. The key and its password belong to the user: nothing here asks for them.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APK = ROOT / "android/laplace/build/outputs/apk/release/laplace-release.apk"
PROPERTIES = ROOT / "android/gradle.properties"
REPOSITORY = "YeeDochi/Laplace"
APP_ID = "io.github.yeedochi.laplace"
ABIS = {"arm64-v8a"}
# Of the certificate, SHA-256. Every phone has it from the first release, and takes no update that was signed with another key
SIGNER = "275e62e37e9bde97b4176b23df8fa536119292614769c0554d7f55da88217ec8"
DATA_TAG = "game-data"  # where the app looks, for newer data as well
OFFER = "app.json"


def version() -> tuple[str, int]:
    """The name, and the number that comes of it in `laplace/build.gradle.kts`"""
    found = re.search(r"^laplace\.version=(\d{1,3})\.(\d{1,2})\.(\d{1,2})$", PROPERTIES.read_text(encoding="utf-8"), re.M)
    if not found:
        raise SystemExit(f"{PROPERTIES.name} has no laplace.version with three parts")
    major, minor, patch = map(int, found.groups())
    return f"{major}.{minor}.{patch}", major * 10_000 + minor * 100 + patch


def problems(badging: str, certificates: str, name: str, code: int) -> list[str]:
    """@param badging what `aapt2 dump badging` says, and `certificates` = `apksigner verify --print-certs`"""
    out = []
    package = re.search(r"^package: name='([^']*)' versionCode='([^']*)' versionName='([^']*)'", badging, re.M)
    if not package:
        return ["This is no app"]
    if package[1] != APP_ID:
        out.append(f"The app ID is {package[1]} instead of {APP_ID}")
    if (package[2], package[3]) != (str(code), name):
        out.append(f"It is version {package[3]} ({package[2]}) instead of {name} ({code})")
    if "application-debuggable" in badging:
        out.append("It can be debugged")
    abis = set(re.findall(r"'([^']+)'", next((row for row in badging.splitlines() if row.startswith("native-code:")), "")))
    if abis != ABIS:
        out.append(f"It is for {sorted(abis)} instead of {sorted(ABIS)}")
    signers = re.findall(r"certificate SHA-256 digest: (\w+)", certificates)
    if not signers:
        out.append("It is not signed")
    elif signers != [SIGNER]:
        out.append(f"It is signed with another key than the releases before: {signers}")
    return out


def _tools(environment: Mapping[str, str] = os.environ) -> Path:
    folders = sorted(Path(environment.get("ANDROID_HOME", ""), "build-tools").glob("*.*.*"), key=lambda f: [int(n) for n in re.findall(r"\d+", f.name)])
    if not folders:
        raise SystemExit("ANDROID_HOME is not set, or has no build-tools")
    return folders[-1]


def _say(*command: str | Path) -> str:
    done = subprocess.run([str(part) for part in command], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return done.stdout


def check(apk: Path = APK) -> tuple[str, int]:
    if not apk.exists():
        raise SystemExit(f"{apk} is not there. Without the key it is called laplace-release-unsigned.apk")
    name, code = version()
    tools = _tools()
    java = Path(os.environ["JAVA_HOME"], "bin", "java") if "JAVA_HOME" in os.environ else "java"
    certificates = _say(java, "-jar", tools / "lib" / "apksigner.jar", "verify", "--print-certs", apk)
    wrong = problems(_say(tools / "aapt2", "dump", "badging", apk), certificates, name, code)
    if wrong:
        raise SystemExit("It must not go out:\n  " + "\n  ".join(wrong))
    print(f"Laplace {name} ({code}), {apk.stat().st_size / 1e6:.0f} MB, is ready")
    return name, code


def gh(*arguments: str) -> bool:
    return subprocess.run(["gh", *arguments, "--repo", REPOSITORY]).returncode == 0


def publish(apk: Path, name: str, code: int, notes: Path, github: Callable[..., bool] = gh) -> None:
    """The app first, and what tells the other phones of it only when it is there"""
    tag = f"v{name}"
    if github("release", "view", tag, "--json", "tagName"):
        raise SystemExit(f"{tag} is out already. Raise laplace.version")
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder, f"Laplace-{name}.apk")
        file.write_bytes(apk.read_bytes())
        if not github("release", "create", tag, str(file), "--title", f"Laplace {name}", "--notes-file", str(notes), "--target", "main",
                      "--prerelease"):
            raise SystemExit("GitHub did not take the release")
        offer = Path(folder, OFFER)
        offer.write_text(json.dumps({"code": code, "name": name}) + "\n", encoding="utf-8", newline="\n")
        if not github("release", "upload", DATA_TAG, str(offer), "--clobber"):
            raise SystemExit(f"{tag} is out, but no app is told of it: {OFFER} is not in {DATA_TAG}")
    print(f"{tag} is on GitHub")


def _is_main() -> bool:
    """Whether what was built here is what everybody sees on GitHub"""
    def git(*arguments: str) -> str:
        return _say("git", "-C", ROOT, *arguments).strip()

    git("fetch", "-q", "origin")
    return git("rev-parse", "HEAD") == git("rev-parse", "origin/main") and not git("status", "--porcelain", "--untracked-files=no")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "publish"))
    parser.add_argument("--apk", type=Path, default=APK)
    args = parser.parse_args(argv)
    name, code = check(args.apk)
    if args.command == "publish":
        notes = ROOT / "docs" / "releases" / f"{name}.md"
        if not notes.exists():
            raise SystemExit(f"{notes} is missing: what is new, for those who download it")
        if not _is_main():
            raise SystemExit("This is not origin/main, or something is not committed")
        publish(args.apk, name, code, notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
