"""The checks that look for what the app and its models do wrong (harness/checks)."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import numpy as np
import pytest

from harness.checks import missed, play, run_log
from harness.checks.missed import Decision
from harness.device import DeviceError


def log(*lines: str, process: int = 1) -> list[run_log.Line]:
    """`"0:05 text"`: minutes and seconds after ten o'clock"""
    raw = []
    for line in lines:
        at, text = line.split(" ", 1)
        minutes, seconds = at.split(":")
        raw.append(f"12-28 10:{int(minutes):02}:{seconds}.000 I/ScriptMessages({process:5d}): FGAgent: {text}")
    return run_log.parse(raw)


def kinds(lines: list[run_log.Line]) -> list[str]:
    return [f.kind for f in run_log.check(lines)]


def turn(number: int, *front: str, wave: str = "1/3") -> str:
    return f"Turn {number}, wave {wave} | {' | '.join(front)} | Master [0, 0, 0] | *archer 3528/3528 0/3"


FRONT = ("351 14175 NP20 [0, 1, 0]", "47 8644 NP0 [0, 0, 0]", "281 23676 NP0 [1, 0, 0]")
QUIET = ("0:00 Next battle: 격전 2/3 (1000308/2)", f"0:10 {turn(1, *FRONT)}", "0:12 47: skill 1 (21%, 1 ms)", "0:14 Attack: 4 2 5",
         f"0:40 {turn(2, *FRONT, wave='3/3')}", "0:44 Attack: 1 2 3", "1:00 Won in 2 turns")


def test_a_good_run_has_nothing_to_say():
    assert run_log.check(log(*QUIET)) == []
    fight, = run_log.battles(log(*QUIET))
    assert (fight.name, fight.won, len(fight.turns), dict(fight.used)) == ("격전 2/3 (1000308/2)", True, 2, {("47", 1): 1})


def test_lines_of_the_app_itself_are_read_too_also_over_midnight():
    lines = run_log.parse(["23:59:50 Hand: Arts(3)", "00:00:10 Won in 3 turns", "something else"])
    assert [line.text for line in lines] == ["Hand: Arts(3)", "Won in 3 turns"]
    assert (lines[1].time - lines[0].time).total_seconds() == 20
    # The file that is left after the app was closed has the date too
    dated = run_log.parse(["2026-12-29 23:59:50 Hand: Arts(3)", "2026-12-30 00:00:10 Won in 3 turns"])
    assert dated == lines


def test_who_was_raised_has_to_fight():
    left_out = ("0:01 Raised No.12: level 1 -> 20", *QUIET[1:])
    assert kinds(log("0:00 Next battle: x (1/1)", *left_out)) == ["키우고 안 씀"]
    assert kinds(log("0:00 Next battle: x (1/1)", "0:01 Raised No.47: level 1 -> 20", *QUIET[1:])) == []
    # Embers for the next level and the quests of the missions are no story battles
    for quest in ("Daily quest: Embers Lv.10", "Quest to farm: 후유키 X-A"):
        assert kinds(log("0:01 Raised No.12: level 1 -> 20", f"0:02 {quest}", *QUIET[1:])) == []


def looked_for() -> set[str]:
    """Every text and pattern that the checks compare a line of the log with"""
    found = {pattern.pattern for pattern, _ in run_log._TROUBLE} | {run_log.RUN_BEGINS}
    for module in (run_log, play):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            of_a_line = []
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ("startswith", "removeprefix", "match", "search", "compile"):
                    of_a_line = node.args[:1]
            elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)) and "text" in ast.unparse(node.comparators[0]):
                of_a_line = [node.left]
            elif isinstance(node, ast.FunctionDef) and node.name == "_step":
                of_a_line = [row.elts[0] for loop in ast.walk(node) if isinstance(loop, ast.For) for row in loop.iter.elts]
            found |= {c.value for part in of_a_line for c in ast.walk(part) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    return found


def test_the_app_still_says_what_is_looked_for():
    """A line that is worded anew in Kotlin would otherwise switch a check off, and nobody would see it."""
    android = Path(__file__).parents[1] / "android"
    files = [*android.glob("*/src/main/**/*.kt"), *android.glob("*/src/main/res/values*/*.xml")]
    lines = [line for file in files for line in file.read_text(encoding="utf-8").splitlines()]
    said = "\n".join(line for line in lines if not line.lstrip().startswith(("*", "/*", "//")))
    of_android = {"FATAL EXCEPTION", "java", "kotlin"}  # what it writes when a program crashes

    words = {word.strip(" ,:") for text in looked_for() for option in re.sub(r"\[(?:\\.|[^\]])*\]|\\.|\{\d\}", "\0", text).split("|")
             for word in re.split(r"\0|[()+*?^$.]|: ", option)}
    words = {word for word in words if len(word) > 1 and re.match(r"\w", word)} - of_android
    assert {"Quest to farm", "Can't get past", "Nobody is raised", "번 자리에 남음", "방금 키운", "바꿈"} <= words
    assert {word for word in words if word not in said} == set()


def test_trouble_silence_and_the_same_again():
    assert kinds(log("0:00 Can't get past: Terminal")) == ["앱이 막힘"]
    assert kinds(log("0:00 Next quest: a", "3:00 Next battle: a (1/1)")) == ["오래 멈춤"]
    assert kinds(log("0:00 Next quest: a") + log("3:00 Next battle: a (1/1)", process=2)) == []
    # Nobody has started the next run yet, or a long list is read
    assert kinds(log("0:00 Next quest: a", "3:00 Android did the first touch of this run")) == []
    assert kinds(log("0:00 [스캔] 1/6 서번트 레벨", "2:00 [스캔] 2/6 서번트 스킬")) == []
    assert kinds(log("0:00 [스캔] 1/6 서번트 레벨", "5:00 [스캔] 2/6 서번트 스킬")) == ["오래 멈춤"]
    assert kinds(log(*(f"0:0{i} Closed a window that covered the screen" for i in range(6)))) == ["같은 일 반복"]
    assert kinds(log(*(f"0:0{i} [스캔] 1/6 서번트 레벨, 재료" for i in range(6)))) == []


def test_changes_of_the_party():
    same = "파티: 바꿈. 지금 파티는 99%에 91.9점, 새로 짜면 99%에 92.0점"
    assert kinds(log(f"0:00 {same}")) == ["쓸데없이 파티 바꿈"]
    assert kinds(log(f"0:00 {same}. 방금 키운 에우리알레 출전")) == []
    assert kinds(log("0:00 파티: 바꿈. 지금 파티는 60%에 61.0점, 새로 짜면 99%에 92.0점")) == []
    put = "Putting the chosen party into party 15: "
    assert kinds(log(f"0:00 {put}No.1", f"1:00 {put}No.2", f"2:00 {put}No.1")) == ["파티 왔다 갔다"]


def test_a_defeat_that_was_not_expected():
    sure = "프렌드: 모르간 Lv.120. 예상 승률 98%, 점수 95.0점(승률, 턴 수, 생존)"
    found, = run_log.check(log(f"0:00 {sure}", "1:00 Lost 1000105/1, try 1 of 5"))
    assert found.severity == run_log.BAD and "98%" in found.text


def test_what_a_battle_shows():
    ready = ("351 14175 NP120 [0, 1, 0]", *FRONT[1:])
    lines = [line for t in range(1, 14) for line in (f"{t}:00 {turn(t, *ready)}", f"{t}:10 Attack: 1 2 3")]
    assert set(kinds(log(*lines))) == {"질질 끎", "보구 안 씀"}
    used = [line.replace("Attack: 1 2 3", "Attack: NP 6 2 3") for line in lines[:10]]
    assert kinds(log(*used)) == []
    assert kinds(log(f"0:00 {turn(1, *FRONT, wave='2/3')}", f"0:30 {turn(2, *FRONT)}")) == ["잘못 읽음"]


def test_a_skill_that_is_never_used():
    front = ("316 9000 NP0 [0, 5, 5]",)
    fights = [f"{b}:{t}0 {turn(t, *front)}" if t < 4 else f"{b}:50 Won in 3 turns" for b in range(5) for t in range(1, 5)]
    found, = run_log.check(log(*fights))
    assert found.kind == "스킬 안 씀" and found.text.startswith("316번의 스킬 1")


# -- the simulator ----------------------------------------------------------------------------------

def decision(number: int, did: str, *options: tuple[str, float, float]) -> Decision:
    return Decision("farm", number, 1, 0, [did], 0.9, [([name], (a, b)) for name, a, b in options])


def test_a_habit_is_found_and_luck_is_not():
    rng = np.random.default_rng(0)
    # "change" is better by 0.1 each time. The many others only look so in one half of the battles
    some = [decision(i, "attack", ("change", *(0.1 + rng.normal(0, 0.02, 2))), *((f"luck {k}", *rng.normal(0, 0.03, 2)) for k in range(5)))
            for i in range(30)]
    done, left = missed.habits(some)
    assert left[0].name == "change" and left[0].gain == pytest.approx(0.1, abs=0.02) and left[0].certainty > 10
    assert (done[0].name, done[0].instead) == ("attack", "change")
    assert not [h for h in left[1:] if h.certainty > 3]

    nothing = [decision(i, "attack", *((f"luck {k}", *rng.normal(0, 0.03, 2)) for k in range(5))) for i in range(60)]
    assert not [h for habits in missed.habits(nothing) for h in habits if h.certainty > 3]


def test_one_of_two_equals_is_no_mistake():
    """Both supporters are the same servant, so it does not matter that always the third place is taken out"""
    rng = np.random.default_rng(0)
    some = []
    for i in range(40):
        two, three = (0.1 + rng.normal(0, 0.02, 2) for _ in range(2))
        some.append(Decision("farm", i, 1, 0, ["attack"], 0.9, [(["change", "removes 2"], tuple(two)), (["change", "removes 3"], tuple(three))]))
    sure = {h.name for h in missed.habits(some)[1] if h.certainty > 3}
    assert sure == {"change"}


def test_the_rare_decision_is_among_the_few():
    kinds_ = ["skill"] * 30 + ["change"] + ["card"] * 9
    for seed in range(5):
        chosen = missed._some_of_each(kinds_, 3, np.random.default_rng(seed))
        assert {kinds_[i] for i in chosen} == {"skill", "change", "card"}


def test_to_hold_back_means_with_every_target():
    assert missed.same_use(7) == {6, 7, 8}
    assert missed.same_use(40) == set(range(36, 45))
    assert missed.same_use(54) == {54}


def test_one_battle_of_the_real_model(tmp_path):
    if not missed.MODEL.exists():
        pytest.skip("the model of the app is not there")
    found, _, turns = missed.examine(missed.AppPolicy(), "newbie", 0, 2, 2)
    assert turns >= 1 and len(found) == 2
    missed.save(tmp_path / "x.jsonl", found)
    assert missed.load(tmp_path / "x.jsonl") == found


# -- the emulator -----------------------------------------------------------------------------------

class FakeEmulator:
    def __init__(self, serial: str = "127.0.0.1:16384") -> None:
        self.serial, self.commands = serial, []

    def _run(self, *args: str) -> bytes:
        self.commands.append(" ".join(args))
        return b""

    def tap(self, x: int, y: int) -> None:
        self.commands.append(f"tap {x} {y}")

    def keyevent(self, code: int) -> None:
        self.commands.append({3: "home"}[code])

    def screenshot(self) -> np.ndarray:
        self.commands.append("picture")
        return np.zeros((90, 160, 3), np.uint8)


class Playing:
    """Writes lines into the log at certain seconds"""

    def __init__(self, folder, lines: dict[int, str]) -> None:
        self.now, self.lines, self.device = 0, lines, FakeEmulator()
        self.player = play.Player(self.device, folder, say=lambda _: None, clock=lambda: self.now, sleep=self.sleep)

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if text := self.lines.get(self.now):
            self.player.run.lines.append(f"12-28 10:00:00.000 I/ScriptMessages(1): FGAgent: {text}\n")


def test_a_phone_is_never_touched(tmp_path):
    device = FakeEmulator("R3CN30ABCDE")
    with pytest.raises(DeviceError):
        play.Player(device, tmp_path)
    assert device.commands == []


def test_it_says_when_the_app_did_not_start(tmp_path):
    playing = Playing(tmp_path, {})
    with pytest.raises(DeviceError, match="시작하지 못했습니다"):
        playing.player.start()
    commands = playing.device.commands
    assert commands[-1] == "picture" and not any(play.GAME in c and "monkey" in c for c in commands)
    assert commands.index("home") < commands.index("tap 340 710")


def test_a_defeat_ends_the_app_at_once(tmp_path):
    playing = Playing(tmp_path, {5: "Won in 3 turns", 9: "Lost 1000105/1, try 1 of 5"})
    playing.player.watch(30)
    assert playing.now == 9
    assert playing.device.commands == [f"shell am force-stop {play.APP}"]


def test_the_emulator_looks_for_a_defeat_itself(tmp_path):
    playing = Playing(tmp_path, {})
    playing.player.guard(600)
    name, defeat, late = playing.device.commands
    assert play.DEFEAT in defeat and "sleep 600" in late
    assert tmp_path.name in name and all(f"= {tmp_path.name} ] && am force-stop {play.APP}" in c for c in (defeat, late))


def test_it_waits_for_the_end_of_the_battle(tmp_path):
    playing = Playing(tmp_path, {s: "Hand: Arts(3)" for s in range(1, 100, 10)} | {75: "Won in 3 turns"})
    playing.player.watch(1)
    assert (playing.now, playing.player.run.end) == (75, "시간이 다 됨")


def test_where_it_hangs_there_is_one_picture(tmp_path):
    playing = Playing(tmp_path, {1: "Next quest: 격전 3"})
    playing.player.watch(60)
    assert playing.now == 1 + play.DEAD
    assert playing.device.commands == ["picture"] and len(playing.player.run.pictures) == 1
    assert playing.player.run.pictures[0].exists()


def test_the_windows_with_buffs_are_counted_apart():
    lines = log("0:00 Hand: Arts(3)", "0:04 Buffs of ally 1: [EVADE 1T]", "0:06 Buffs of enemy 2: []", f"0:07 {turn(1, *FRONT)}", "0:09 Attack: 4 2 5")
    assert {name: total for name, total, *_ in run_log.times(lines)} == {"버프 창": 6, "생각": 3}
