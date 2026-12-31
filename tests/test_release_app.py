import json

import pytest

from scripts import release_app as release

GOOD = "package: name='io.github.yeedochi.laplace' versionCode='100' versionName='0.1.0' platformBuildVersionName='17'\nnative-code: 'arm64-v8a'\n"
SIGNED = f"Signer #1 certificate DN: CN=Laplace\nSigner #1 certificate SHA-256 digest: {release.SIGNER}\n"


def test_a_good_one():
    assert release.problems(GOOD, SIGNED, "0.1.0", 100) == []


@pytest.mark.parametrize("badging, certificates, word", [
    (GOOD.replace("yeedochi.laplace", "fate_grand_automata"), SIGNED, "app ID"),
    (GOOD.replace("'100'", "'99'"), SIGNED, "version"),
    (GOOD + "application-debuggable\n", SIGNED, "debugged"),
    (GOOD.replace("'arm64-v8a'", "'arm64-v8a' 'x86_64'"), SIGNED, "x86_64"),
    (GOOD, "", "not signed"),
    (GOOD, SIGNED.replace(release.SIGNER, "12ab"), "another key"),
    ("", SIGNED, "no app"),
])
def test_what_must_not_go_out(badging, certificates, word):
    [problem] = release.problems(badging, certificates, "0.1.0", 100)
    assert word in problem


def test_the_version_of_the_app():
    name, code = release.version()
    major, minor, patch = map(int, name.split("."))
    assert code == major * 10_000 + minor * 100 + patch > 0


@pytest.fixture
def files(tmp_path):
    apk, notes = tmp_path / "a.apk", tmp_path / "notes.md"
    apk.write_bytes(b"app")
    notes.write_text("new", encoding="utf-8")
    return apk, notes


def test_the_app_is_there_before_anybody_is_told(files):
    calls, offers = [], []

    def github(*arguments):
        calls.append(arguments[1:3])
        if arguments[1] == "upload":
            offers.append(json.loads(open(arguments[3], encoding="utf-8").read()))
        return arguments[1] != "view"

    release.publish(files[0], "0.1.1", 101, files[1], github)
    assert calls == [("view", "v0.1.1"), ("create", "v0.1.1"), ("upload", "game-data")]
    assert offers == [{"code": 101, "name": "0.1.1"}]


def test_nobody_is_told_of_what_is_not_there(files):
    calls = []
    with pytest.raises(SystemExit, match="did not take"):
        release.publish(files[0], "0.1.1", 101, files[1], lambda *a: calls.append(a[1]) or False)
    assert calls == ["view", "create"]


def test_the_same_version_goes_out_only_once(files):
    calls = []
    with pytest.raises(SystemExit, match="out already"):
        release.publish(files[0], "0.1.1", 101, files[1], lambda *a: calls.append(a[1]) or True)
    assert calls == ["view"]
