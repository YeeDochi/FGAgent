"""The pages of the controller in the Android app are the same files."""
from harness.app import UI
from harness.port_ui import copy_pages


def test_the_app_gets_the_same_pages(tmp_path):
    out = tmp_path / "laplace"
    assert {"index.html", "app.js", "app.css"} <= set(copy_pages(out))
    assert copy_pages(out) == []
    for page in out.iterdir():
        assert page.read_bytes() == (UI / page.name).read_bytes()


def test_only_what_changed_is_copied_and_what_is_gone_is_removed(tmp_path):
    copy_pages(tmp_path)
    (tmp_path / "app.js").write_text("old", encoding="utf-8")
    (tmp_path / "gone.js").write_text("old", encoding="utf-8")
    assert copy_pages(tmp_path) == ["app.js"]
    assert not (tmp_path / "gone.js").exists()
