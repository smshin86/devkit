import sys
sys.dont_write_bytecode = True

import importlib.util
import io
import json
import os
import runpy
import shlex
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
SCRIPT = SCRIPTS / "bounce.py"
FINISH = SCRIPTS / "finish.py"
DOCTOR = SCRIPTS / "doctor.py"
HOOKS = KIT / "hooks/hooks.json"

_spec = importlib.util.spec_from_file_location("devkit_bounce", SCRIPT)
BN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BN)
FIN = runpy.run_path(str(FINISH), run_name="devkit_finish")

GAP = ...   # payload에서 열쇠를 뺀다는 표시
DAY = "2026-12-01"
HEAD = "Stop hook feedback:"
M_BOUNCE = "시험 돌려보내기"
M_NOTE = "시험 알림"
M_ASK = "시험 명령 묻기"
BROKEN = "시험이 깨진 채 끝남"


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


def snap(d):
    d = Path(d)
    return {str(f.relative_to(d)): f.read_bytes() for f in sorted(d.rglob("*"))
            if f.is_file() and "__pycache__" not in f.parts}


def user_text(s, **top):
    return dict({"type": "user", "message": {"role": "user", "content": s}}, **top)


def assistant_tool(name, id="t1", **inp):
    return {"type": "assistant", "message": {"role": "assistant",
            "content": [{"type": "tool_use", "id": id, "name": name, "input": inp}]}}


def assistant_text(s):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": s}]}}


def feedback(text, **top):
    return dict({"type": "user", "isMeta": True, "message": {"role": "user", "content": HEAD + "\n" + text}}, **top)


def feedback_blocks(text):
    return {"type": "user", "isMeta": True, "message": {"role": "user", "content": [{"type": "text", "text": HEAD + "\n" + text}]}}


def write_tx(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lines), encoding="utf-8")
    return path


def payload(tx, cwd, **over):
    d = {"hook_event_name": "Stop", "transcript_path": str(tx), "stop_hook_active": False,
         "last_assistant_message": "끝났다", "cwd": str(cwd)}
    for k, v in over.items():
        if v is GAP:
            d.pop(k, None)
        else:
            d[k] = v
    return json.dumps(d, ensure_ascii=False)


def go(tmp_path, home, proj, lines, env=None, **over):
    tx = write_tx(tmp_path / "tx" / "t.jsonl", lines)
    cwd = over.pop("cwd", proj)
    return run(payload(tx, cwd, **over), home, proj, env)


def allow_file(home):
    return Path(home) / ".devkit-grow" / "block" / "allow.md"


def write_allow(home, *rows):
    p = allow_file(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(r + "\n" for r in rows), encoding="utf-8")
    return p


def root_of(p):
    return os.path.realpath(str(p))


def notest_row(proj):
    return BN.format_row("no-test", root_of(proj), DAY)


def silent(r):
    assert r.returncode == 0 and r.stdout == b"" and r.stderr == b""
    return True


def verdict(r):
    assert r.returncode == 0 and r.stderr == b""
    if r.stdout == b"":
        return None
    assert r.stdout.endswith(b"\n") and r.stdout.count(b"\n") == 1
    return json.loads(r.stdout.decode("ascii"))


def is_ask(r):
    v = verdict(r)
    return v is not None and v["decision"] == "block" and v["reason"].startswith("시험 명령 묻기:")


def ask_lines(proj, *after):
    return [user_text("해 줘"), assistant_tool("Edit", file_path=str(proj / "a.py"))] + list(after)


def own(mark, text="…"):
    return feedback(mark + text)


def ask_text(root):
    return BN.ASK_TEXT % {"root": root, "qroot": shlex.quote(root), "doctor": shlex.quote(str(DOCTOR))}


# ---------- 판정 0–10 ----------

@pytest.mark.parametrize("val", ["off", " Off "])
def test_row0_off(tmp_path, home, proj, val):
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj)))
    assert silent(go(tmp_path, home, proj, ask_lines(proj), env={"DEVKIT_BOUNCE": val}))


def test_row1_bad_input(tmp_path, home, proj):
    tx = write_tx(tmp_path / "tx" / "t.jsonl", ask_lines(proj))
    good = json.loads(payload(tx, proj))
    assert is_ask(run(json.dumps(good), home, proj))
    cases = [b"", b"{nope", b"[]", b"\xff\xfe",
             json.dumps(dict(good, stop_hook_active="true")),
             json.dumps(dict(good, last_assistant_message=None)),
             json.dumps(dict(good, cwd="")),
             json.dumps(dict(good, transcript_path=str(tmp_path / "none.jsonl"))),
             json.dumps(dict(good, transcript_path=str(tmp_path))),
             json.dumps(dict(good, permission_mode="plan")),
             payload(tx, proj, stop_hook_active=GAP),          # 열쇠가 없다
             json.dumps(dict(good, stop_hook_active=0)),       # bool이 아닌 거짓
             json.dumps(dict(good, stop_hook_active=None))]
    for raw in cases:
        assert silent(run(raw, home, proj)), raw


def test_row2_active_without_feedback(tmp_path, home, proj):
    assert silent(go(tmp_path, home, proj, ask_lines(proj), stop_hook_active=True))
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj, feedback(FIN["REASON"])), stop_hook_active=True))


@pytest.mark.parametrize("mark", [M_ASK, M_NOTE])
def test_row3_after_ask_or_note(tmp_path, home, proj, mark):
    lines = ask_lines(proj, own(mark), assistant_tool("Bash", command="echo"))
    assert silent(go(tmp_path, home, proj, lines, stop_hook_active=True))


def test_row4_two_bounces(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    two = ask_lines(proj, own(M_BOUNCE), tool, own(M_BOUNCE), tool)
    assert silent(go(tmp_path, home, proj, two, stop_hook_active=True))
    one = ask_lines(proj, own(M_BOUNCE), tool)
    assert is_ask(go(tmp_path, home, proj, one, stop_hook_active=True))


@pytest.mark.parametrize("n,loud", [(3, True), (4, False)])
def test_row5_four_feedback(tmp_path, home, proj, n, loud):
    tool = assistant_tool("Bash", command="echo")
    lines = ask_lines(proj)
    for _ in range(n):
        lines += [feedback(FIN["REASON"]), tool]
    r = go(tmp_path, home, proj, lines, stop_hook_active=True)
    assert is_ask(r) if loud else silent(r)


def test_two_hooks_in_one_feedback_line(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    both = lambda: feedback(FIN["REASON"] + "\n" + M_BOUNCE + "(1/2): …")
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj, both(), tool), stop_hook_active=True))
    assert silent(go(tmp_path, home, proj, ask_lines(proj, both(), tool, both(), tool), stop_hook_active=True))


def test_feedback_order_either_way(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    a = ask_lines(proj, feedback(FIN["REASON"]), own(M_BOUNCE), tool)
    b = ask_lines(proj, own(M_BOUNCE), feedback(FIN["REASON"]), tool)
    ra, rb = go(tmp_path, home, proj, a, stop_hook_active=True), go(tmp_path, home, proj, b, stop_hook_active=True)
    assert is_ask(ra) and is_ask(rb) and ra.stdout == rb.stdout


def test_row6_no_tool_after_bounce(tmp_path, home, proj):
    assert silent(go(tmp_path, home, proj, ask_lines(proj, own(M_BOUNCE), assistant_text("말만")), stop_hook_active=True))
    assert silent(go(tmp_path, home, proj, ask_lines(proj, own(M_BOUNCE)), stop_hook_active=True))
    lines = ask_lines(proj, own(M_BOUNCE), assistant_tool("Bash", command="echo"))
    assert is_ask(go(tmp_path, home, proj, lines, stop_hook_active=True))


def test_row7_broken_head(tmp_path, home, proj):
    for last in (BROKEN + " — 까닭", "\n\n  " + BROKEN + " — 까닭"):
        assert silent(go(tmp_path, home, proj, ask_lines(proj), last_assistant_message=last))
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj), last_assistant_message="보고\n" + BROKEN))


def test_last_message_from_input_only(tmp_path, home, proj):
    said = assistant_text(BROKEN + " — 까닭")
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj, said), last_assistant_message="끝났다"))
    assert silent(go(tmp_path, home, proj, ask_lines(proj), last_assistant_message=BROKEN + " — 까닭"))


def test_row8_nothing_edited(tmp_path, home, proj):
    lines = [user_text("해 줘"), assistant_tool("Read", file_path=str(proj / "a.py"))]
    assert silent(go(tmp_path, home, proj, lines))


def test_row8_bounced_counts_as_edited(tmp_path, home, proj):
    lines = [user_text("해 줘"), assistant_tool("Read", file_path="x"), own(M_BOUNCE), assistant_tool("Read", file_path="x")]
    tx = write_tx(tmp_path / "tx" / "t.jsonl", lines)
    data = json.loads(payload(tx, proj, stop_hook_active=True))
    fin = dict(FIN, should_speak=lambda d: False)
    got = BN.decide(data, str(home), fin)
    assert got is not None and got[0] == "ask"
    tx2 = write_tx(tmp_path / "tx" / "t2.jsonl", lines[:2] + lines[3:])
    assert BN.decide(json.loads(payload(tx2, proj, stop_hook_active=False)), str(home), fin) is None


def test_row9_no_test(tmp_path, home, proj):
    write_allow(home, notest_row(proj))
    assert silent(go(tmp_path, home, proj, ask_lines(proj)))


def test_row10_ask_first(tmp_path, home, proj):
    r = go(tmp_path, home, proj, ask_lines(proj))
    v = verdict(r)
    assert set(v) == {"decision", "reason"} and v["decision"] == "block"
    assert v["reason"] == ask_text(root_of(proj))
    assert str(DOCTOR) in v["reason"] and os.path.isabs(str(DOCTOR))


def test_row10_ask_once_in_tail(tmp_path, home, proj):
    lines = [user_text("앞"), assistant_tool("Edit", file_path=str(proj / "a.py")), own(M_ASK),
             user_text("다음"), assistant_tool("Edit", file_path=str(proj / "b.py"))]
    assert silent(go(tmp_path, home, proj, lines))


def test_row10_other_root_and_broken_row(tmp_path, home, proj):
    other = "- test | /home/devkit-test/example-org | %s | 120 | examplectl test --quick" % DAY
    write_allow(home, other)
    v = verdict(go(tmp_path, home, proj, ask_lines(proj)))
    assert v["reason"] == ask_text(root_of(proj)) and "examplectl test" not in v["reason"]
    broken = "- test | %s | %s | 5 | examplectl test --quick" % (root_of(proj), DAY)
    write_allow(home, broken)
    v = verdict(go(tmp_path, home, proj, ask_lines(proj)))
    assert v["reason"] == ask_text(root_of(proj)) and "examplectl test" not in v["reason"]


def test_row10_empty_or_run_only(tmp_path, home, proj):
    p = allow_file(home)
    p.parent.mkdir(parents=True)
    for body in ("", "\n# 주석\n\n", BN.format_row("run", root_of(proj), DAY) + "\n"):
        p.write_text(body, encoding="utf-8")
        assert is_ask(go(tmp_path, home, proj, ask_lines(proj))), body


def test_row10_unreadable_allow_silent(tmp_path, home, proj):
    p = allow_file(home)
    p.parent.mkdir(parents=True)
    p.mkdir()
    assert silent(go(tmp_path, home, proj, ask_lines(proj)))
    p.rmdir()
    p.write_bytes(b"#" * 32769)
    assert silent(go(tmp_path, home, proj, ask_lines(proj)))


# 계획 0.3의 묻기 글 — 구현의 상수에서 만들지 않고 글자로 박는다(서식 자리도 그대로)
PLAN_ASK = "\n".join((
    "시험 명령 묻기: 이번에 파일을 고쳤는데, 이 프로젝트(%(root)s)에는 사용자가 승인한 시험 명령이 없다.",
    "사용자의 답을 기다리는 중이면 아무것도 더 하지 말고 그대로 멈춘다 — 다음에 답을 받을 때 함께 묻는다.",
    "아니면 프로젝트를 읽고 2분 안에 끝나는 시험 명령 후보를 하나 고른다 — 한 프로그램을 부르는 한 줄(잇는 기호 없이). 승인받기 전에는 돌리지 않는다.",
    "후보 한 줄을 사용자에게 글자 그대로 보이고, 적어 둘지 · 다른 명령을 쓸지 · 시험 명령 없이 갈지를 묻는다.",
    "답을 받으면 아래에서 맞는 줄을 돌린다. 물음이 뜨면 사용자가 거기서 허락한다. 물음이 거부되거나 쓰지 못하면 그 한 줄을 사용자에게 보이고 사용자의 터미널에서 치게 한다.",
    "  python3 %(doctor)s allow test --project %(qroot)s --secs 120 --cmd '<명령>'",
    "  python3 %(doctor)s allow no-test --project %(qroot)s",
    "승인된 뒤에 그 명령을 글자 그대로 한 번 돌려(앞뒤에 아무것도 붙이지 않고, 상한은 도구의 timeout 값으로 — 120초면 timeout 120000), 상한 안에 통과하는지와 돈 시험이 0개가 아닌지 보고 사용자에게 말한다.",
    "답할 사람이 없는 실행이면 묻지 않고 후보도 돌리지 않는다 — 끝 보고 끝에 「승인된 시험 명령이 없다」고 한 줄 적는다.",
))


def test_ask_text_matches_plan():
    assert len(PLAN_ASK.split("\n")) == 9
    assert BN.ASK_TEXT == PLAN_ASK


PLAN_CHECK_LINE = (
    "- 돌려보내는 글이 실어 왔거나 허락 기록에 있는 시험 명령은 적어도 그것을 글자 그대로, 프로젝트 뿌리에서, 적힌 상한으로 돌린다 — 나머지 검사·시험은 위 줄대로 한다. "
    "상한은 명령을 부르는 도구의 timeout 값으로 준다(120초면 timeout 120000) — 명령 앞에 timeout을 붙이거나 뒤에 다른 명령을 이으면 돌린 것으로 치지 않아 끝낼 때 한 번 더 돌리게 된다. "
    "그 뒤에 파일을 더 고쳤으면 끝내기 전에 한 번 더 돌린다."
)


def test_check_skill_tells_how_to_give_limit():
    lines = (KIT / "skills" / "check" / "SKILL.md").read_text(encoding="utf-8").split("\n")
    found = [ln for ln in lines if ln.startswith("- 돌려보내는 글이 실어 왔거나")]
    assert len(found) == 1
    assert found[0] == PLAN_CHECK_LINE


def test_ask_text_quotes_root(tmp_path, home):
    spaced = tmp_path / "my proj"; spaced.mkdir()
    v = verdict(go(tmp_path, home, spaced, ask_lines(spaced)))
    root = root_of(spaced)
    assert v["reason"] == ask_text(root)
    first = v["reason"].split("\n")[0]
    assert "(%s)" % root in first and "'" not in first
    assert "--project " + shlex.quote(root) + " " in v["reason"] and shlex.quote(root).startswith("'")


# ---------- 차례 · 셈 ----------

def test_turn_base_compact(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    compact = user_text("요약", isCompactSummary=True)
    lines = [user_text("옛 부탁"), assistant_tool("Edit", file_path=str(proj / "a.py")), own(M_BOUNCE), tool, own(M_BOUNCE), tool,
             compact, assistant_tool("Edit", file_path=str(proj / "b.py"))]
    assert silent(go(tmp_path, home, proj, lines, stop_hook_active=True))
    one = lines[:4] + lines[6:]
    assert is_ask(go(tmp_path, home, proj, one, stop_hook_active=True))


def test_compact_edit_before_only_silent(tmp_path, home, proj):
    lines = [user_text("옛 부탁"), assistant_tool("Edit", file_path=str(proj / "a.py")), user_text("요약", isCompactSummary=True),
             assistant_tool("Read", file_path=str(proj / "a.py"))]
    assert silent(go(tmp_path, home, proj, lines))


def test_turn_base_none_whole_tail(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    edit = assistant_tool("Edit", file_path=str(proj / "a.py"))
    assert silent(go(tmp_path, home, proj, [edit, own(M_BOUNCE), tool, own(M_BOUNCE), tool], stop_hook_active=True))
    assert is_ask(go(tmp_path, home, proj, [edit, own(M_BOUNCE), tool], stop_hook_active=True))


def test_skill_body_not_base(tmp_path, home, proj):
    body = {"type": "user", "isMeta": True, "message": {"role": "user", "content": "스킬 본문"}}
    lines = [user_text("해 줘"), assistant_tool("Edit", file_path=str(proj / "a.py")), body, assistant_tool("Read", file_path="x")]
    assert is_ask(go(tmp_path, home, proj, lines))


def test_prev_turn_not_counted(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    edit = assistant_tool("Edit", file_path=str(proj / "a.py"))
    lines = [user_text("앞"), edit, own(M_BOUNCE), tool, own(M_BOUNCE), tool, user_text("뒤"), edit]
    assert is_ask(go(tmp_path, home, proj, lines))


def test_count_lines_not_occurrences(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    twice = feedback(M_BOUNCE + " … " + M_BOUNCE)
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj, twice, tool), stop_hook_active=True))


def test_marks_outside_feedback_ignored(tmp_path, home, proj):
    marks = " ".join((M_BOUNCE, M_NOTE, M_ASK))
    lines = [user_text(HEAD + "\n" + marks), assistant_tool("Edit", file_path=str(proj / "a.py")),
             assistant_text(marks),
             {"type": "user", "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "t1", "content": marks}]}},
             assistant_text(marks)]
    assert is_ask(go(tmp_path, home, proj, lines))


def test_sidechain_not_counted(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    side = lambda m: feedback(m + " …", isSidechain=True)
    lines = ask_lines(proj, side(M_BOUNCE), side(M_BOUNCE), tool)
    assert is_ask(go(tmp_path, home, proj, lines, stop_hook_active=False))
    lines = ask_lines(proj, side(M_ASK))
    assert is_ask(go(tmp_path, home, proj, lines))
    only_side = dict(assistant_tool("Bash", command="echo"), isSidechain=True)
    assert silent(go(tmp_path, home, proj, ask_lines(proj, own(M_BOUNCE), only_side), stop_hook_active=True))


def test_feedback_text_blocks(tmp_path, home, proj):
    tool = assistant_tool("Bash", command="echo")
    two = ask_lines(proj, feedback_blocks(M_BOUNCE + " …"), tool, feedback_blocks(M_BOUNCE + " …"), tool)
    assert silent(go(tmp_path, home, proj, two, stop_hook_active=True))
    mixed = ask_lines(proj, feedback(M_BOUNCE + " …"), tool, feedback_blocks(M_BOUNCE + " …"), tool)
    assert silent(go(tmp_path, home, proj, mixed, stop_hook_active=True))
    assert silent(go(tmp_path, home, proj, ask_lines(proj, feedback_blocks(M_ASK + " …")), stop_hook_active=True))


def test_markers_own_text_only():
    assert (BN.MARK_BOUNCE, BN.MARK_NOTE, BN.MARK_ASK) == (M_BOUNCE, M_NOTE, M_ASK)
    assert BN.FEEDBACK_HEAD == HEAD and BN.BROKEN_HEAD == BROKEN
    assert M_ASK in BN.ASK_TEXT
    assert M_BOUNCE not in BN.ASK_TEXT and M_NOTE not in BN.ASK_TEXT
    others = [FIN["REASON"], FIN["RESULT_REASON"], FIN["RESULT_MARKED_REASON"], FIN["BOTH_REASON"]]
    for t in others:
        assert not any(m in t for m in (M_BOUNCE, M_NOTE, M_ASK))


def test_wait_and_scan_same_as_finish():
    assert BN.WAIT == FIN["WAIT"]
    assert BN.SCAN_ENV == FIN["SCAN_ENV"] == "DEVKIT_CHANGE_SCAN"
    assert (BN.OFF_ENV, BN.MAX_BOUNCE, BN.MAX_FEEDBACK) == ("DEVKIT_BOUNCE", 2, 4)


def test_same_eye_as_finish(tmp_path, home, proj):
    (proj / "new.txt").write_text("x", encoding="utf-8")
    base = user_text("해 줘", timestamp="2026-01-01T00:00:00.000Z")
    shapes = [
        ("edit", [base, assistant_tool("Edit", file_path=str(proj / "a.py"))], True),
        ("bash_new_file", [base, assistant_tool("Bash", command="echo")], True),
        ("read_only", [base, assistant_tool("Read", file_path=str(proj / "a.py"))], False),
        ("devkit_only", [base, assistant_tool("Edit", file_path=str(proj / ".devkit" / "x.md"))], False),
        ("outside", [base, assistant_tool("Edit", file_path="/q/other/a.py")], False),
    ]
    for name, lines, want in shapes:
        tx = write_tx(tmp_path / "tx" / (name + ".jsonl"), lines)
        data = json.loads(payload(tx, proj))
        theirs = FIN["should_speak"](dict(data, stop_hook_active=False, last_assistant_message=""))
        ours = BN.decide(data, str(home), FIN) is not None
        assert theirs is want and ours is want, name
    # 원래 입력이 stop_hook_active 참 + 점검 줄을 품은 마지막 글이어도 Edit 꼴에서 그 부름은 참이다
    lines = [base, assistant_tool("Edit", file_path=str(proj / "a.py")), feedback(FIN["REASON"])]
    tx = write_tx(tmp_path / "tx" / "active.jsonl", lines)
    data = json.loads(payload(tx, proj, stop_hook_active=True, last_assistant_message=FIN["MARK"] + " 했다"))
    assert FIN["should_speak"](data) is False
    assert FIN["should_speak"](dict(data, stop_hook_active=False, last_assistant_message="")) is True
    assert BN.decide(data, str(home), FIN)[0] == "ask"


# ---------- 고장 · 출력 · 파일 ----------

def test_fault_finish_missing(tmp_path, home, proj):
    pkg = tmp_path / "pkg" / "scripts"
    shutil.copytree(SCRIPTS, pkg, ignore=shutil.ignore_patterns("__pycache__"))
    (pkg / "finish.py").unlink()
    tx = write_tx(tmp_path / "tx" / "t.jsonl", ask_lines(proj))
    assert silent(run(payload(tx, proj), home, proj, script=pkg / "bounce.py"))
    assert is_ask(run(payload(tx, proj), home, proj))


def test_fault_decide_raises(tmp_path, home, proj, monkeypatch, capsys):
    tx = write_tx(tmp_path / "tx" / "t.jsonl", ask_lines(proj))

    def boom(data, h, fin):
        raise RuntimeError("고장")
    monkeypatch.setattr(BN, "decide", boom)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload(tx, proj).encode("utf-8")), encoding="utf-8"))
    assert BN.main() == 0
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


def test_output_ascii_one_line(tmp_path, home, proj):
    r = go(tmp_path, home, proj, ask_lines(proj))
    r.stdout.decode("ascii")
    assert r.stdout.count(b"\n") == 1 and r.stdout.endswith(b"\n")
    assert set(json.loads(r.stdout)) == {"decision", "reason"}


def test_hook_makes_no_files(tmp_path, home, proj):
    write_allow(home, "# 주석")
    (proj / "a.py").write_text("x = 1\n", encoding="utf-8")
    before = (snap(home), snap(proj))
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj)))
    assert (snap(home), snap(proj)) == before


def test_bounce_no_pycache(tmp_path, home, proj):
    # 이 시험은 「훅이 꾸러미 폴더에 아무것도 남기지 않는다」는 굴기를 붙든다 — 10행의 sys.dont_write_bytecode 줄 자체는 test_bounce_allow.py의 AST 시험이 지킨다
    before = sorted(os.listdir(SCRIPTS))
    assert is_ask(go(tmp_path, home, proj, ask_lines(proj)))
    assert sorted(os.listdir(SCRIPTS)) == before


def test_tail_half_line(tmp_path, home, proj):
    tx = write_tx(tmp_path / "tx" / "t.jsonl", ask_lines(proj))
    first = run(payload(tx, proj), home, proj)
    with open(tx, "ab") as f:
        f.write(b'{"type": "assistant", "message": {"role": "assi')
    second = run(payload(tx, proj), home, proj)
    assert is_ask(first) and first.stdout == second.stdout


def test_root_env_first_subdir(tmp_path, home, proj):
    (proj / "sub").mkdir()
    env = {"CLAUDE_PROJECT_DIR": str(proj)}
    write_allow(home, notest_row(proj))
    assert silent(go(tmp_path, home, proj, ask_lines(proj), env=env, cwd=proj / "sub"))
    allow_file(home).unlink()
    v = verdict(go(tmp_path, home, proj, ask_lines(proj), env=env, cwd=proj / "sub"))
    assert v["reason"] == ask_text(root_of(proj))


def test_root_symlink(tmp_path, home, proj):
    link = tmp_path / "link"
    try:
        os.symlink(str(proj), str(link))
    except (OSError, NotImplementedError):
        pytest.skip("심볼릭 링크를 만들 수 없다")
    write_allow(home, notest_row(proj))
    lines = [user_text("해 줘"), assistant_tool("Edit", file_path=str(link / "a.py"))]
    env = {"CLAUDE_PROJECT_DIR": str(link)}
    assert silent(go(tmp_path, home, proj, lines, env=env, cwd=link))
    allow_file(home).unlink()
    assert verdict(go(tmp_path, home, proj, lines, env=env, cwd=link))["reason"] == ask_text(root_of(proj))


def test_bad_root_silent(tmp_path, home):
    bad = tmp_path / "a|b"; bad.mkdir()
    assert silent(go(tmp_path, home, bad, ask_lines(bad)))
    good = tmp_path / "proj"; good.mkdir()
    assert BN.decide(json.loads(payload(write_tx(tmp_path / "tx" / "t.jsonl", ask_lines(good)), good)), None, FIN) is None


def test_allow_fifo_silent(tmp_path, home, proj):
    if not hasattr(os, "mkfifo"):
        pytest.skip("mkfifo가 없다")
    p = allow_file(home)
    p.parent.mkdir(parents=True)
    os.mkfifo(str(p))
    tx = write_tx(tmp_path / "tx" / "t.jsonl", ask_lines(proj))
    r = run(payload(tx, proj), home, proj, timeout=20)      # 먼저 하위 프로세스로 — 고치기 전에는 여는 데서 멈춘다
    assert silent(r)
    assert BN.read_allow(str(home)) == ("bad", None, "보통 파일이 아닙니다")


def test_load_allow_fifo_after_stat(tmp_path, home, monkeypatch):
    if not hasattr(os, "mkfifo"):
        pytest.skip("mkfifo가 없다")
    p = allow_file(home)
    p.parent.mkdir(parents=True)
    os.mkfifo(str(p))
    plain = tmp_path / "plain.md"
    plain.write_bytes(b"")
    target = str(p)
    real_stat = os.stat

    def fake_stat(path, *a, **k):               # 허락 기록의 길로 본 때만 보통 파일이었던 꼴 — 다른 길은 진짜 값
        if isinstance(path, (str, os.PathLike)) and os.fspath(path) == target:
            return real_stat(str(plain))
        return real_stat(path, *a, **k)
    monkeypatch.setattr(os, "stat", fake_stat)
    out = []
    th = threading.Thread(target=lambda: out.append(BN.load_allow(str(home))), daemon=True)
    th.start()
    try:
        th.join(10)
        alive = th.is_alive()
    finally:
        try:                                     # 멈춘 스레드가 남지 않게 쓰는 쪽을 한 번 열었다 닫는다
            os.close(os.open(target, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
    assert not alive
    assert out == [("bad", None, "보통 파일이 아닙니다", None)]


def test_hooks_json_bounce_command_runs(tmp_path, home, proj):
    data = json.loads(HOOKS.read_text(encoding="utf-8"))
    (stop,) = data["hooks"]["Stop"]
    entries = [h for h in stop["hooks"] if h["command"].endswith('scripts/bounce.py"')]
    assert len(entries) == 1 and entries[0]["timeout"] == 10 and "commandWindows" not in entries[0]
    assert [h["command"].split("scripts/")[1] for h in stop["hooks"]] == ['finish.py"', 'bounce.py"']
    cmd = entries[0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(KIT))
    tx = write_tx(tmp_path / "tx" / "t.jsonl", ask_lines(proj))
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    r = subprocess.run(["bash", "-c", cmd.replace("python3", sys.executable, 1)], input=payload(tx, proj).encode("utf-8"),
                       cwd=str(proj), env=env, capture_output=True, timeout=30)
    assert is_ask(r)
    assert verdict(r)["reason"] == ask_text(root_of(proj))
    empty = subprocess.run(["bash", "-c", cmd.replace("python3", sys.executable, 1)], input=b"",
                           cwd=str(proj), env=env, capture_output=True, timeout=30)
    assert silent(empty)
