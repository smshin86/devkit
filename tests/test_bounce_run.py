import sys
sys.dont_write_bytecode = True

import importlib.util
import json
import os
import runpy
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
SCRIPT = SCRIPTS / "bounce.py"
FINISH = SCRIPTS / "finish.py"
DOCTOR = SCRIPTS / "doctor.py"

_spec = importlib.util.spec_from_file_location("devkit_bounce", SCRIPT)
BN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BN)
FIN = runpy.run_path(str(FINISH), run_name="devkit_finish")

GAP = ...   # 열쇠를 뺀다는 표시
DAY = "2026-12-01"
HEAD = "Stop hook feedback:"
M_BOUNCE = "시험 돌려보내기"
M_NOTE = "시험 알림"
M_ASK = "시험 명령 묻기"
CMD = "examplectl test --quick"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("CLAUDE_PROJECT_DIR", "DEVKIT_RESULT_NUDGE", "DEVKIT_BOUNCE", "DEVKIT_CHANGE_SCAN"):
        monkeypatch.delenv(k, raising=False)     # Claude Code 안에서 돌려도 같은 결과


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"; h.mkdir()
    return h


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"; p.mkdir()
    return p


def run(raw, home, cwd, env=None, timeout=30, script=SCRIPT):
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    e = {"PATH": os.environ["PATH"], "HOME": str(home)}
    e.update(env or {})
    return subprocess.run([sys.executable, "-I", "-S", str(script)], input=data, cwd=str(cwd),
                          env=e, capture_output=True, timeout=timeout)


def iso(ago):
    return datetime.fromtimestamp(time.time() - ago, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def touch(path, ago):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    t = time.time() - ago
    os.utime(str(path), (t, t))


def user_text(s, **top):
    return dict({"type": "user", "message": {"role": "user", "content": s}}, **top)


def base_line():
    return user_text("해 줘", timestamp=iso(1000))


def assistant_tool(name, id="t1", **inp):
    return {"type": "assistant", "message": {"role": "assistant",
            "content": [{"type": "tool_use", "id": id, "name": name, "input": inp}]}}


def assistant_text(s):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": s}]}}


def feedback(text, **top):
    return dict({"type": "user", "isMeta": True, "message": {"role": "user", "content": HEAD + "\n" + text}}, **top)


def edit(proj, name="a.py"):
    return assistant_tool("Edit", file_path=str(proj / name))


def bash_run(cmd=CMD, timeout=120000, bg=GAP, id="r1", name="Bash"):
    inp = {"command": cmd, "description": "시험"}
    if timeout is not GAP:
        inp["timeout"] = timeout
    if bg is not GAP:
        inp["run_in_background"] = bg
    return assistant_tool(name, id=id, **inp)


def bash_result(id="r1", is_error=False, tur=GAP, ts=GAP):
    block = {"type": "tool_result", "tool_use_id": id, "content": "ok"}
    if is_error is not GAP:
        block["is_error"] = is_error
    line = {"type": "user", "message": {"role": "user", "content": [block]}}
    line["toolUseResult"] = {"stdout": "ok", "stderr": "", "interrupted": False} if tur is GAP else tur
    if ts is GAP:
        line["timestamp"] = iso(500)
    elif ts is not None:
        line["timestamp"] = ts
    return line


def write_tx(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lines), encoding="utf-8")
    return path


def payload(tx, cwd, **over):
    d = {"hook_event_name": "Stop", "transcript_path": str(tx), "stop_hook_active": False,
         "last_assistant_message": "끝났다", "cwd": str(cwd)}
    d.update(over)
    return json.dumps(d, ensure_ascii=False)


def go(tmp_path, home, proj, lines, env=None, **over):
    tx = write_tx(tmp_path / "tx" / "t.jsonl", lines)
    return run(payload(tx, proj, **over), home, proj, env)


def decide_direct(tmp_path, home, proj, lines, fin=None, **over):
    tx = write_tx(tmp_path / "tx" / "d.jsonl", lines)
    return BN.decide(json.loads(payload(tx, proj, **over)), str(home), fin or FIN)


def write_allow(home, *rows):
    p = Path(home) / ".devkit-grow" / "block" / "allow.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(r + "\n" for r in rows), encoding="utf-8")
    return p


def root_of(p):
    return os.path.realpath(str(p))


def test_row(proj, secs=120, cmd=CMD):
    return BN.format_row("test", root_of(proj), DAY, secs, cmd)


test_row.__test__ = False


def silent(r):
    assert r.returncode == 0 and r.stdout == b"" and r.stderr == b""
    return True


def reason(r):
    assert r.returncode == 0 and r.stderr == b""
    if r.stdout == b"":
        return None
    assert r.stdout.endswith(b"\n") and r.stdout.count(b"\n") == 1
    v = json.loads(r.stdout.decode("ascii"))
    assert set(v) == {"decision", "reason"} and v["decision"] == "block"
    return v["reason"]


def text1(proj, why, secs=120, cmd=CMD):
    return BN.TEXT1 % {"why": why, "root": root_of(proj), "secs": secs, "ms": secs * 1000, "cmd": cmd}


def text2(proj, why, secs=120, cmd=CMD):
    return BN.TEXT2 % {"why": why, "root": root_of(proj), "secs": secs, "ms": secs * 1000, "cmd": cmd}


def note(secs=120):
    return BN.NOTE_TEXT % {"secs": secs}


def clean_pair(id="r1", cmd=CMD, timeout=120000):
    return [bash_run(cmd, timeout=timeout, id=id), bash_result(id)]


# ---------- 실행 · 결과 ----------

def test_run_exact_clean_passes(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    assert silent(go(tmp_path, home, proj, [base_line(), edit(proj)] + clean_pair()))


def test_run_strip(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    assert silent(go(tmp_path, home, proj, [base_line(), edit(proj)] + clean_pair(cmd="  " + CMD + "\t ")))


@pytest.mark.parametrize("cmd", [CMD + " -x", "cd /p && " + CMD, CMD + "; true"])
def test_run_appended_or_cd(tmp_path, home, proj, cmd):
    write_allow(home, test_row(proj))
    r = go(tmp_path, home, proj, [base_line(), edit(proj)] + clean_pair(cmd=cmd))
    assert reason(r) == text1(proj, BN.WHY_NONE)


def test_run_background(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    lines = [base_line(), edit(proj), bash_run(bg=True), bash_result()]
    assert reason(go(tmp_path, home, proj, lines)) == text1(proj, BN.WHY_NONE)
    lines = [base_line(), edit(proj), bash_run(bg=False), bash_result()]
    assert silent(go(tmp_path, home, proj, lines))


@pytest.mark.parametrize("secs,timeout,is_run", [
    (120, GAP, True), (120, 120000, True), (120, 120000.0, True), (120, 60000, False), (120, True, False),
    (30, GAP, False), (30, 30000, True),
])
def test_run_timeout_forms(tmp_path, home, proj, secs, timeout, is_run):
    write_allow(home, test_row(proj, secs=secs))
    lines = [base_line(), edit(proj), bash_run(timeout=timeout), bash_result()]
    r = go(tmp_path, home, proj, lines)
    if is_run:
        assert silent(r)
    else:
        assert reason(r) == text1(proj, BN.WHY_NONE, secs=secs)


def test_run_not_bash_or_sidechain(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    for name in ("PowerShell", "Task", "bash"):
        lines = [base_line(), edit(proj), bash_run(name=name), bash_result()]
        assert reason(go(tmp_path, home, proj, lines)) == text1(proj, BN.WHY_NONE), name
    side = dict(bash_run(), isSidechain=True)
    side_result = dict(bash_result(), isSidechain=True)
    assert reason(go(tmp_path, home, proj, [base_line(), edit(proj), side, side_result])) == text1(proj, BN.WHY_NONE)


@pytest.mark.parametrize("form", ["gap", "empty"])
def test_run_without_id_not_a_run(tmp_path, home, proj, form):
    write_allow(home, test_row(proj))
    run_line, result = bash_run(id=""), bash_result(id="")
    if form == "gap":                                    # id · tool_use_id 열쇠 자체가 없다
        del run_line["message"]["content"][0]["id"]
        del result["message"]["content"][0]["tool_use_id"]
    lines = [base_line(), edit(proj), run_line, result]
    assert reason(go(tmp_path, home, proj, lines)) == text1(proj, BN.WHY_NONE)


def test_result_broken_is_error(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    lines = [base_line(), edit(proj), bash_run(), bash_result(is_error=True, tur="Error: exit code 1")]
    assert reason(go(tmp_path, home, proj, lines)) == text1(proj, BN.WHY_BROKEN)


def test_result_interrupted(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    lines = [base_line(), edit(proj), bash_run(), bash_result(tur={"stdout": "", "interrupted": True})]
    assert reason(go(tmp_path, home, proj, lines)) == text1(proj, BN.WHY_BROKEN)


def test_result_timeout_note(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    tur = {"stdout": "", "interrupted": False, "timedOutAfterMs": 120000, "backgroundTaskId": "b1"}
    lines = [base_line(), edit(proj), bash_run(), bash_result(tur=tur)]
    assert reason(go(tmp_path, home, proj, lines)) == note(120) == BN.NOTE_TEXT % {"secs": 120}


def test_result_background_by_human(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    lines = [base_line(), edit(proj), bash_run(), bash_result(tur={"backgroundTaskId": "b1"})]
    assert silent(go(tmp_path, home, proj, lines))
    lines = [base_line(), edit(proj), bash_run(), bash_result(tur={"backgroundTaskId": "b1", "stdout": "x"})]
    assert silent(go(tmp_path, home, proj, lines))


def test_result_no_pair_or_not_dict(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    assert silent(go(tmp_path, home, proj, [base_line(), edit(proj), bash_run()]))
    assert silent(go(tmp_path, home, proj, [base_line(), edit(proj), bash_run(), bash_result(id="other")]))
    assert silent(go(tmp_path, home, proj, [base_line(), edit(proj), bash_run(), bash_result(tur="ok")]))


def test_result_is_error_absent(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    lines = [base_line(), edit(proj), bash_run(), bash_result(is_error=GAP)]
    assert silent(go(tmp_path, home, proj, lines))
    assert silent(go(tmp_path, home, proj, lines + [edit(proj, "b.py")]))
    clean = [base_line(), edit(proj), bash_run(), bash_result()]
    assert reason(go(tmp_path, home, proj, clean + [edit(proj, "b.py")])) == text1(proj, BN.WHY_CHANGED)


def test_last_run_order(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    broken = lambda id: [bash_run(id=id), bash_result(id=id, is_error=True, tur="Error")]
    tur = {"stdout": "", "interrupted": False, "timedOutAfterMs": 120000}
    timed = lambda id: [bash_run(id=id), bash_result(id=id, tur=tur)]
    start = [base_line(), edit(proj)]
    assert silent(go(tmp_path, home, proj, start + broken("r1") + clean_pair("r2")))
    assert reason(go(tmp_path, home, proj, start + clean_pair("r1") + broken("r2"))) == text1(proj, BN.WHY_BROKEN)
    assert silent(go(tmp_path, home, proj, start + timed("r1") + clean_pair("r2")))
    assert reason(go(tmp_path, home, proj, start + clean_pair("r1") + timed("r2"))) == note(120)


def test_edit_after_run(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    start = [base_line(), edit(proj)] + clean_pair()
    assert reason(go(tmp_path, home, proj, start + [edit(proj, "b.py")])) == text1(proj, BN.WHY_CHANGED)
    assert silent(go(tmp_path, home, proj, start + [edit(proj, ".devkit/note.md")]))


def test_bash_change_after_run(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    touch(proj / "a.py", 100)
    lines = [base_line(), edit(proj)] + clean_pair() + [assistant_tool("Bash", id="x1", command="echo 1")]
    assert reason(go(tmp_path, home, proj, lines)) == text1(proj, BN.WHY_CHANGED)


def test_bash_dot_dir_only_after_run(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    touch(proj / ".git" / "obj", 100)
    lines = [base_line(), edit(proj)] + clean_pair() + [assistant_tool("Bash", id="x1", command="echo 1")]
    assert silent(go(tmp_path, home, proj, lines))


def test_scan_gives_up(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    touch(proj / "a.py", 100)
    lines = [base_line(), edit(proj)] + clean_pair() + [assistant_tool("Bash", id="x1", command="echo 1")]
    got = decide_direct(tmp_path, home, proj, lines)
    assert got is not None and got[0] == "bounce1"
    quit_early = dict(FIN, changed_since=lambda *a, **k: False)
    assert decide_direct(tmp_path, home, proj, lines, fin=quit_early) is None


def test_scan_switch_off_skips_two(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    touch(proj / "a.py", 100)
    lines = [base_line(), edit(proj)] + clean_pair() + [assistant_tool("Bash", id="x1", command="echo 1")]
    assert reason(go(tmp_path, home, proj, lines)) == text1(proj, BN.WHY_CHANGED)
    assert silent(go(tmp_path, home, proj, lines, env={"DEVKIT_CHANGE_SCAN": "off"}))
    assert silent(go(tmp_path, home, proj, lines, env={"DEVKIT_CHANGE_SCAN": " OFF "}))
    # 앞의 Edit가 없으면 스위치가 finish의 훑기도 꺼서 8번 줄에서 조용해진다 — 그 까닭으로는 이 시험이 아무것도 보지 못한다
    no_edit = [base_line()] + clean_pair() + [assistant_tool("Bash", id="x1", command="echo 1")]
    assert reason(go(tmp_path, home, proj, no_edit)) == text1(proj, BN.WHY_CHANGED)


def test_result_time_unparseable(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    touch(proj / "a.py", 100)
    tail = [assistant_tool("Bash", id="x1", command="echo 1")]
    with_ts = [base_line(), edit(proj), bash_run(), bash_result()] + tail
    no_ts = [base_line(), edit(proj), bash_run(), bash_result(ts=None)] + tail
    assert reason(go(tmp_path, home, proj, with_ts)) == text1(proj, BN.WHY_CHANGED)
    assert silent(go(tmp_path, home, proj, no_ts))
    # 직접 단언: 시각이 없으면 ②(훑기)를 건너뛰어 통과이고, 시각이 있으면 훑기를 한 번 부른다 — 「② 건너뜀」과 「예외로 조용함」을 가른다
    calls = []
    fin = dict(FIN, changed_since=lambda *a, **k: calls.append(a) or False)
    turn = with_ts[1:]                       # 기준 줄 뒤 — Edit · 실행 · 결과 · 뒤 Bash(바꿀 수 있는 도구)
    i = 1                                    # 실행 줄
    assert BN.passed(turn, i, None, str(proj), str(proj), fin) is True
    assert calls == []
    assert BN.passed(turn, i, time.time() - 500, str(proj), str(proj), fin) is True
    assert len(calls) == 1


# ---------- 글 1 · 글 2 · 알림 · 천장 ----------

# 계획 0.2의 글 셋 — 구현의 상수에서 만들지 않고 글자로 박는다(서식 자리도 그대로 · WAIT 줄만 finish의 것)
PLAN_TEXT1 = "\n".join((
    "시험 돌려보내기(1/2): 이번에 파일을 고쳤는데, 승인된 시험 명령이 마지막 고침 뒤에 통과한 기록이 없다 — %(why)s.",
    FIN["WAIT"],
    "아니면 프로젝트 뿌리(%(root)s)에서 아래 한 줄을 글자 그대로 돌린다 — 앞뒤에 아무것도 덧붙이지 않고, 뒤에서 돌리지 않고, 상한 %(secs)d초(timeout %(ms)d)로. 뿌리로 옮겨야 하면 옮기는 명령을 따로 한 번 부른 뒤 이 줄만 친다.",
    "%(cmd)s",
    "상한에 걸리면 다시 돌리지 않는다. 깨지면 이번에 내가 고친 것 때문인지 먼저 본다. 그렇다면 고치고 같은 줄을 다시 돌린다. 아니라면(원래 깨져 있었거나 이 환경에서만 깨지면) 고치지 말고 끝 보고의 첫 줄에 `시험이 깨진 채 끝남`이라 적고 까닭을 적는다.",
    "시험을 지우거나 건너뛰게 하거나 기대값을 바꿔서 통과시키지 않는다. 시험이나 이 명령이 부르는 파일을 고쳤으면 끝 보고에 적는다.",
))
PLAN_TEXT2 = "\n".join((
    "시험 돌려보내기(2/2): 승인된 시험 명령이 아직 마지막 고침 뒤에 통과하지 않았다 — %(why)s.",
    FIN["WAIT"],
    "아니면 프로젝트 뿌리(%(root)s)에서 아래 한 줄을 글자 그대로, 상한 %(secs)d초(timeout %(ms)d)로 한 번 더 돌린다.",
    "%(cmd)s",
    "통과하면 끝 보고를 이어 간다. 통과시키지 못하면 더 붙들지 말고 끝낸다 — 끝 보고의 첫 줄에 `시험이 깨진 채 끝남`이라고 적고, 무엇이 깨졌는지와 해 본 것을 적는다. 시험을 약하게 고쳐 통과시키지 않는다.",
))
PLAN_NOTE = "\n".join((
    "시험 알림: 승인된 시험 명령이 상한 %(secs)d초 안에 끝나지 않았다. 다시 돌리지 않는다.",
    "뒤로 넘어간 그 명령이 아직 돌고 있으면 멈춘다.",
    "끝 보고의 첫머리에 `시험 명령이 상한 %(secs)d초 안에 끝나지 않음`이라고 한 줄 적는다 — 더 좁힌 명령으로 바꾸거나 상한을 올리는 것은 사용자가 정한다.",
    FIN["WAIT"],
))


def test_texts_match_plan():
    assert [len(t.split("\n")) for t in (PLAN_TEXT1, PLAN_TEXT2, PLAN_NOTE)] == [6, 5, 4]
    assert BN.TEXT1 == PLAN_TEXT1
    assert BN.TEXT2 == PLAN_TEXT2
    assert BN.NOTE_TEXT == PLAN_NOTE


def test_text1_exact(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    got = reason(go(tmp_path, home, proj, [base_line(), edit(proj)]))
    want = BN.TEXT1 % {"why": BN.WHY_NONE, "root": root_of(proj), "secs": 120, "ms": 120000, "cmd": CMD}
    assert got == want and got.startswith("시험 돌려보내기(1/2): ")
    assert len(got.split("\n")) == 6 and got.split("\n")[3] == CMD and not got.endswith("\n")
    assert got.split("\n")[1] == BN.WAIT


def test_text2_exact(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    lines = [base_line(), edit(proj), feedback(M_BOUNCE + "(1/2) …"), assistant_tool("Bash", id="x1", command="echo 1")]
    got = reason(go(tmp_path, home, proj, lines, stop_hook_active=True))
    want = BN.TEXT2 % {"why": BN.WHY_NONE, "root": root_of(proj), "secs": 120, "ms": 120000, "cmd": CMD}
    assert got == want and got.startswith("시험 돌려보내기(2/2): ")
    assert len(got.split("\n")) == 5 and got.split("\n")[3] == CMD


def test_secs_custom(tmp_path, home, proj):
    write_allow(home, test_row(proj, secs=30))
    got = reason(go(tmp_path, home, proj, [base_line(), edit(proj)]))
    assert "상한 30초(timeout 30000)" in got and got == text1(proj, BN.WHY_NONE, secs=30)
    assert silent(go(tmp_path, home, proj, [base_line(), edit(proj)] + clean_pair(timeout=30000)))


def test_bounce_then_note_then_silent(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    tur = {"stdout": "", "interrupted": False, "timedOutAfterMs": 120000, "backgroundTaskId": "b1"}
    lines = [base_line(), edit(proj), feedback(M_BOUNCE + "(1/2) …"), bash_run(), bash_result(tur=tur)]
    assert reason(go(tmp_path, home, proj, lines, stop_hook_active=True)) == note(120)
    assert silent(go(tmp_path, home, proj, lines + [feedback(M_NOTE + ": …")], stop_hook_active=True))


def test_two_bounces_then_silent(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    broken = lambda id: [bash_run(id=id), bash_result(id=id, is_error=True, tur="Error")]
    one = [base_line(), edit(proj), feedback(M_BOUNCE + "(1/2) …")] + broken("r1")
    assert reason(go(tmp_path, home, proj, one, stop_hook_active=True)) == text2(proj, BN.WHY_BROKEN)
    two = one + [feedback(M_BOUNCE + "(2/2) …")] + broken("r2")
    assert silent(go(tmp_path, home, proj, two, stop_hook_active=True))


def test_compact_keeps_count(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    tool = assistant_tool("Bash", id="x1", command="echo 1")
    lines = [user_text("옛 부탁"), edit(proj), feedback(M_BOUNCE + "(1/2) …"), tool,
             user_text("요약", isCompactSummary=True), edit(proj, "b.py"), feedback(M_BOUNCE + "(2/2) …"), tool]
    assert silent(go(tmp_path, home, proj, lines, stop_hook_active=True))


def _notification():
    return dict(user_text("<task-notification>끝났다</task-notification>"), origin={"kind": "task-notification"})


def test_notification_woken_turn(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    tool = assistant_tool("Bash", id="x1", command="echo 1")
    lines = [base_line(), edit(proj), feedback(M_BOUNCE + "(1/2) …"), tool, feedback(M_BOUNCE + "(2/2) …"), tool,
             assistant_text("보고"), _notification()] + [bash_run(), bash_result(is_error=True, tur="Error")]
    assert silent(go(tmp_path, home, proj, lines, stop_hook_active=True))


def test_notification_after_closed_turn(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    tool = assistant_tool("Bash", id="x1", command="echo 1")
    lines = [base_line(), edit(proj), feedback(M_BOUNCE + "(1/2) …"), tool, feedback(M_BOUNCE + "(2/2) …"), tool,
             assistant_text(FIN["MARK"] + " 했다"), _notification(), edit(proj, "b.py")] + \
            [bash_run(), bash_result(is_error=True, tur="Error")]
    # 알림이 새 기준 줄이라 그 뒤에는 되먹임 줄이 없다 — 새 차례의 첫 끝내기이므로 stop_hook_active는 거짓이다
    assert reason(go(tmp_path, home, proj, lines, stop_hook_active=False)) == text1(proj, BN.WHY_BROKEN)


def test_row3_wins_over_broken_run(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    lines = [base_line(), edit(proj), feedback(M_ASK + ": …"), bash_run(), bash_result(is_error=True, tur="Error")]
    assert silent(go(tmp_path, home, proj, lines, stop_hook_active=True))


def test_row5_fills_early(tmp_path, home, proj):
    write_allow(home, test_row(proj))
    tool = assistant_tool("Bash", id="x1", command="echo 1")
    lines = [base_line(), edit(proj)]
    for _ in range(3):
        lines += [feedback(FIN["REASON"]), tool]
    lines += [feedback(M_BOUNCE + "(1/2) …"), bash_run(), bash_result(is_error=True, tur="Error")]
    assert silent(go(tmp_path, home, proj, lines, stop_hook_active=True))
    assert reason(go(tmp_path, home, proj, lines[:6] + lines[8:], stop_hook_active=True)) == text2(proj, BN.WHY_BROKEN)


def test_korean_quote_cmd_roundtrip(tmp_path, home, proj):
    cmd = "examplectl test '한글 이름'"
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"}
    w = subprocess.run([sys.executable, "-I", "-S", str(DOCTOR), "allow", "test", "--project", str(proj), "--secs", "120",
                        "--cmd", cmd], env=env, capture_output=True, timeout=30)
    assert w.returncode == 0, w.stdout
    r = go(tmp_path, home, proj, [base_line(), edit(proj)])
    r.stdout.decode("ascii")
    got = reason(r)
    assert got == text1(proj, BN.WHY_NONE, cmd=cmd) and got.split("\n")[3] == cmd


def test_markers_own_text_all():
    templates = {"bounce": (BN.TEXT1, BN.TEXT2), "note": (BN.NOTE_TEXT,), "ask": (BN.ASK_TEXT,)}
    for t in templates["bounce"]:
        assert M_BOUNCE in t and M_NOTE not in t and M_ASK not in t
    assert M_NOTE in BN.NOTE_TEXT and M_BOUNCE not in BN.NOTE_TEXT and M_ASK not in BN.NOTE_TEXT
    assert M_ASK in BN.ASK_TEXT and M_BOUNCE not in BN.ASK_TEXT and M_NOTE not in BN.ASK_TEXT
    for t in (BN.TEXT1, BN.TEXT2, BN.NOTE_TEXT):
        assert not t.endswith("\n")
    assert (BN.WHY_NONE, BN.WHY_BROKEN, BN.WHY_CHANGED) == (
        "글자 그대로 · 승인된 상한으로 돌린 기록이 없다", "마지막 실행이 깨졌다", "통과한 뒤에 파일이 바뀌었다")
    assert [len(t.split("\n")) for t in (BN.TEXT1, BN.TEXT2, BN.NOTE_TEXT)] == [6, 5, 4]
