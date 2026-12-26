"""The controller app: what its screens show and do, as JSON, and a small local web server for it.

`App` knows nothing about HTTP. Its methods take and return JSON values, so that another shell, e.g. an Android app that
shows the same pages, can offer the same calls. `python -m harness.app` serves them together with the pages in `ui/`, which
have what is done between games: the account, mock battles and settings. Runs start from the button over the game (overlay.py).

The app never touches the game itself: it starts and stops the harness (`python -m harness ...`) as a separate process,
which follows the config and its policy.
"""
from __future__ import annotations

import argparse
import copy
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .account_scan import SIMULATED_CES, is_scanned
from .config import APPLES, SPENDABLE, STOPS, SUPPORT_TABS, BridgeConfig, Config, ConfigError, DelayConfig, parse_config
from .face_cache import DEFAULT_DIR, load_faces
from .item_list import item_names
from .mock_battle import EFFORT, quests, story_battles
from .party_setup import CE_COST, MASH, SERVANT_COST, SLOTS
from .roster_scanner import _collection_no, load_roster
from .vision import ASSETS

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.dashboard import HarnessBusy, HarnessRunner  # noqa: E402  (stands beside this package)

UI = Path(__file__).with_name("ui")
MAX_BODY = 64 * 1024
FACE_FILE = re.compile(r"f_\d+\.png")
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml",
         ".png": "image/png", ".webmanifest": "application/manifest+json"}


class AppError(ValueError):
    """What the user asked for cannot be done. The text is shown to them."""

    def __init__(self, text: str, status: int = 400) -> None:
        super().__init__(text)
        self.status = status


# -- the model ---------------------------------------------------------------------------------
def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/v1/health", timeout=1.5) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


class ModelServer:
    """`bridge_server.py`, started when a run wants the model and nobody serves it. One that others started is left alone."""

    def __init__(self, runner: HarnessRunner | None = None, answers: Callable[[str], bool] = _answers,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.runner, self._answers, self._sleep = runner or HarnessRunner({}), answers, sleep

    def ready(self, bridge: BridgeConfig) -> bool:
        """Whether the model can be asked. It takes a second to start."""
        if self._answers(bridge.url):
            return True
        at = urlsplit(bridge.url)
        if at.scheme != "http" or at.hostname not in ("127.0.0.1", "localhost"):
            return False  # it belongs on another machine
        self.runner.stop()  # one that hangs
        self.runner.commands["serve"] = ["-m", "server.bridge_server", "--port", str(at.port or 80),
                                         *(["--model", bridge.model] if bridge.model else []),
                                         *(["--api-key", bridge.api_key] if bridge.api_key else [])]
        self.runner.start("serve")
        for _ in range(20):
            self._sleep(0.5)
            if self._answers(bridge.url):
                return True
            if not self.runner.snapshot()["running"]:
                break
        return False

    def stop(self) -> None:
        self.runner.stop()


# -- settings ----------------------------------------------------------------------------------
def _switch(key: str, label: str, summary: str = "") -> dict[str, Any]:
    return {"key": key, "kind": "switch", "label": label, "summary": summary}


def _number(key: str, label: str, summary: str = "", low: int = 0, high: int = 999) -> dict[str, Any]:
    return {"key": key, "kind": "number", "label": label, "summary": summary, "min": low, "max": high}


def _delay(name: str, label: str, summary: str, low: float, high: float, unit: str = "초") -> dict[str, Any]:
    """Like FGA's Fine-tune, with its limits where it has the same delay."""
    return {"key": f"delays.{name}", "kind": "decimal", "label": label, "summary": summary, "min": low, "max": high,
            "step": 0.05 if unit == "배" or high <= 2 else 0.1, "unit": unit, "default": getattr(DelayConfig(), name)}


def _choice(key: str, label: str, options: dict[str, str], summary: str = "", many: bool = False) -> dict[str, Any]:
    return {"key": key, "kind": "choices" if many else "choice", "label": label, "summary": summary,
            "options": [{"value": v, "label": text} for v, text in options.items()]}


def _counts(key: str, label: str, options: dict[str, str], summary: str = "", high: int = 999) -> dict[str, Any]:
    """A number for each option. The value has only those above 0."""
    return {**_choice(key, label, options, summary), "kind": "counts", "min": 0, "max": high}


APPLE_NAMES = {"none": "사용 안 함", "bronze": "동 사과", "silver": "은 사과", "gold": "금 사과", "cobalt": "청 사과"}
CLASS_NAMES = {"all": "전체", "saber": "세이버", "archer": "아처", "lancer": "랜서", "rider": "라이더", "caster": "캐스터",
               "assassin": "어새신", "berserker": "버서커", "extra": "엑스트라", "mix": "믹스"}
SPEND_NAMES = {"ap": "AP", "embers": "종화", "qp": "QP", "materials": "재료 (영기재림, 스킬 강화)", "friend_points": "프렌드 포인트 (소환)",
               "saint_quartz_summons": "성정석 (소환에만. 11회에 30개)"}
# The settings that people change here, with the words of FGA where it has them. The others stay in the file. `place` says
# where: "overlay" is over the game when a run starts (overlay.py), "app" and "advanced" are the settings screen.
SETTINGS: list[dict[str, Any]] = [
    {"id": "run", "title": "이번 실행", "place": "overlay", "items": [
        _number("farm.runs", "반복 횟수", "0이면 AP가 떨어질 때까지 계속합니다"),
        _choice("farm.refill_apple", "사용할 사과", APPLE_NAMES, "성정석은 고를 수 없습니다"),
        _number("farm.max_refills", "최대 개수", "한 번 실행하는 동안 쓰는 수. 0이면 사과를 쓰지 않습니다"),
        _choice("policy.stop_on", "이럴 때 정지", {"new_ce": "처음 얻은 예장", "bond10": "인연 10 달성",
                                              "first_reward": "첫 클리어 보상"}, "그 전투의 보상까지 받고 멈춥니다", many=True)]},
    {"id": "support", "title": "서포트", "place": "app", "items": [
        _choice("support.class_tab", "클래스", {k: v for k, v in CLASS_NAMES.items() if k in SUPPORT_TABS}),
        {"key": "support.ces", "kind": "ces", "label": "개념예장", "summary": "이 중 하나를 낀 서포트만 고릅니다. 비워 두면 가리지 않습니다"},
        _switch("support.ces_mlb", "최대 한계돌파한 예장만", "위에서 고른 예장에 적용됩니다")]},
    {"id": "play", "title": "진행", "place": "app", "items": [
        _number("recommended_party", "추천 파티를 넣을 자리", "게임의 파티 번호(1~15). 이 자리에 있던 파티는 추천 파티로 바뀝니다", low=1, high=15),
        _switch("story.auto_party", "스토리에서 파티 자동 편성", "전투마다 AI가 프렌드와 내 서번트를 골라 위 자리에 넣고 출격합니다. 계정을 먼저 읽어 두어야 합니다"),
        _number("story.max_defeats", "스토리에서 지면 다시 도전", "한 전투에서 이 횟수까지, 철수하고 AI가 고른 대로 키우거나 모은 뒤 다시 도전합니다. 0이면 바로 멈춥니다",
                high=20),
        _choice("policy.spend", "AI가 스스로 써도 되는 것", SPEND_NAMES, "끈 것은 어떤 기능도 쓰지 않습니다", many=True),
        _number("farm.party", "사용할 파티", "출격 전에 이 번호로 바꿉니다. 0이면 게임에 떠 있는 파티를 그대로 씁니다", high=15),
        _switch("story.skip_cutscenes", "스토리 건너뛰기"),
        _switch("farm.decline_friend_request", "친구 신청 거절"),
        _counts("policy.keep_apples", "남겨 둘 사과", {k: v for k, v in APPLE_NAMES.items() if k != "none"},
                "남은 수가 여기에 닿으면 더 먹지 않고 멈춥니다")]},
    {"id": "delays", "title": "딜레이", "place": "advanced", "items": [
        _delay("multiplier", "딜레이 배율", "아래 값을 포함한 모든 대기 시간에 곱합니다. 높이면 느려지고, 낮추면 빨라지는 대신 화면을 잘못 읽을 수 있습니다",
               0.5, 2, "배"),
        _delay("before_turn", "턴 시작 전", "전투 화면이 보인 뒤 스킬을 쓰기 전", 0.05, 5),
        _delay("skill_target", "스킬 대상 고르기 전", "스킬을 누른 뒤 대상 서번트를 누르기 전", 0.05, 2),
        _delay("before_cards", "카드 뜨기 전", "공격 버튼을 누른 뒤 카드를 고르기 전", 0.05, 6),
        _delay("after_order_change", "오더 체인지 후", "", 0, 5),
        _delay("master_menu", "마스터 스킬 메뉴", "메뉴가 열리고 닫히는 시간", 0.05, 5),
        _delay("servant_details", "서번트 상세 정보", "INFO 탭을 누른 뒤 읽기 전", 0, 2),
        _delay("navigation", "화면 이동 후", "전투 밖에서 다른 화면을 연 뒤", 0.05, 6),
        _delay("poll", "화면 확인 간격", "짧으면 반응이 빠르고 PC가 더 바빠집니다", 0.05, 2)]},
    {"id": "judge", "title": "판단", "place": "advanced", "items": [
        _switch("bridge.lookahead", "앞 턴 내다보기", "모의전으로 몇 턴 앞까지 계산합니다. 느려집니다"),
        _switch("read_cards_first", "카드를 먼저 확인", "스킬을 쓰기 전에 커맨드 카드를 봅니다"),
        _switch("read_party_on_confirm", "출격 전에 파티 읽기", "보구 레벨과 어펜드 스킬을 화면에서 가져옵니다")]},
    {"id": "finding", "title": "서포트 찾기", "place": "advanced", "items": [
        _switch("support.auto_backtrack", "파티를 보고 클래스 정하기", "파티 화면을 먼저 읽고, 어울리는 클래스로 돌아와 고릅니다"),
        _switch("support.use_bridge_recommend", "모의전으로 추천받기", "위 기능이 켜져 있을 때 씁니다"),
        _switch("story.auto_pick_support", "스토리에서 서포트 자동 선택"),
        _number("support.max_scrolls", "스크롤 횟수", "목록을 갱신하기 전까지", high=50),
        _number("support.max_refreshes", "목록 갱신 횟수", high=50)]},
]
LOCKED = ["소환이 아닌 곳에 성정석 쓰기", "과금", "서번트·예장 매각", "성배", "전승결정", "컨티뉴"]
assert {o["value"] for g in SETTINGS for i in g["items"] if i["key"] == "policy.stop_on" for o in i["options"]} == set(STOPS)
assert set(APPLE_NAMES) == set(APPLES) and set(SPEND_NAMES) == set(SPENDABLE)
_ITEMS = {item["key"]: item for group in SETTINGS for item in group["items"]}


def _checked(item: dict[str, Any], value: Any) -> Any:
    kind = item["kind"]
    if kind == "ces":  # `App.change_settings` knows which there are
        if not isinstance(value, list) or not all(type(n) is int for n in value):
            raise AppError(f"{item['label']}: 쓸 수 없는 값입니다")
        return list(dict.fromkeys(value))
    if kind == "switch":
        ok = isinstance(value, bool)
    elif kind == "number":
        ok = type(value) is int and item["min"] <= value <= item["max"]
    elif kind == "decimal":
        ok = type(value) in (int, float) and item["min"] <= value <= item["max"]
        value = round(value, 2) if ok else value
    else:
        options = [o["value"] for o in item["options"]]
        if kind == "counts" and isinstance(value, dict):
            ok = all(k in options and type(n) is int and item["min"] <= n <= item["max"] for k, n in value.items())
            value = {o: value[o] for o in options if value.get(o)}
        elif kind == "choices" and isinstance(value, list):
            ok, value = all(v in options for v in value), [o for o in options if o in value]
        else:
            ok = kind == "choice" and value in options
    if not ok:
        raise AppError(f"{item['label']}: 쓸 수 없는 값입니다")
    return value


# -- what a run is doing ------------------------------------------------------------------------
TURN = re.compile(r"\[T(?:urn )?(\d+)(?: \|)? W(?:ave )?(\d+)/(\d+)\]")  # log level "quiet" has the short form
BATTLE_END = re.compile(r"\[END\] Battle(?: (\d+))? (finished|lost|stopped \((\w+)\)) in (\d+)T")
APPLE = re.compile(r"Used a refill \(\w+\), (\d+) of \d+")
STOPPED = re.compile(r"Stopped: (\w+) \(battles: (\d+), apples: (\d+)")
SAVED = re.compile(r"\[저장\] 파티 (\d+), 코스트 (\d+)/(\d+)")
ENDED = re.compile(r"\[대시보드\] 하네스 종료 \(코드 (-?\d+)\)")
# How a run ended, for people who never saw the config file. The rest is what the harness says itself
ENDINGS = {
    "done": "정한 횟수를 모두 마쳤습니다", "bond10": "인연 10이 된 서번트가 있어 멈췄습니다", "new_ce": "처음 얻은 예장이 있어 멈췄습니다",
    "first_reward": "첫 클리어 보상을 받아 멈췄습니다", "out_of_ap": "AP가 부족해 멈췄습니다", "max_turns": "전투가 너무 길어져 멈췄습니다",
    "max_steps": "한 번에 진행할 만큼 진행했습니다. 다시 시작하면 이어서 합니다",
    "too_hard": "전투에서 졌고, 지금 할 수 있는 강화로는 이기기 어려워 멈췄습니다",
    "not_allowed": "전투에서 졌습니다. 설정에서 종화, QP와 재료를 쓰도록 허락하면 서번트를 키워 다시 도전합니다",
    "raise_failed": "서번트를 강화하려 했는데 그대로라 멈췄습니다", "no_daily_quest": "종화, QP나 재료를 모을 요일 퀘스트를 찾지 못해 멈췄습니다",
    "support": "서포트를 직접 고른 뒤 다시 시작하세요", "friend_request": "친구 신청 화면에서 멈췄습니다. 직접 고르세요",
    "apples_kept": "사과가 남겨 두기로 한 수만큼 남았거나, 남은 수를 읽지 못해 멈췄습니다",
}

SCANS = ("scan", "update")  # read the account, and need no settings
# What the harness says when it cannot read the account -> what helps
TROUBLES = {
    "another account": "게임에 켜져 있는 계정이 저장된 계정과 달라서 멈췄습니다. 저장된 내용은 그대로입니다",
    "shows something else": "모르는 화면이라 멈췄습니다. 게임에서 터미널 화면을 띄우고 다시 눌러 주세요",
    "explanation on the screen does not close": "안내 창이 닫히지 않아 멈췄습니다. 창을 닫고 다시 눌러 주세요",
    "but the limit is": "추천 파티의 코스트가 게임의 한도를 넘어 넣지 않았습니다. 한도를 기억했으니 모의전을 다시 하면 거기에 맞춰 짭니다",
    "is not in the list": "추천 파티의 카드가 게임의 목록에 없어 넣지 않았습니다. 필터를 끄거나 계정을 다시 읽어 주세요",
    "slot of the support": "그 파티에서 서포트 자리를 찾지 못해 넣지 않았습니다",
    "three servants at the front": "전열을 채울 서번트가 모자라 넣지 않았습니다",
    "can only be read on a 16:9 screen": "화면 비율이 16:9(예: 1920x1080)일 때만 읽을 수 있습니다",
}


def progress(lines: list[str], before: dict[str, Any] | None = None) -> dict[str, Any]:
    """Battles, turn and apples of a run by what it printed, and how it ended. `before` fills in what scrolled away."""
    out = {"battles": 0, "turn": None, "wave": None, "waves": None, "apples": 0, "result": None, **(before or {})}
    asked, error, last = False, None, None
    for i, line in enumerate(lines):
        if m := TURN.search(line):
            out |= {"turn": int(m[1]), "wave": int(m[2]), "waves": int(m[3])}
        elif m := BATTLE_END.search(line):
            if m[2] == "finished":
                out["battles"] = max(out["battles"], int(m[1] or 1))
            out |= {"turn": None, "wave": None, "waves": None}
            last = "전투에서 졌습니다" if m[2] == "lost" else f"전투를 {m[4]}턴 만에 마쳤습니다" if m[2] == "finished" else ENDINGS.get(m[3])
        elif m := APPLE.search(line):
            out["apples"] = int(m[1])
        elif m := STOPPED.search(line):
            out |= {"battles": int(m[2]), "apples": int(m[3])}
            last = ENDINGS.get(m[1]) or (lines[i + 1] if i + 1 < len(lines) else m[1])
        elif m := SAVED.search(line):
            last = f"게임의 파티 {m[1]}에 넣었습니다 (코스트 {m[2]}/{m[3]})"
        elif line.startswith("Error: "):
            error = next((text for part, text in TROUBLES.items() if part in line), f"멈췄습니다: {line[7:]}")
        elif line.startswith("[대시보드] 정지 요청"):
            asked = True
        elif m := ENDED.search(line):
            out["result"] = "직접 멈췄습니다" if asked else error or last or ("끝났습니다" if m[1] == "0" else "예상하지 못한 문제로 멈췄습니다")
    return out


# -- the app -----------------------------------------------------------------------------------
class App:
    def __init__(self, config_path: str | Path, roster_path: str | Path | None = None,
                 faces_dir: str | Path = DEFAULT_DIR, runner: HarnessRunner | None = None,
                 planner: HarnessRunner | None = None, model: ModelServer | None = None) -> None:
        self.config_path = Path(config_path).resolve()
        self.roster_path = Path(roster_path).resolve() if roster_path else self.config_path.with_name("roster.json")
        self.faces_dir = Path(faces_dir)
        base = ["-m", "harness", "--config", str(self.config_path)]
        self.runner = runner or HarnessRunner({
            "battle": [*base, "run", "--execute"],
            "farm": [*base, "farm", "--execute"],
            "story": [*base, "story", "--execute", "--roster", str(self.roster_path)],
            "scan": [*base, "roster", "--scan", "--execute", "--file", str(self.roster_path)],
            "update": [*base, "roster", "--scan", "changes", "--execute", "--file", str(self.roster_path)],
        })
        self.model = model or ModelServer()
        self._mode, self._goal, self._warning = "", 0, None
        self._progress: dict[str, Any] | None = None  # of the last run
        self._writing = threading.Lock()
        self.planner = planner or HarnessRunner({})
        self._quest = self._put_quest = ""

    # -- 1. run ---------------------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        shot = self.runner.snapshot()
        if self._mode:
            self._progress = progress(shot["lines"], {**(self._progress or {}), "result": None})
        return {"running": shot["running"], "mode": self._mode if shot["running"] else "", "last_mode": self._mode,
                "lines": shot["lines"], "modes": list(self.runner.commands), "problem": self._config_problem(),
                "progress": self._progress and {**self._progress, "goal": self._goal},
                "warning": self._warning if shot["running"] else None}

    def run(self, mode: Any) -> dict[str, Any]:
        if mode not in self.runner.commands:
            raise AppError(f"mode는 {', '.join(self.runner.commands)} 중 하나여야 합니다")
        if mode not in SCANS and (problem := self._config_problem()):
            raise AppError(problem)
        if self.runner.snapshot()["running"]:
            raise AppError("이미 실행 중입니다. 먼저 중지하세요", 409)
        cfg, warning = None if mode in SCANS else self._parsed(), None
        if cfg and not (cfg.bridge.enabled and self.model.ready(cfg.bridge)):
            why = "AI 모델을 켜지 못해" if cfg.bridge.enabled else "설정 파일에서 AI 모델을 꺼 두어(bridge.enabled)"
            warning = f"{why} 정해진 규칙으로만 싸웁니다. 스킬을 쓰지 않으니 어려운 전투는 멈추세요"
        try:
            self.runner.start(mode)
        except HarnessBusy as exc:
            raise AppError(str(exc), 409) from exc
        self._mode, self._goal, self._warning, self._progress = mode, cfg.farm.runs if mode == "farm" else 0, warning, None
        return self.state()

    def stop(self) -> dict[str, Any]:
        self.runner.stop()
        return self.state()

    # -- 2. my account --------------------------------------------------------------------------
    def account(self) -> dict[str, Any]:
        """The roster, ready to be shown. `exists` is false until something was scanned or entered."""
        if not self.roster_path.is_file():
            return {"exists": False, "servants": [], "materials": {}, "ces": [], "resources": {}, "items": [],
                    "updated": None}
        from sheba.servant_lookup import find_servant

        roster, faces = load_roster(self.roster_path), self._faces()
        out = [self._servant(e, _collection_no(e["name"]), find_servant(e["name"]).class_name, faces, True)
               for e in roster["servants"]]
        out += [self._servant(e, e["collection_no"], e["class"], faces, False)
                for e in roster.get("_unsupported_servants", ())]
        return {"exists": True, "servants": out, "ces": self._ces(roster),
                "materials": {**roster.get("_materials", {}), "ce_exp": roster.get("_ce_exp", {})},
                "resources": roster.get("_resources", {}), "items": roster.get("_items", []), "updatable": is_scanned(roster),
                "updated": self.roster_path.stat().st_mtime}

    @staticmethod
    def _servant(e: dict[str, Any], number: int, class_name: str, faces: dict[int, Any], known: bool) -> dict[str, Any]:
        face = faces.get(number)
        return {"collection_no": number, "name": e.get("_name_kr") or (face.name if face else e.get("name", f"No.{number}")),
                "class": class_name.lower(), "rarity": face.rarity if face else None, "level": e.get("level"), "max_level": e.get("_max_level"),
                "np_level": e.get("np_level"), "skill_levels": e.get("skill_levels"),
                "locked_skills": e.get("_locked_skills", []), "append_skills": e.get("_append_skills"),
                "cards": e.get("_cards", 1), "face": face.file if face else None, "simulated": known}

    def _ces(self, roster: dict[str, Any]) -> list[dict[str, Any]]:
        faces = self._faces("ces")
        return [{**ce, "face": face.file if (face := faces.get(ce["collection_no"])) else None} for ce in roster.get("_ces", ())]

    def _faces(self, kind: str = "servants") -> dict[int, Any]:
        """Collection number -> its first portrait."""
        try:
            faces = load_faces(self.faces_dir, kind=kind)
        except FileNotFoundError:
            return {}
        out: dict[int, Any] = {}
        for face, _ in faces:
            out.setdefault(face.collection_no, face)
        return out

    def all_ces(self) -> dict[str, Any]:
        """Every craft essence of the game whose icon is here, the newest first."""
        return {"ces": [self._named_ce(face) for _, face in sorted(self._faces("ces").items(), reverse=True)]}

    @staticmethod
    def _named_ce(face: Any) -> dict[str, Any]:
        return {"collection_no": face.collection_no, "name": face.name, "rarity": face.rarity, "face": face.file}

    def face(self, file: str) -> bytes:
        path = self.faces_dir / "kr" / "faces" / file
        if not FACE_FILE.fullmatch(file) or not path.is_file():
            raise AppError("그런 그림이 없습니다", 404)
        return path.read_bytes()

    @staticmethod
    def item(file: str) -> bytes:
        if not file.endswith(".png") or file[:-4] not in item_names():
            raise AppError("그런 그림이 없습니다", 404)
        return (ASSETS / "items" / file).read_bytes()

    # -- 3. deck and mock battle ----------------------------------------------------------------
    def mock(self) -> dict[str, Any]:
        """The quests, and the mock battle that is running or was the last one."""
        shot, result = self.planner.snapshot(), None
        if self._quest and not shot["running"]:
            result = next((json.loads(line) for line in reversed(shot["lines"]) if line.startswith("{")),
                          {"error": "모의전이 결과 없이 끝났습니다"})
        return {"quests": quests(), "running": shot["running"], "quest": self._quest, "result": result and self._named(result),
                "put": self._put()}

    def _put(self) -> dict[str, Any]:
        """Where the recommended party goes in the game, and how far that is."""
        state = self.state()
        running, status = state["running"] and state["mode"] == "party", ""
        if running:
            status = next((line[4:].strip() for line in reversed(state["lines"]) if line.startswith("[편성]")), "게임 화면을 찾는 중")
        elif self._mode == "party" and self._put_quest == self._quest:
            status = (state["progress"] or {}).get("result") or ""
        return {"party": self._recommended_party(), "running": running, "asked": False, "status": status}

    def _recommended_party(self) -> int:
        try:
            return self._parsed().recommended_party
        except AppError:
            return Config.recommended_party  # mock battles need no config file

    def _named(self, result: dict[str, Any]) -> dict[str, Any]:
        """The result with names and portraits as in the game. The planner only knows English names and keys."""
        servants, ces = self._faces(), self._faces("ces")
        ce_of = {key: (number, key == mlb) for number, (base, mlb) in SIMULATED_CES.items() for key in (base, mlb) if key}

        def servant(name: str) -> dict[str, Any]:
            face = servants.get(_collection_no(name))
            return {"label": face.name if face else name, "face": face.file if face else None,
                    "rarity": face.rarity if face else None}

        def ce(key: str | None) -> dict[str, Any] | None:
            number, full = ce_of.get(key, (None, False))
            face = ces.get(number)
            return key and {"key": key, "label": face.name if face else key, "face": face.file if face else None,
                            "rarity": face.rarity if face else None, "mlb": full}

        party = [{**m, **servant(m["name"]), "ce": ce(m["ce"])} for m in result.get("best_party", ())]
        plan = [{**u, **servant(u["servant"])} for u in result.get("upgrade_plan", ())]
        own = [m for m in party if not m["friend"]][: SLOTS - 1]  # a support always comes along
        cost = sum(0 if _collection_no(m["name"]) == MASH else SERVANT_COST.get(m["rarity"], 0) for m in own) \
            + sum(CE_COST.get(m["ce"]["rarity"], 0) for m in own if m["ce"])
        step = result.get("next_step")
        if step and step["servant"]:
            result = {**result, "next_step": {**step, **servant(step["servant"])}}
        return {**result, **({"best_party": party, "upgrade_plan": plan, "cost": cost} if party else {})}

    def start_mock(self, quest: Any, effort: Any = "normal") -> dict[str, Any]:
        known = {q["key"] for q in quests()} | {b["key"] for war in self.mock_battles()["wars"] for b in war["battles"]}
        if quest not in known or effort not in EFFORT:
            raise AppError("모의전을 할 수 없는 퀘스트입니다")
        if not self.roster_path.is_file():
            raise AppError("먼저 내 계정을 스캔하세요")
        args = ["-m", "harness.mock_battle", quest, "--roster", str(self.roster_path), "--effort", effort]
        try:
            self.planner.commands = {"mock": args}
            self.planner.start("mock")
        except HarnessBusy as exc:
            raise AppError("모의전이 이미 진행 중입니다", 409) from exc
        self._quest = quest
        return self.mock()

    @staticmethod
    def mock_battles() -> dict[str, Any]:
        """Every battle of the main story. Apart from `mock`, which the page asks for again and again."""
        return {"wars": story_battles()}

    def stop_mock(self) -> dict[str, Any]:
        self.planner.stop()
        self._quest = ""
        return self.mock()

    def put_party(self) -> dict[str, Any]:
        """Put the party of the last mock battle into the game."""
        result = self.mock()["result"] or {}
        if not (party := result.get("best_party")):
            raise AppError("먼저 모의전으로 파티를 추천받으세요")
        self._parsed()  # the run would only say in its log what is wrong with it
        if self.runner.snapshot()["running"]:
            raise AppError("이미 실행 중입니다. 먼저 중지하세요", 409)
        members = json.dumps([{k: m.get(k) for k in ("key", "level", "friend")} | {"ce": m["ce"] and m["ce"]["key"]} for m in party])
        self.runner.commands["party"] = ["-m", "harness", "--config", str(self.config_path), "party", "--execute",
                                         "--roster", str(self.roster_path), "--members", members]
        try:
            self.runner.start("party")
        except HarnessBusy as exc:
            raise AppError(str(exc), 409) from exc
        self._mode, self._goal, self._warning, self._progress = "party", 0, None, None
        self._put_quest = self._quest
        return self.mock()

    # -- 4. settings ----------------------------------------------------------------------------
    def _raw(self) -> dict[str, Any]:
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError as exc:
            raise AppError(f"설정 파일이 없습니다: {self.config_path.name}. harness/config.example.json을 복사해 만드세요") from exc
        except (OSError, ValueError) as exc:
            raise AppError(f"설정 파일을 읽지 못했습니다: {exc}") from exc
        if not isinstance(data, dict):
            raise AppError("설정 파일이 JSON 객체가 아닙니다")
        return data

    def _parsed(self) -> Config:
        try:
            return parse_config(copy.deepcopy(self._raw()))
        except ConfigError as exc:
            raise AppError(f"설정 파일에 잘못된 값이 있습니다: {exc}") from exc

    def _config_problem(self) -> str | None:
        try:
            self._parsed()
        except AppError as exc:
            return str(exc)
        return None

    def settings(self) -> dict[str, Any]:
        cfg = self._parsed()

        def value(key: str) -> Any:
            at: Any = cfg
            for part in key.split("."):
                at = getattr(at, part)
            return at

        groups = [{**g, "items": [{**item, "value": value(item["key"])} for item in g["items"]]} for g in SETTINGS]
        for item in (i for g in groups for i in g["items"] if i["kind"] == "ces"):
            faces = self._faces("ces") if item["value"] else {}
            item["chosen"] = [self._named_ce(faces[n]) if n in faces else {"collection_no": n, "name": f"No.{n}"}
                              for n in item["value"]]
        return {"groups": groups, "locked": LOCKED, "about": "바꾸면 바로 저장되고, 다음 실행부터 적용됩니다. 반복 횟수와 사과는 게임 위의 시작 버튼에서 정합니다"}

    def change_settings(self, changes: Any) -> dict[str, Any]:
        """{"farm.runs": 3, ...}. Everything else in the file stays as it is. Nothing is saved if one value is wrong."""
        if not isinstance(changes, dict) or not changes:
            raise AppError("바꿀 설정이 없습니다")
        with self._writing:
            data = self._raw()
            for key, value in changes.items():
                if key not in _ITEMS:
                    raise AppError(f"앱에서 바꿀 수 없는 설정입니다: {key}")
                *sections, name = key.split(".")
                at = data
                for section in sections:
                    at = at.setdefault(section, {})
                at[name] = _checked(_ITEMS[key], value)
                if _ITEMS[key]["kind"] == "ces" and value and (unknown := set(value) - set(self._faces("ces"))):
                    raise AppError(f"그림이 없어 알아볼 수 없는 예장입니다: {', '.join(f'No.{n}' for n in sorted(unknown))}")
            try:
                parse_config(copy.deepcopy(data))
            except ConfigError as exc:
                raise AppError(f"저장하지 않았습니다: {exc}") from exc
            part = self.config_path.with_suffix(".part")
            part.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(part, self.config_path)
        return self.settings()


# -- the web server ----------------------------------------------------------------------------
def make_handler(app: App, key: str = ""):
    """`key`: needed for every call, for when other devices can reach this server. The pages themselves are public."""
    gets = {"/api/state": app.state, "/api/account": app.account, "/api/settings": app.settings, "/api/mock": app.mock, "/api/mock/battles": app.mock_battles,
            "/api/ces": app.all_ces}
    posts = {"/api/run": lambda body: app.run(body.get("mode")), "/api/stop": lambda body: app.stop(),
             "/api/settings": lambda body: app.change_settings(body.get("changes")),
             "/api/mock": lambda body: app.start_mock(body.get("quest"), body.get("effort", "normal")),
             "/api/mock/stop": lambda body: app.stop_mock(), "/api/mock/party": lambda body: app.put_party()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send(self, code: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, value: Any) -> None:
            self._send(code, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _refused(self) -> bool:
            """Any web page can send requests to this machine, and here one can tap the game: accept only our own page."""
            host, origin = self.headers.get("Host", ""), self.headers.get("Origin")
            try:
                name = urlsplit(f"//{host}").hostname or ""
                if name != "localhost":
                    ipaddress.ip_address(name)  # not a foreign name that points here
            except ValueError:
                return True
            if origin is not None and origin != f"http://{host}":
                return True
            query = parse_qs(urlsplit(self.path).query)
            given = self.headers.get("X-Key") or (query.get("key") or [""])[0]
            return bool(key) and not secrets.compare_digest(given.encode(), key.encode())

        def _answer(self, call) -> None:
            try:
                self._json(200, call())
            except AppError as exc:
                self._json(exc.status, {"error": str(exc)})
            except Exception as exc:  # the page should say so rather than wait
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if not path.startswith("/api/"):
                return self._page(path)
            if self._refused():
                return self._json(403, {"error": "연결 키가 맞지 않습니다. PC에 표시된 주소로 다시 여세요"})
            if path.startswith(("/api/face/", "/api/item/")):
                picture = app.face if path.startswith("/api/face/") else app.item
                try:
                    return self._send(200, picture(path.rsplit("/", 1)[1]), "image/png", "private, max-age=604800")
                except AppError as exc:
                    return self._json(exc.status, {"error": str(exc)})
            if path not in gets:
                return self._json(404, {"error": "없는 주소입니다"})
            self._answer(gets[path])

        def _page(self, path: str) -> None:
            file = UI / (path.lstrip("/") or "index.html")
            if file.resolve().parent != UI.resolve() or file.suffix not in TYPES or not file.is_file():
                return self._send(404, b"not found", "text/plain")
            self._send(200, file.read_bytes(), f"{TYPES[file.suffix]}; charset=utf-8", "no-cache")

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if 0 <= length <= MAX_BODY else None
            except ValueError:
                body = None
            if self._refused():
                self._json(403, {"error": "연결 키가 맞지 않습니다. PC에 표시된 주소로 다시 여세요"})
            elif not isinstance(body, dict):
                self._json(400, {"error": "요청이 올바른 JSON 객체가 아닙니다"})
            elif path not in posts:
                self._json(404, {"error": "없는 주소입니다"})
            else:
                self._answer(lambda: posts[path](body))

    return Handler


def _lan_address() -> str:
    """This machine's address in the local network. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


def _overlay(app: App, url: str) -> Any:
    """The buttons over the emulator, or None where windows cannot be opened."""
    try:
        from .overlay import Overlay

        return Overlay(app, url)
    except Exception as exc:  # tkinter is missing, or there is no screen
        print(f"게임 위의 시작 버튼을 띄우지 못했습니다: {exc}", flush=True)
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Controller app for the harness")
    parser.add_argument("--config", default="harness_config.json")
    parser.add_argument("--roster", help="default: roster.json next to the config")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--lan", action="store_true", help="also for a phone in the same network, with a key in the address")
    parser.add_argument("--no-overlay", action="store_true", help="without the start button over the emulator")
    args = parser.parse_args()
    app, key = App(args.config, args.roster), secrets.token_urlsafe(12) if args.lan else ""
    server = ThreadingHTTPServer(("0.0.0.0" if args.lan else "127.0.0.1", args.port), make_handler(app, key))
    url = f"http://127.0.0.1:{args.port}/" + (f"?key={key}" if key else "")
    print(url, flush=True)
    if args.lan:
        print(f"휴대폰: http://{_lan_address()}:{args.port}/?key={key}", flush=True)
    try:
        overlay = None if args.no_overlay else _overlay(app, url)
        if overlay is None:
            server.serve_forever()
        else:  # windows belong to the main thread
            threading.Thread(target=server.serve_forever, daemon=True).start()
            overlay.run()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop()  # without the app nobody could stop them
        app.stop_mock()
        app.model.stop()
        server.server_close()


if __name__ == "__main__":
    main()
