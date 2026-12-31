"""The hook that keeps sessions to docs/REQUIREMENTS.md, as Claude Code runs it: JSON goes in, and what it prints decides."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parents[1]
SCRIPT = ".claude/hooks/requirements.py"
DOC = """# 요구
## 2. 모델
| 번호 | 요구와 원문 | 상태 | 지금 |
|---|---|---|---|
| M1 | **바꿀 수 있음.** "말" (12-25 12:50) | 일부 | 하나도 없음 |
| M2 | **옛것.** "말" (12-25 12:50) | 코드만 됨 | |
| M3 | **화면.** `Slots.kt` (12-25 12:50, 폰) | 없음 | |
### 2-4. 값
**전역**

| 항목 | 상태 | 빠진 것 |
|---|---|---|
| 턴 | 없음 | |

## 6. 방법
| 번호 | 요구와 원문 |
|---|---|
| D1 | **코틀린.** |
"""


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "repo/.claude/hooks").mkdir(parents=True)
    root = tmp_path / "repo"
    shutil.copy(REPO / SCRIPT, root / SCRIPT)
    for name, text in {"docs/REQUIREMENTS.md": DOC, "android/Slots.kt": "a", "android/SlotsTest.kt": "a"}.items():
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text(text, "utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def run(repo, *args, given=None, session="one"):
    env = {**os.environ, "CLAUDE_CODE_SESSION_ID": session, "REQUIREMENTS_STATE": str(repo.parent / "state")}
    stdin = json.dumps({"session_id": session, "cwd": str(repo), **(given or {})})
    done = subprocess.run([sys.executable, "-I", str(repo / SCRIPT), *args], input=stdin, capture_output=True, encoding="utf-8", env=env)
    assert not done.stderr, done.stderr
    return done


def hook(repo, name, **given):
    out = run(repo, name, given=given).stdout
    return json.loads(out) if out.startswith("{") else out


def edit(repo, file="android/Slots.kt", old="a", new="b"):
    """@return why it was denied"""
    call = {"tool_name": "Edit", "tool_input": {"file_path": str(repo / file), "old_string": old, "new_string": new}}
    if answer := hook(repo, "before", **call):
        assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
        return answer["hookSpecificOutput"]["permissionDecisionReason"]
    path = repo / file
    path.write_text(path.read_text("utf-8").replace(old, new), "utf-8")
    hook(repo, "after", **call)
    return None


def shell(repo, change=lambda: None, command="python change.py", number="1"):
    call = {"tool_name": "Bash", "tool_input": {"command": command}, "tool_use_id": number}
    if answer := hook(repo, "before", **call):
        return answer["hookSpecificOutput"]["permissionDecisionReason"]
    change()
    answer = hook(repo, "after", **call)
    return answer["reason"] if answer else None


def test_code_needs_a_number_first(repo):
    assert "요구 번호" in edit(repo)
    assert run(repo, "use", "M9").returncode == 1
    named = run(repo, "use", "M1")
    assert "바꿀 수 있음" in named.stdout, "The wish itself is read again"
    assert edit(repo) is None


def test_documents_need_no_number(repo):
    (repo / "docs/OTHER.md").write_text("a", "utf-8")
    assert edit(repo, "docs/OTHER.md") is None
    assert not hook(repo, "stop")


def test_the_state_has_to_be_checked_after_the_last_change(repo):
    run(repo, "use", "M1")
    edit(repo)
    assert "check M1" in hook(repo, "stop")["reason"]
    wrong = run(repo, "check", "M1", "코드만 됨", "다 했습니다")
    assert wrong.returncode == 1 and "`일부`" in wrong.stdout
    assert run(repo, "check", "M1", "일부", "Slots.kt를 봄").returncode == 0
    assert "M1 일부" in hook(repo, "stop")["systemMessage"]
    edit(repo, old="b", new="c")
    assert hook(repo, "stop")["decision"] == "block"


def test_a_session_is_let_go_in_the_end_and_the_user_is_told(repo):
    run(repo, "use", "M1")
    edit(repo)
    assert [hook(repo, "stop").get("decision") for _ in range(3)] == ["block"] * 3
    assert "확인하지 않고" in hook(repo, "stop")["systemMessage"]


def test_work_without_a_requirement_says_why(repo):
    assert run(repo, "use", "없음").returncode == 1
    run(repo, "use", "없음", "빌드 오류 고치기")
    assert edit(repo) is None
    assert hook(repo, "stop") == ""


def test_done_needs_evidence(repo):
    doc = "docs/REQUIREMENTS.md"
    row = "| 일부 | 하나도 없음 |"
    assert "근거" in edit(repo, doc, row, "| 코드만 됨 | 다 됨 |")
    assert "근거" in edit(repo, doc, row, "| 코드만 됨 | `NoSuchTest` |")
    assert "없는 상태" in edit(repo, doc, row, "| 됨 | `SlotsTest` |")
    assert edit(repo, doc, row, "| 코드만 됨 | `SlotsTest` |") is None
    assert "언제" in edit(repo, doc, "| 코드만 됨 | `SlotsTest` |", "| 게임에서 확인됨 | `SlotsTest` |")
    assert edit(repo, doc, "| 코드만 됨 | `SlotsTest` |", "| 게임에서 확인됨 | 12-31 폰에서 두 모델을 바꿔 봄 |") is None


def test_the_words_of_the_user_are_no_evidence(repo):
    assert "근거" in edit(repo, "docs/REQUIREMENTS.md", "폰) | 없음 | |", "폰) | 코드만 됨 | |")
    assert "언제" in edit(repo, "docs/REQUIREMENTS.md", "폰) | 없음 | |", "폰) | 게임에서 확인됨 | |")


def test_values_without_a_number_need_evidence_too(repo):
    assert "턴" in edit(repo, "docs/REQUIREMENTS.md", "| 턴 | 없음 | |", "| 턴 | 코드만 됨 | |")


def test_an_old_row_gets_its_evidence_when_somebody_works_on_it(repo):
    assert "근거" in run(repo, "check", "M2", "코드만 됨", "예전부터 됨").stdout


def test_a_shell_is_no_way_around(repo):
    code, doc = repo / "android/Slots.kt", repo / "docs/REQUIREMENTS.md"
    assert "요구 번호" in shell(repo, command="sed -i s/a/b/ android/Slots.kt")
    assert "요구 번호" in shell(repo, command="cat > android/Slots.kt <<'E'\nb\nE")
    assert shell(repo, command="grep -rn a android/Slots.kt 2>/dev/null | head > /tmp/out.txt") is None
    assert "코드를 바꿨습니다" in shell(repo, lambda: code.write_text("b", "utf-8"))
    assert "번호 없이" in hook(repo, "stop")["reason"]
    # Naming it afterwards does not make up for the check
    run(repo, "use", "M1")
    assert "check M1" in hook(repo, "stop")["reason"]
    run(repo, "check", "M1", "일부", "Slots.kt를 봄")

    text = doc.read_text("utf-8")
    assert "근거 없이" in shell(repo, lambda: doc.write_text(text.replace("| 일부 | 하나도 없음 |", "| 코드만 됨 | |"), "utf-8"))
    assert "근거" in hook(repo, "stop")["reason"]
    doc.write_text(text, "utf-8")
    assert "systemMessage" in hook(repo, "stop")


def test_every_message_brings_the_rules_back(repo):
    run(repo, "use", "M1")
    assert "M1" in hook(repo, "prompt") and "REQUIREMENTS.md" in hook(repo, "prompt")


def say(repo, text):
    return hook(repo, "prompt", prompt=text)


def test_a_changed_goal_has_to_be_written_down(repo):
    doc = repo / "docs/REQUIREMENTS.md"
    at = say(repo, "이제 브레이크 수도 모델한테 넘겨").splitlines()[0].split("시각: ")[1]
    assert "브레이크 수도" in hook(repo, "stop")["reason"]
    # Without the words themselves it isn't written
    text = doc.read_text("utf-8")
    doc.write_text(text + f"\n| M4 | 브레이크 ({at}) | 없음 | |\n", "utf-8")
    assert "브레이크 수도" in hook(repo, "stop")["reason"]
    doc.write_text(text + f'\n| M4 | **브레이크.** "브레이크 수도 모델한테 넘겨" ({at}) | 없음 | |\n', "utf-8")
    assert not hook(repo, "stop")


def test_a_goal_that_stays_needs_a_reason(repo):
    say(repo, "어떻게 됐어")
    say(repo, "응")
    assert "어떻게 됐어" in (reason := hook(repo, "stop")["reason"]) and "응" in reason
    assert run(repo, "goal", "그대로").returncode == 1
    assert run(repo, "goal", "그대로", "진행을 물어보심").returncode == 0
    assert "진행을 물어보심" in hook(repo, "stop")["systemMessage"]
    assert not hook(repo, "stop")
    say(repo, "그럼 빼자")
    assert hook(repo, "stop")["decision"] == "block", "Every message counts anew"


def test_notices_are_not_the_user(repo):
    say(repo, "<task-notification>done</task-notification>")
    assert not hook(repo, "stop")
    say(repo, '<pasted_content id="1">이대로 해줘</pasted_content>')
    assert hook(repo, "stop")["decision"] == "block"


def test_rules_have_no_state(repo):
    run(repo, "use", "D1")
    edit(repo)
    assert run(repo, "check", "D1", "지킴", "코틀린만 고침").returncode == 0
    assert "D1" in hook(repo, "stop")["systemMessage"]


def test_other_sessions_have_their_own_numbers(repo):
    run(repo, "use", "M1", session="other")
    assert "요구 번호" in edit(repo)


def test_a_worktree_is_a_checkout_of_its_own(repo):
    (repo / ".claude/worktrees/x/android").mkdir(parents=True)
    (repo / ".claude/worktrees/x/android/A.kt").write_text("a", "utf-8")
    assert "요구 번호" in edit(repo, ".claude/worktrees/x/android/A.kt")


def test_the_document_uses_only_known_states():
    sys.path.insert(0, str(REPO / ".claude/hooks"))
    import requirements
    found = requirements.rows((REPO / "docs/REQUIREMENTS.md").read_text("utf-8"))
    assert len(found) > 150
    assert {row["state"] for row in found.values()} <= {None, *requirements.STATES}
