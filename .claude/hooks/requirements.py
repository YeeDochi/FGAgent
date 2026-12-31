"""Keeps every session to docs/REQUIREMENTS.md. Claude Code runs it as a hook (see .claude/settings.json), and sessions run it as

    python .claude/hooks/requirements.py use M11 S4                # before the first change of code: what it is for
    python .claude/hooks/requirements.py use 없음 "why"             # work that belongs to no requirement
    python .claude/hooks/requirements.py check M11 끊김 "what was looked at"   # after the last change: the state, as the document has it
    python .claude/hooks/requirements.py goal 그대로 "why"          # what the user said changes nothing about what is wanted

Whatever the user says may change what is wanted. So a turn only ends when their words are in the document, or `goal` said why not.
It can't tell whether the number fits the work, or whether the evidence is true. It only makes sure that both are there.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = "docs/REQUIREMENTS.md"
CODE = "android|env|harness|laplace|models|scripts|server|sheba|simulator|tests|trismegistus"
WORKTREE = re.compile(r"^\.claude/worktrees/[^/]+/")
RUN = "python .claude/hooks/requirements.py"

IN_CODE, IN_GAME = "코드만 됨", "게임에서 확인됨"
STATES = (IN_CODE, IN_GAME, "일부", "끊김", "없음", "미확인", "규칙")
# A session that can't or won't check is let go after this many tries, and the user is told
MAX_BLOCKS = 3

# What comes in like a message, but isn't by the user
NOT_SAID = re.compile(r"\s*<(?:task-notification|ci-monitor-event|side-sessions-event|system-reminder|local-command|command-|bash-)")

# Writing to a file of the code from a shell. What this misses is found after the command, by the time of the files
SHELL_WRITES = re.compile(
    rf"""(?:>>?|\btee\s+(?:-a\s+)?)\s*["']?[^\s"'|;&<>]*\b(?:{CODE})/[^\s"'|;&<>]*\.\w+
    |\bsed\s+(?:-\w+\s+)*-i[^|;&\n]*\b(?:{CODE})/
    |\b(?:Set-Content|Add-Content|Out-File)\b[^|;\n]*\b(?:{CODE})[/\\]
    |\bopen\(\s*[rf]*["'][^"']*\b(?:{CODE})/[^"']*["']\s*,\s*["'][wa]""",
    re.VERBOSE,
)


# The document

def rows(text: str) -> dict[str, dict]:
    """All rows of the tables, by their number, or by heading and name where there is none. `state` is None without such a column."""
    found, heading, head = {}, "", None
    for line in text.splitlines():
        if line.startswith("#"):
            heading = line.lstrip("# ").strip()
        if re.fullmatch(r"\*\*[^*]+\*\*.*", line):
            heading = f"{heading.split(' / ')[0]} / {line.split('**')[1]}"
        if not line.startswith("|"):
            head = None
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if head is None:
            head = cells
        elif not re.fullmatch(r"[-: ]+", cells[0]):
            at = head.index("상태") if "상태" in head[1:] else None
            has_state = at is not None and at < len(cells)
            name = cells[0]
            found[name if re.fullmatch(r"[A-Z]\d+", name) else f"{heading} / {name}"] = {
                "state": re.split(r"[:：]", cells[at])[0].strip() if has_state else None,
                # Not the wish itself, as that has the times and names of the user's own words
                "evidence": " ".join(cells[at:]) if has_state else "",
                "line": line,
            }

    return found


@cache
def files_of(root: Path) -> set[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard"], capture_output=True, encoding="utf-8")
    names = {Path(file).name for file in out.stdout.splitlines()}
    return names | {Path(name).stem for name in names}


def lacks(key: str, row: dict, root: Path) -> str | None:
    """Why the state of a row can't be believed as it stands there"""
    state, evidence = row["state"], row["evidence"]
    if state is not None and state not in STATES:
        return f"{key}: `{state}`은(는) 없는 상태입니다. 쓸 수 있는 것: {', '.join(STATES)}"
    if state == IN_GAME and not (re.search(r"\b\d\d-\d\d\b", evidence) and re.search(r"폰|에뮬레이터", evidence)):
        return f"{key}: `{IN_GAME}`에는 언제(MM-DD) 어디서(폰, 에뮬레이터) 무엇을 봤는지 같은 줄에 적습니다"
    if state == IN_CODE:
        names = [Path(name.split(":")[0]).name for name in re.findall(r"`([^`]+)`", evidence)]
        if not names or not files_of(root).intersection(names):
            return f"{key}: `{IN_CODE}`에는 근거가 되는 시험이나 코드 파일의 이름을 같은 줄에 `이름`으로 적습니다"
    return None


def problems(old: str, new: str, root: Path) -> dict[str, str]:
    """The rows whose state is another one now, and nothing says how that is known"""
    before = rows(old)
    changed = {key: row for key, row in rows(new).items() if key not in before or before[key]["state"] != row["state"]}
    return {key: why for key, row in changed.items() if (why := lacks(key, row, root))}


def is_written(said: dict, text: str) -> bool:
    """Whether some row or line quotes these words, with their day"""
    words = re.sub(r"\s+", "", said["text"])
    return any(
        len(quote) >= min(4, len(words)) and quote in words
        for line in text.splitlines() if said["at"][:5] in line
        for quote in (re.sub(r"\s+", "", it) for it in re.findall(r'"([^"]+)"', line))
    )


# What a session has said and done

class Session:
    def __init__(self, session: str):
        folder = Path(os.environ.get("REQUIREMENTS_STATE") or Path(tempfile.gettempdir()) / "fgagent-requirements")
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / (re.sub(r"[^\w-]", "_", session) + ".json")
        self.data = {}

    def load(self):
        try:
            self.data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            self.data = {}
        for name, empty in {"use": [], "why": "", "unchecked": {}, "unnamed": [], "checked": [], "bad": [], "said": [], "kept": [], "blocks": 0, "calls": {}}.items():
            self.data.setdefault(name, empty)

    def __getitem__(self, name):
        return self.data[name]

    def __setitem__(self, name, value):
        self.data[name] = value

    def save(self):
        part = self.path.with_suffix(f".{os.getpid()}.tmp")
        part.write_text(json.dumps(self.data, ensure_ascii=False), "utf-8")
        os.replace(part, self.path)

    @contextmanager
    def alone(self):
        """Tools run at the same time, and each has its own hook. Nobody waits longer than a few seconds for a lock that was left over."""
        lock, until = self.path.with_suffix(".lock"), time.time() + 5
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
                break
            except OSError:
                if time.time() > until:
                    break
                time.sleep(.02)
        try:
            self.load()
            yield self
        finally:
            lock.unlink(missing_ok=True)

    @property
    def is_named(self):
        return bool(self["use"] or self["why"])

    def changed(self, files: list[str]):
        if not self.is_named:
            self["unnamed"] = sorted({*self["unnamed"], *files})
        for number in self["use"]:
            self["unchecked"][number] = sorted({*self["unchecked"].get(number, []), *files})


def inside(path: str, cwd: str) -> tuple[Path, str] | None:
    """The checkout that a file belongs to, and its place there. A worktree is a checkout of its own."""
    full = Path(os.path.abspath(os.path.join(cwd or ROOT, path)))
    try:
        place = full.relative_to(ROOT).as_posix()
    except ValueError:
        return None
    tree = WORKTREE.match(place)
    return (ROOT / tree[0], place[tree.end():]) if tree else (ROOT, place)


def is_code(place: str) -> bool:
    return bool(re.match(rf"(?:{CODE})/", place)) and not place.endswith(".md")


def read(path: Path) -> str:
    try:
        return path.read_text("utf-8")
    except OSError:
        return ""


NAME_FIRST = f"""요구 번호를 대기 전에는 코드를 고칠 수 없습니다.
1. {DOC}에서 이 일의 번호를 찾습니다. 사용자가 새로 요구한 것이면 원문과 시각을 붙여 먼저 적습니다.
2. `{RUN} use M11` 처럼 번호를 댑니다(여러 개 가능). 어느 요구도 아니면 `{RUN} use 없음 "이유"`. 이유는 사용자에게 보입니다.
3. 첫 보고에 그 번호를 적습니다."""


# The hooks

def on_prompt(data, session):
    session["blocks"] = 0
    at, text = datetime.now(timezone(timedelta(hours=9))).strftime("%m-%d %H:%M"), data.get("prompt", "")
    if text.strip() and not NOT_SAID.match(text):
        session["said"].append({"at": at, "text": text[:20_000]})
    session.save()
    now = ", ".join(session["use"]) or (f"없음({session['why']})" if session["why"] else "아직 없음")
    print(f"""[마스터 요구사항 {DOC}] 이번 말씀의 시각: {at}
- 목표가 바뀌었으면(새 기능, 바뀐 요구, 빼기로 한 것, 모델이 받는 값) 이 턴에 원문과 시각을 붙여 그 문서에 적습니다. 다르게 적혀 있던 줄도 함께 고칩니다.
- 어디를 확인하라고 하셨으면, 거기서 알아온 것 중 목표를 바꾸는 것도 출처와 함께 항목별로 적습니다.
- 바뀐 것이 없으면 `{RUN} goal 그대로 "이유"`. 둘 중 하나를 하기 전에는 턴을 끝낼 수 없습니다. 이유는 사용자에게 보입니다.
- 이 세션이 댄 번호: {now}. 이번 말씀이 다른 일이면 그 문서에서 번호를 다시 찾아 `{RUN} use 번호`로 댑니다.
- 요구보다 좁게 만들지 않습니다. 안 된 것은 바로 말합니다. 물어보기만 했거나 문서만 시켰으면 코드를 고치지 않습니다.""")


def deny(reason: str):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason,
    }}, ensure_ascii=False))


def before_tool(data, session):
    tool, given, cwd = data.get("tool_name"), data.get("tool_input") or {}, data.get("cwd", "")
    if tool in ("Bash", "PowerShell"):
        if not session.is_named and SHELL_WRITES.search(given.get("command", "")):
            return deny(NAME_FIRST)
        session["calls"][data.get("tool_use_id", "")] = {"at": time.time(), "doc": read(ROOT / DOC)}
        # Those of commands that never came back
        session["calls"] = dict(list(session["calls"].items())[-8:])
        return session.save()

    found = inside(given.get("file_path") or given.get("notebook_path") or "", cwd)
    if not found:
        return None
    root, place = found
    if is_code(place) and not session.is_named:
        return deny(NAME_FIRST)
    if place == DOC:
        old = read(root / DOC)
        if tool == "Write":
            new = given.get("content", "")
        else:
            new = old.replace(given.get("old_string", ""), given.get("new_string", ""), -1 if given.get("replace_all") else 1)
        if bad := problems(old, new, root):
            return deny("근거 없이 상태를 바꿀 수 없습니다.\n" + "\n".join(bad.values()))


def after_tool(data, session):
    tool, given, cwd = data.get("tool_name"), data.get("tool_input") or {}, data.get("cwd", "")
    if tool not in ("Bash", "PowerShell"):
        found = inside(given.get("file_path") or given.get("notebook_path") or "", cwd)
        if found and is_code(found[1]):
            session.changed([found[1]])
            session.save()
        return None

    call = session["calls"].pop(data.get("tool_use_id", ""), None)
    if not call:
        return None
    # The command may have been `use` or `check` itself, but `session` was read after it
    files = []
    tree = inside(".", cwd)
    for root in {ROOT, tree[0] if tree else ROOT}:
        out = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "-uall", "-z", "--", *CODE.split("|")], capture_output=True, encoding="utf-8",
        )
        for entry in out.stdout.split("\0"):
            file = root / entry[3:]
            if entry[2:3] == " " and is_code(entry[3:]) and file.is_file() and file.stat().st_mtime >= call["at"]:
                files.append(entry[3:])
    if files:
        session.changed(files)
    say = []
    if files and not session.is_named:
        say.append(f"방금 명령이 코드를 바꿨습니다: {', '.join(files[:5])}\n{NAME_FIRST}")
    if bad := problems(call["doc"], read(ROOT / DOC), ROOT):
        session["bad"] = [*bad]
        say.append("근거 없이 상태를 바꿨습니다. 근거를 적거나 되돌립니다.\n" + "\n".join(bad.values()))
    session.save()
    if say:
        print(json.dumps({"decision": "block", "reason": "\n\n".join(say)}, ensure_ascii=False))


def on_stop(data, session):
    text = read(ROOT / DOC)
    now = rows(text)
    # Without those that got their evidence, or went back, since then
    bad = {key: why for key in session["bad"] if key in now and (why := lacks(key, now[key], ROOT))}
    session["bad"], wrong = [*bad], [*bad.values()]
    session["said"] = [it for it in session["said"] if not is_written(it, text)]
    if session["said"]:
        words = "\n".join(f"  ({it['at']}) {' '.join(it['text'].split())[:200]}" for it in session["said"])
        wrong.append(
            f"사용자의 이 말씀이 목표를 바꾸는지 아직 답하지 않았습니다.\n{words}\n"
            f"  바뀌었으면(새 기능, 바뀐 요구, 빼기로 한 것, 모델이 받는 값. 확인하라고 하셔서 알아온 것 포함) {DOC}에 \"원문\" (시각)과 함께 "
            f"적고, 다르게 적혀 있던 줄도 고칩니다. 그대로면 `{RUN} goal 그대로 \"이유\"`",
        )
    if session["unnamed"] and not session.is_named:
        wrong.append(f"번호 없이 코드를 고쳤습니다: {', '.join(session['unnamed'][:5])}\n{NAME_FIRST}")
    for number, files in session["unchecked"].items():
        state = (now.get(number) or {}).get("state") or "지킴"
        wrong.append(
            f"{number} 때문에 코드를 고쳤는데({', '.join(files[:3])}) 상태를 다시 확인하지 않았습니다. 문서에는 지금 `{state}`입니다. "
            f"원문과 코드를 다시 보고, 달라졌으면 문서를 고친 다음 `{RUN} check {number} \"상태\" \"무엇을 보고 알았는지\"`",
        )
    if wrong and session["blocks"] < MAX_BLOCKS:
        session["blocks"] += 1
        session.save()
        return print(json.dumps({"decision": "block", "reason": "아직 끝낼 수 없습니다.\n" + "\n".join(wrong)}, ensure_ascii=False))

    told = []
    if wrong:
        told.append(f"⚠ 요구사항을 확인하지 않고 끝냈습니다: {', '.join([*session['unchecked'], *session['bad']]) or '새 말씀이나 번호'}")
    elif session["checked"]:
        told.append("요구 확인: " + " / ".join(session["checked"]))
    if session["unnamed"] and session["why"]:
        told.append(f"요구 번호 없이 한 일: {session['why']}")
    if session["kept"]:
        told.append("목표는 그대로라고 봄: " + " / ".join(session["kept"]))
    session["kept"], session["checked"], session["unnamed"] = [], [], [] if session.is_named else session["unnamed"]
    session.save()
    if told:
        print(json.dumps({"systemMessage": "\n".join(told)}, ensure_ascii=False))


# The commands

def fail(text: str):
    print(text)
    sys.exit(1)


def use(args, session):
    if args and args[0] == "없음":
        if len(" ".join(args[1:]).strip()) < 5:
            fail(f'이유가 있어야 합니다: {RUN} use 없음 "이유"')
        session["use"], session["why"] = [], " ".join(args[1:]).strip()
        session.save()
        return print(f"번호 없음: {session['why']} (사용자에게 보입니다)")
    known = rows(read(ROOT / DOC))
    if not args or (wrong := [number for number in args if not re.fullmatch(r"[A-Z]\d+", number) or number not in known]):
        fail(f"{DOC}에 없는 번호입니다: {' '.join(wrong) if args else '(없음)'}. 새 요구면 원문과 시각을 붙여 먼저 적습니다")
    session["use"], session["why"] = list(dict.fromkeys(args)), ""
    # What was changed before its number was named still has to be checked
    if session["unnamed"]:
        session.changed(session["unnamed"])
        session["unnamed"] = []
    session.save()
    print("이 요구를 위해 일합니다. 원문을 다시 읽고, 이보다 좁게 만들지 않습니다.")
    for number in session["use"]:
        print(known[number]["line"])


def check(args, session):
    if len(args) < 3 or len(" ".join(args[2:]).strip()) < 5:
        fail(f'쓰는 법: {RUN} check M11 "일부" "무엇을 보고 알았는지"')
    number, state, seen = args[0], args[1], " ".join(args[2:]).strip()
    row = rows(read(ROOT / DOC)).get(number)
    if not row:
        fail(f"{DOC}에 없는 번호입니다: {number}")
    written = row["state"] or "지킴"
    if state != written:
        fail(f"{number}은(는) 문서에 `{written}`입니다. `{state}`이(가) 맞으면 문서를 먼저 고칩니다.\n{row['line']}")
    # The old ones have none yet. They get it when somebody works on them
    if why := lacks(number, row, ROOT):
        fail(why)
    session["unchecked"].pop(number, None)
    session["checked"] = [*(it for it in session["checked"] if not it.startswith(f"{number} ")), f"{number} {state} ({seen})"]
    session.save()
    print(f"확인함: {number} {state} ({seen})\n{row['line']}")


def goal(args, session):
    why = " ".join(args[1:]).strip()
    if not args or args[0] != "그대로" or len(why) < 5:
        fail(f'목표가 그대로인 이유가 있어야 합니다: {RUN} goal 그대로 "이유". 바뀌었으면 {DOC}에 적습니다')
    session["said"], session["kept"] = [], [*session["kept"], why]
    session.save()
    print(f"목표는 그대로: {why} (사용자에게 보입니다)")


HOOKS = {"prompt": on_prompt, "before": before_tool, "after": after_tool, "stop": on_stop}
COMMANDS = {"use": use, "check": check, "goal": goal}


def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    name, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if name in HOOKS:
        data = json.load(sys.stdin)
        with Session(data.get("session_id", "unknown")).alone() as session:
            HOOKS[name](data, session)
    elif name in COMMANDS:
        with Session(os.environ.get("CLAUDE_CODE_SESSION_ID", "unknown")).alone() as session:
            COMMANDS[name](args, session)
    else:
        fail(__doc__)


if __name__ == "__main__":
    main()
