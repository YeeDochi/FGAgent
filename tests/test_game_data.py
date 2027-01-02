"""The bundle of game data that installed apps download."""
import hashlib
import importlib.util
import json
import re
import zipfile
from datetime import date
from pathlib import Path

import pytest

from harness import game_data as gd

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "android/app/src/main/java/io/github/fate_grand_automata/data/GameDataStore.kt"
TODAY = date(2026, 12, 28)


@pytest.fixture
def assets(tmp_path):
    folder = tmp_path / "assets"
    for name in (*gd.NEEDED, "story/war_100.json", "ai/net.onnx", "Kr/banners/100.png", "Kr/start_quest.png"):
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(name.encode())
    write(folder, "account/catalog.json", {"servants": [[1], [2]], "ces": [[1]]})
    write(folder, gd.JAPAN, {"servants": [[2], [3]], "ces": [[7]]})
    write(folder, "quests/free_quests.json", [{"places": [{"quests": [1, 2]}, {"quests": [3]}]}])
    write(folder, "story/war_100.json", {"battles": [1]})
    return folder


def write(folder, name, data):
    (folder / name).write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")


def test_pack(assets, tmp_path):
    out = tmp_path / "out"
    offer = gd.pack(assets, out, today=TODAY)

    file = out / "game-data-2026122801.zip"
    assert offer == json.loads((out / gd.VERSION).read_text(encoding="utf-8"))
    assert (offer["version"], offer["file"], offer["size"]) == (2026122801, file.name, file.stat().st_size)
    assert offer["sha256"] == hashlib.sha256(file.read_bytes()).hexdigest()
    with zipfile.ZipFile(file) as archive:
        names = archive.namelist()
        assert json.loads(archive.read(gd.STAMP))["version"] == 2026122801
    # Pictures of buttons come with the app only
    assert set(names) == {*gd.NEEDED, "story/war_100.json", "ai/net.onnx", "Kr/banners/100.png", gd.STAMP}


def test_a_version_only_if_something_is_different(assets, tmp_path):
    gd.pack(assets, tmp_path, today=TODAY)
    assert gd.pack(assets, tmp_path, today=TODAY) is None
    # Git writes other ends of lines on some computers
    story = assets / "story/war_100.json"
    story.write_bytes(story.read_bytes().replace(b"\n", b"\r\n"))
    assert gd.pack(assets, tmp_path, today=TODAY) is None

    write(assets, "account/catalog.json", {"servants": [[1], [2], [3]], "ces": [[1]]})
    offer = gd.pack(assets, tmp_path, today=TODAY)
    # Japan had that one before
    assert (offer["version"], offer["summary"]) == (2026122802, "서번트 1개 추가")

    write(assets, gd.JAPAN, {"servants": [[2], [3], [4]], "ces": [[7]]})
    offer = gd.pack(assets, tmp_path, today=TODAY)
    assert (offer["version"], offer["summary"]) == (2026122803, "일본 서버의 서번트 1개 추가")


def test_the_version_never_goes_back():
    assert gd.next_version(0, TODAY) == 2026122801
    assert gd.next_version(2026122801, TODAY) == 2026122802
    assert gd.next_version(2027010101, TODAY) == 2027010102


def test_a_file_is_missing(assets, tmp_path):
    (assets / "decks/story.json").unlink()
    with pytest.raises(SystemExit, match="decks/story.json"):
        gd.pack(assets, tmp_path)


def test_publish_shows_the_version_last(assets, tmp_path):
    gd.pack(assets, tmp_path, today=TODAY)
    calls = []

    def github(*arguments):
        calls.append(arguments)
        return True

    gd.publish(tmp_path, github)
    assert [Path(c[3]).name for c in calls if c[1] == "upload"] == ["game-data-2026122801.zip", gd.VERSION]

    calls.clear()
    with pytest.raises(SystemExit):
        gd.publish(tmp_path, lambda *a: calls.append(a) or a[1] != "upload")
    assert not any(c[-2].endswith(gd.VERSION) for c in calls)


def test_publish_takes_only_what_was_packed(assets, tmp_path):
    with pytest.raises(SystemExit, match="nothing"):
        gd.publish(tmp_path, lambda *a: pytest.fail("not asked"))
    gd.pack(assets, tmp_path, today=TODAY)
    (tmp_path / "game-data-2026122801.zip").write_bytes(b"other")
    with pytest.raises(SystemExit, match="pack"):
        gd.publish(tmp_path, lambda *a: pytest.fail("not asked"))


def test_status(assets, monkeypatch):
    monkeypatch.setattr(gd, "upstream", lambda: {"KR": "a", "NA": "b"})
    assert gd.status(assets)
    gd.write_stamp(assets, {"source": {"KR": "a", "NA": "b"}})
    assert not gd.status(assets)


def test_new_wars(tmp_path):
    (tmp_path / "war_100.json.gz").write_bytes(b"")
    assert gd.new_wars([101, 100, 300], tmp_path) == [101, 300]


def test_the_scripts_of_the_update_are_there():
    for title, (first, *rest) in gd.steps(gd.ASSETS):
        found = importlib.util.find_spec(rest[0]) if first == "-m" else (ROOT / first).exists()
        assert found, title


def test_the_app_takes_every_file_of_the_bundle():
    code = STORE.read_text(encoding="utf-8")
    allowed = [re.compile(p) for p in re.findall(r'"""(.+?)"""', code[code.index("private val PATHS"):])]
    names = [*gd.files_of(gd.ASSETS), gd.STAMP]

    assert len(allowed) == 14
    assert [n for n in names if not any(p.fullmatch(n) for p in allowed)] == []
    assert f"const val SCHEMA = {gd.SCHEMA}\n" in code.replace("\r\n", "\n")


def test_every_model_of_the_app_has_a_name():
    """The app shows a model by the name that belongs to its file. A new model needs a line in ai/models.json."""
    known = {model["sha256"]: model for model in json.loads((gd.ASSETS / "ai/models.json").read_text(encoding="utf-8"))}
    for file in sorted((gd.ASSETS / "ai").glob("*.onnx")):
        sha = hashlib.sha256(file.read_bytes()).hexdigest()
        assert sha in known, f"Write into ai/models.json what {file.name} is: {sha}"
    for model in known.values():
        assert model["model"] in ("라플라스", "시바", "트리스메기스투스") and model["version"]
        date.fromisoformat(model["date"])
