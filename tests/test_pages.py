"""The pages of the app."""
import json
import re
from pathlib import Path

ASSETS = Path(__file__).parents[1] / "android/app/src/main/assets"
UI, CATALOG = ASSETS / "laplace", ASSETS / "account/catalog.json"


def test_the_pages_are_where_the_app_has_them():
    assert {"index.html", "app.js", "app.css"} <= {page.name for page in UI.iterdir()}


def test_every_class_has_its_icon_and_name():
    names = re.search(r"const CLASSES = \{(.*?)\};", (UI / "app.js").read_text(encoding="utf-8"), re.S)[1]
    named = set(re.findall(r"(\w+): \"", names))
    assert {path.stem.removeprefix("class-") for path in UI.glob("class-*.png")} == named | {"all", "extra"}
    # The pages take every kind of Beast for the same class
    servants = json.loads(CATALOG.read_text(encoding="utf-8"))["servants"]
    assert {re.sub("^beast.*", "beast", servant[2]) for servant in servants} <= named
