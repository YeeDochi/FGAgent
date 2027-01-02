"""What is left in `harness` makes the files of the app and checks its logs. Playing the game is the work of the app alone, so the
modules that did it here must not come back, and nothing may still ask for one of them."""
import ast
import importlib
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
STAYS = {
    # The files of the app
    "game_data", "data_page", "missions", "side_quests", "story_battles", "materials", "face_cache", "support_ces", "port_account", "port_buffs",
    "atlas_cards", "japan",
    "port_codes", "port_decks", "port_growth", "port_menus", "app_account", "draw_circles", "draw_ui",
    # What the app is compared with, and the readers of screens that this needs
    "account_scan", "battle_names", "battle_ocr", "figures", "geometry", "growth", "item_list", "locations", "mock_battle", "mystic_codes",
    "party_cards", "party_plan", "party_reader", "quest_row", "roster_scanner", "spirit_list", "story_party", "support_pick", "vision",
    # Checks of the app
    "checks", "checks.__main__", "checks.missed", "checks.play", "checks.run_log", "device",
}


def modules() -> dict[str, Path]:
    folder = ROOT / "harness"
    names = {path: ".".join(path.relative_to(folder).with_suffix("").parts) for path in folder.rglob("*.py")}
    return {name.removesuffix(".__init__"): path for path, name in names.items() if name != "__init__"}


def test_the_list_is_complete():
    """Whoever adds a module says here what it is for."""
    assert set(modules()) == STAYS


def test_all_of_them_can_be_imported():
    code = "import importlib, sys\nfor name in sys.argv[1:]: importlib.import_module('harness.' + name)"
    done = subprocess.run([sys.executable, "-c", code, *sorted(modules())], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def is_there(module: str, name: str) -> bool:
    try:
        found = importlib.import_module(module)
    except ModuleNotFoundError:
        return False
    return not name or hasattr(found, name) or importlib.util.find_spec(f"{module}.{name}") is not None


@pytest.mark.parametrize("folder", ["harness", "server", "tests", "scripts"])
def test_no_import_of_what_is_gone(folder):
    """Also those inside of functions, which only fail when the function is used"""
    missing = []
    for path in (ROOT / folder).rglob("*.py"):
        package = path.relative_to(ROOT).parent.parts
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                asked = [(alias.name, "") for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = [*package[: len(package) + 1 - node.level], node.module] if node.level else [node.module]
                asked = [(".".join(filter(None, base)), alias.name) for alias in node.names]
            else:
                continue
            missing += [f"{path}: {module} {name}" for module, name in asked
                        if module.split(".")[0] in ("harness", "server") and not is_there(module, name)]
    assert missing == []


def test_the_package_itself_needs_nothing():
    """GitHub asks for the state of the game data without installing any package."""
    code = "import sys; sys.modules.update(dict.fromkeys(('numpy', 'cv2', 'torch', 'gymnasium', 'onnxruntime'))); import harness.game_data"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True).stderr == ""
