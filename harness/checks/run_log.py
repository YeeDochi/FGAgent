"""Reads what a run of the app has written into its log, and tells what looks wrong in it.

It takes the output of `adb logcat`, the lines of "실행 기록" in the settings of the app, or `run.log` of the app, which is in
`Android/data/<app>/files/fgagent/log` on the phone. Some checks know a certain mistake. Others
only see that something is out of the ordinary, such as a long silence or the same line again and again, so that also a mistake that
nobody has thought of shows up.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median

BAD, ODD = "잘못", "이상"  # certainly wrong, or worth a look

SILENCE = 90  # seconds without a line: the longest Noble Phantasms and loading screens take less
LONG_LIST = 240  # the same while the account is read, which says something once for each list
RUN_BEGINS = "Android did the first touch of this run"
SAME = 4  # times that a line may come within one battle or between two
TURNS_FOR_WAVE = 4
READY_TURNS = 3  # in a row with a full NP gauge that is not used
UNUSED_BATTLES = 5  # in which a skill was ready all the time but not used in any. In fewer an easy win may not have needed it
NEAR = 0.5  # points of a party that is not worth a change
SURE = 90  # % expected, so that a defeat says that the forecast is wrong

_LOGCAT = re.compile(r"^(?:\d{4}-)?(\d\d-\d\d \d\d:\d\d:\d\d\.\d+)\s+\S*[VDIWEF]/([\w$.]+)\s*\(\s*(\d+)\): (.*)$")
_APP = re.compile(r"^(?:\d{4}-\d\d-\d\d )?(\d\d:\d\d:\d\d) (.*)$")
_TURN = re.compile(r"^Turn (\d+), wave (\d+)/(\d+) \| (.*)$")
_MEMBER = re.compile(r"^(\w+) (\d+) NP(\d+) \[([\d, ]+)\]$")
_BEFORE = re.compile(r"지금 파티는 (\d+)%에 ([\d.]+)점(?:, 새로 짜면 (\d+)%에 ([\d.]+)점)?")

_PROGRESS = re.compile(r"\[?(?:스캔|편성)\]? ")  # how far a long job is, which is told often

# What the app says when it does not get on. The first group is told together with it
_TROUBLE = [(re.compile(pattern), severity) for pattern, severity in (
    (r"Can't get past", BAD), (r"No known screen for", BAD), (r"did not do a touch", BAD), (r"Too much was refused", BAD),
    (r"was to be raised, but is still at level", BAD), (r"The chosen party was not put in", BAD), (r"No party was chosen for", BAD),
    (r"No skills:", BAD), (r"Cards by priority:", BAD), (r"steps have not been enough", BAD), (r"프렌드가 \d번 자리에 남음", BAD),
    (r"FATAL EXCEPTION|^java\.|^kotlin\.", BAD),
    (r"The game refused the skill", ODD), (r"It had no effect", ODD), (r"The Mystic Code was not changed", ODD),
    (r"No support can be read", ODD), (r"The friend who was chosen is not in the list", ODD), (r"looks unfamiliar", ODD),
    (r"Raising did not work", ODD), (r"asks for something unknown", ODD), (r"파티를 처음부터 다시 넣음", ODD),
    (r"The party in the game is another one", ODD), (r"No quest is marked as the next one", ODD),
)]


@dataclass
class Line:
    time: datetime
    text: str
    process: str = ""  # another one means that the app was started anew


@dataclass
class Member:
    number: str  # in the collection. Mash has a name for each part of the story
    hp: int
    np: int
    cooldowns: list[int]


@dataclass
class Turn:
    """As it is before anything is done"""
    time: datetime
    number: int
    wave: int
    waves: int
    front: list[Member]
    attack: str = ""


@dataclass
class Battle:
    name: str
    turns: list[Turn] = field(default_factory=list)
    used: Counter = field(default_factory=Counter)  # (servant, skill)
    won: bool = False


@dataclass
class Finding:
    severity: str
    kind: str
    text: str
    time: datetime

    def __str__(self) -> str:
        return f"[{self.severity}] {self.time:%H:%M:%S} {self.kind}: {self.text}"


def parse(lines: Iterable[str]) -> list[Line]:
    """Lines of other programs are left out. In the log of the app there is no date, so a new day is where the time goes back"""
    found: list[Line] = []
    for raw in lines:
        raw = raw.rstrip("\r\n")
        if match := _LOGCAT.match(raw):
            time, tag, process, text = match.groups()
            if text.startswith("FGAgent: "):
                text = text.removeprefix("FGAgent: ")
            elif tag not in ("AndroidRuntime", "AccessibilityGestures", "ScriptManager"):
                continue
            # The year does not matter, but one with a 29th of February does
            found.append(Line(datetime.strptime(f"2024-{time}", "%Y-%m-%d %H:%M:%S.%f"), text, process))
        elif match := _APP.match(raw):
            time = datetime.strptime(f"2024-01-01 {match[1]}", "%Y-%m-%d %H:%M:%S")
            while found and time < found[-1].time - timedelta(minutes=1):
                time += timedelta(days=1)
            found.append(Line(time, match[2]))
    return found


def _turn(line: Line) -> Turn | None:
    if not (match := _TURN.match(line.text)):
        return None
    front = [Member(m[1], int(m[2]), int(m[3]), [int(c) for c in m[4].split(",")])
             for part in match[4].split(" | ") if (m := _MEMBER.match(part))]
    return Turn(line.time, int(match[1]), int(match[2]), int(match[3]), front)


def battles(lines: Sequence[Line]) -> list[Battle]:
    found: list[Battle] = []
    now: Battle | None = None
    name = "?"
    for line in lines:
        text = line.text
        if match := re.match(r"(?:Next battle|Story battle): (.*)", text):
            name = match[1]
            if now and not now.won and now.turns and "Story" in text:
                now.name = name
        elif turn := _turn(line):
            if now is None or now.won or turn.number < now.turns[-1].number:
                now = Battle(name)
                found.append(now)
            if not now.turns or now.turns[-1].number != turn.number:
                now.turns.append(turn)
        elif now is None or now.won:
            continue
        elif match := re.match(r"(\w+): skill (\d)", text):
            now.used[match[1], int(match[2])] += 1
        elif text.startswith("Attack: ") and now.turns:
            now.turns[-1].attack = text.removeprefix("Attack: ")
        elif text.startswith("Won in "):
            now.won, name = True, "?"
    return found


# -- checks -----------------------------------------------------------------------------------------

def trouble(lines: Sequence[Line]) -> Iterable[Finding]:
    """What the app itself calls a problem"""
    for line in lines:
        for pattern, severity in _TROUBLE:
            if pattern.search(line.text):
                yield Finding(severity, "앱이 막힘", line.text[:200], line.time)
                break


def silence(lines: Sequence[Line]) -> Iterable[Finding]:
    for before, after in zip(lines, lines[1:]):
        gap = (after.time - before.time).total_seconds()
        limit = LONG_LIST if before.text.startswith("[스캔]") else SILENCE
        if gap >= limit and after.process == before.process and after.text != RUN_BEGINS:
            yield Finding(ODD, "오래 멈춤", f"{gap:.0f}초 동안 아무 일도 없음. 그 앞: {before.text[:80]} / 그 뒤: {after.text[:80]}", before.time)


def repeated(lines: Sequence[Line]) -> Iterable[Finding]:
    """The same again and again without getting on. Turns and battles that are over start the count anew"""
    seen: Counter[str] = Counter()
    for line in lines:
        if line.text.startswith(("Attack: ", "Won in ", "Raised ", RUN_BEGINS)):
            seen.clear()
            continue
        if _PROGRESS.match(line.text):
            continue
        seen[line.text] += 1
        if seen[line.text] == SAME:
            yield Finding(ODD, "같은 일 반복", f"{SAME}번 이상: {line.text[:120]}", line.time)


def raised_left_out(lines: Sequence[Line]) -> Iterable[Finding]:
    """Somebody gets levels for the next battle and does not stand in front there"""
    waiting: dict[str, Line] = {}
    is_story = True
    for line in lines:
        if line.text.startswith(("Daily quest", "Quest to farm", "Next battle", "Next quest", "Story battle")):
            is_story = line.text.startswith(("Next", "Story"))
        if match := re.match(r"(?:Raised|Ascended) (?:skill \d of )?No\.(\d+)", line.text):
            waiting[match[1]] = line
        elif waiting and is_story and (turn := _turn(line)):
            if turn.number == 1:  # on others the one who was raised may have fallen
                front = {m.number for m in turn.front}
                for servant, when in waiting.items():
                    if servant not in front:
                        yield Finding(BAD, "키우고 안 씀", f"{when.text}. 다음 전투 전열: {', '.join(sorted(front))}", line.time)
            waiting.clear()


def party_changes(lines: Sequence[Line]) -> Iterable[Finding]:
    """A new party that is no better, and one that comes back at once"""
    put: list[str] = []
    for line in lines:
        if "파티: 바꿈" in line.text and (m := _BEFORE.search(line.text)) and m[4] and "방금 키운" not in line.text:
            gain = float(m[4]) - float(m[2])
            if gain < NEAR and int(m[3]) <= int(m[1]):
                yield Finding(ODD, "쓸데없이 파티 바꿈", f"{gain:+.1f}점 때문에 바꿈: {line.text[:160]}", line.time)
        elif match := re.match(r"Putting the chosen party into party \d+: (.*)", line.text):
            if len(put) > 1 and match[1] == put[-2] != put[-1]:
                yield Finding(ODD, "파티 왔다 갔다", f"두 번 만에 같은 파티로 돌아옴: {match[1]}", line.time)
            put.append(match[1])


def forecasts(lines: Sequence[Line]) -> Iterable[Finding]:
    expected, why = None, ""
    for line in lines:
        if match := re.search(r"예상 승률 (\d+)%", line.text):
            expected, why = int(match[1]), line.text
        elif line.text.startswith("Lost "):
            sure = expected is not None and expected >= SURE
            yield Finding(BAD if sure else ODD, "짐", (f"예상 승률 {expected}%였는데 짐. {why[:100]}. " if sure else "") + line.text[:120], line.time)
        elif line.text.startswith("Won in "):
            expected = None


def slow_battles(fights: Sequence[Battle]) -> Iterable[Finding]:
    for fight in fights:
        last = fight.turns[-1]
        if last.number > TURNS_FOR_WAVE * last.waves:
            yield Finding(ODD, "질질 끎", f"{fight.name}: {last.waves}웨이브에 {last.number}턴", last.time)


def unused_np(fights: Sequence[Battle]) -> Iterable[Finding]:
    for fight in fights:
        waits: Counter[str] = Counter()
        for turn in fight.turns:
            for place, member in enumerate(turn.front):
                # NP 6, 7 and 8 are the ones at the places 1, 2 and 3
                is_kept = member.np >= 100 and bool(turn.attack) and f"NP {place + 6}" not in turn.attack
                waits[member.number] = waits[member.number] + 1 if is_kept else 0
                if waits[member.number] == READY_TURNS:
                    yield Finding(ODD, "보구 안 씀", f"{fight.name}: {member.number}번이 {READY_TURNS}턴째 NP {member.np}%인데 안 씀", turn.time)


def unused_skills(fights: Sequence[Battle]) -> Iterable[Finding]:
    """A skill that is ready in many battles and used in none"""
    ready: defaultdict[tuple[str, int], int] = defaultdict(int)
    used: Counter[tuple[str, int]] = Counter()
    when: dict[tuple[str, int], datetime] = {}
    for fight in fights:
        turns: Counter[tuple[str, int]] = Counter()
        for turn in fight.turns:
            for member in turn.front:
                turns.update((member.number, k + 1) for k, left in enumerate(member.cooldowns) if left == 0)
        for skill, count in turns.items():
            if count >= 3:
                ready[skill] += 1
                when[skill] = fight.turns[-1].time
        used.update(fight.used)
    for skill, count in ready.items():
        if count >= UNUSED_BATTLES and not used[skill]:
            yield Finding(ODD, "스킬 안 씀", f"{skill[0]}번의 스킬 {skill[1]}: {count}판 내내 쓸 수 있었는데 한 번도 안 씀", when[skill])


def misread(fights: Sequence[Battle]) -> Iterable[Finding]:
    """What can't be, so that something was read wrongly"""
    for fight in fights:
        for before, after in zip(fight.turns, fight.turns[1:]):
            if after.wave < before.wave or after.waves != before.waves:
                yield Finding(BAD, "잘못 읽음", f"{fight.name}: 웨이브 {before.wave}/{before.waves} 다음에 {after.wave}/{after.waves}", after.time)
            if after.number > before.number + 1:
                yield Finding(ODD, "잘못 읽음", f"{fight.name}: {before.number}턴 다음에 {after.number}턴", after.time)


BY_LINES: tuple[Callable[[Sequence[Line]], Iterable[Finding]], ...] = (
    trouble, silence, repeated, raised_left_out, party_changes, forecasts)
BY_BATTLES: tuple[Callable[[Sequence[Battle]], Iterable[Finding]], ...] = (slow_battles, unused_np, unused_skills, misread)


def check(lines: Sequence[Line]) -> list[Finding]:
    fights = battles(lines)
    found = [f for rule in BY_LINES for f in rule(lines)] + [f for rule in BY_BATTLES for f in rule(fights)]
    return sorted(found, key=lambda f: (f.severity != BAD, f.time))


# -- how the time goes ------------------------------------------------------------------------------

def _step(text: str) -> str:
    for start, name in (
        ("Attack: ", "공격 연출"), ("Won in ", "승리 후 다음까지"), ("Master skill", "마스터 스킬"), ("Order Change", "오더 체인지"),
        ("Next battle", "서포트 고르기"), ("찾는 프렌드", "서포트 고르기"), ("Support: ", "서포트 고른 뒤 파티 화면"), ("Party", "파티 읽기"),
        ("Levels", "전투 불러오기"), ("Nobody is raised", "다음 퀘스트로 가기"),
        ("Putting the chosen", "파티 넣기"), ("Target", "적 고르기"), ("Hand", "생각"), ("Turn", "생각"), ("Buffs of", "생각"),
        ("Raised", "키우기"), ("Next quest", "퀘스트 열기"),
    ):
        if text.startswith(start):
            return name
    return "스킬" if re.match(r"\w+: skill", text) else "그 밖"


def times(lines: Sequence[Line]) -> list[tuple[str, float, int, float]]:
    """@return what was done, the seconds of all of it, how often, and the median. The one that took longest first"""
    found = defaultdict(list)
    for before, after in zip(lines, lines[1:]):
        if after.process != before.process:
            continue
        # The app writes down what a window with buffs says when it closes again
        name = "버프 창" if after.text.startswith("Buffs of") else _step(before.text)
        found[name].append((after.time - before.time).total_seconds())
    return sorted(((name, sum(s), len(s), median(s)) for name, s in found.items()), key=lambda row: -row[1])


def report(lines: Sequence[Line]) -> str:
    if not lines:
        return "읽을 기록이 없습니다"
    fights, found = battles(lines), check(lines)
    won = [f for f in fights if f.won]
    out = [f"{lines[0].time:%H:%M}~{lines[-1].time:%H:%M}, 전투 {len(fights)}판 중 {len(won)}판 이긴 기록"
           + (f", 평균 {sum(f.turns[-1].number for f in won) / len(won):.1f}턴" if won else "")]
    out += [f"문제 {sum(f.severity == BAD for f in found)}개, 살펴볼 것 {sum(f.severity == ODD for f in found)}개", *map(str, found)]
    out += ["", "시간이 간 곳"]
    out += [f"- {name}: {total / 60:.1f}분 ({count}번, 보통 {middle:.1f}초)" for name, total, count, middle in times(lines)[:8]]
    return "\n".join(out)
