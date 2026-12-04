#!/usr/bin/env python3
"""끝내기 훅(Stop)의 돌려보내기 — 사용자가 승인한 시험 명령이 마지막 고침 뒤에 통과했는지 본다 (python3 표준 라이브러리만).

허락 기록(`~/.devkit-grow/block/allow.md`)의 줄 읽기 · 가르기 · 쓸 꼴 만들기가 이 파일의 바탕이다.
`doctor.py allow`가 같은 함수로 적고, 훅이 같은 함수로 읽는다.
이번 차례(마지막 사용자 말 뒤)에 파일을 고쳤는데 승인된 시험 명령이 마지막 고침 뒤에 통과한 기록이 없으면 모델에게 돌려보내고, 승인된 명령이 없으면 한 번 묻는다.
`finish.py`의 함수를 빌려 쓴다(읽기만 한다). 훅은 하위 프로세스를 부르지 않고 파일을 만들지 않는다. 고장 나면 아무것도 찍지 않고 0으로 끝난다.
"""
import sys
sys.dont_write_bytecode = True           # 꾸러미 폴더에 __pycache__를 만들지 않는다 (들여오기 전에)

import collections
import json
import os
import re
import shlex

MARK_BOUNCE = "시험 돌려보내기"
MARK_NOTE = "시험 알림"
MARK_ASK = "시험 명령 묻기"
FEEDBACK_HEAD = "Stop hook feedback:"
BROKEN_HEAD = "시험이 깨진 채 끝남"
OFF_ENV = "DEVKIT_BOUNCE"
SCAN_ENV = "DEVKIT_CHANGE_SCAN"          # finish.SCAN_ENV와 같다(시험이 붙든다)
MAX_BOUNCE = 2
MAX_FEEDBACK = 4
WAIT = "사용자의 답을 기다리는 중이면 아무것도 더 하지 말고 그대로 멈춘다."   # finish.WAIT와 같다(시험이 붙든다)
ALLOW_PARTS = (".devkit-grow", "block", "allow.md")
KINDS = ("test", "no-test", "run")
CMD_MAX = 300
SECS_MIN = 10
SECS_MAX = 600
SECS_DEFAULT = 120
ALLOW_MAX_BYTES = 32768
BAD_CMD = (("|", "|"), (";", ";"), ("&", "&"), ("<", "<"), (">", ">"), ("`", "`"), ("$(", "$("), ("$'", "$'"), ("\n", "줄 바꿈"))
_FMT_MASK, _FMT_REG, _FMT_DIR = 0o170000, 0o100000, 0o040000     # stat.S_IFMT · S_IFREG · S_IFDIR (stat 모듈을 들여오지 않는다)
Row = collections.namedtuple("Row", "kind root day secs cmd n")

WHY_NONE = "글자 그대로 · 승인된 상한으로 돌린 기록이 없다"
WHY_BROKEN = "마지막 실행이 깨졌다"
WHY_CHANGED = "통과한 뒤에 파일이 바뀌었다"
TEXT1 = "\n".join((
    "시험 돌려보내기(1/2): 이번에 파일을 고쳤는데, 승인된 시험 명령이 마지막 고침 뒤에 통과한 기록이 없다 — %(why)s.",
    WAIT,
    "아니면 프로젝트 뿌리(%(root)s)에서 아래 한 줄을 글자 그대로 돌린다 — 앞뒤에 아무것도 덧붙이지 않고, 뒤에서 돌리지 않고, 상한 %(secs)d초(timeout %(ms)d)로. 뿌리로 옮겨야 하면 옮기는 명령을 따로 한 번 부른 뒤 이 줄만 친다.",
    "%(cmd)s",
    "상한에 걸리면 다시 돌리지 않는다. 깨지면 이번에 내가 고친 것 때문인지 먼저 본다. 그렇다면 고치고 같은 줄을 다시 돌린다. 아니라면(원래 깨져 있었거나 이 환경에서만 깨지면) 고치지 말고 끝 보고의 첫 줄에 `시험이 깨진 채 끝남`이라 적고 까닭을 적는다.",
    "시험을 지우거나 건너뛰게 하거나 기대값을 바꿔서 통과시키지 않는다. 시험이나 이 명령이 부르는 파일을 고쳤으면 끝 보고에 적는다.",
))
TEXT2 = "\n".join((
    "시험 돌려보내기(2/2): 승인된 시험 명령이 아직 마지막 고침 뒤에 통과하지 않았다 — %(why)s.",
    WAIT,
    "아니면 프로젝트 뿌리(%(root)s)에서 아래 한 줄을 글자 그대로, 상한 %(secs)d초(timeout %(ms)d)로 한 번 더 돌린다.",
    "%(cmd)s",
    "통과하면 끝 보고를 이어 간다. 통과시키지 못하면 더 붙들지 말고 끝낸다 — 끝 보고의 첫 줄에 `시험이 깨진 채 끝남`이라고 적고, 무엇이 깨졌는지와 해 본 것을 적는다. 시험을 약하게 고쳐 통과시키지 않는다.",
))
NOTE_TEXT = "\n".join((
    "시험 알림: 승인된 시험 명령이 상한 %(secs)d초 안에 끝나지 않았다. 다시 돌리지 않는다.",
    "뒤로 넘어간 그 명령이 아직 돌고 있으면 멈춘다.",
    "끝 보고의 첫머리에 `시험 명령이 상한 %(secs)d초 안에 끝나지 않음`이라고 한 줄 적는다 — 더 좁힌 명령으로 바꾸거나 상한을 올리는 것은 사용자가 정한다.",
    WAIT,
))
ASK_TEXT = "\n".join((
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
BAD_CMD_TEXT = "명령에 「%s」가 들었습니다 — 한 프로그램을 부르는 한 줄만 받습니다. 묶어야 하면 프로젝트의 스크립트로 묶어 그것을 부릅니다"


def home_dir(env):
    """홈 폴더 글(절대 길). HOME → USERPROFILE 차례의 첫 비지 않은 글이 절대 길이 아니면 None (block.home_dir과 같다)."""
    for key in ("HOME", "USERPROFILE"):
        try:
            v = env.get(key)
        except Exception:
            v = None
        if isinstance(v, str) and v != "":
            return v if os.path.isabs(v) else None
    return None


def allow_path(home):
    return os.path.join(os.fspath(home), *ALLOW_PARTS)


def check_cmd(cmd):
    """None(받음) 또는 거절 까닭 글 — 위에서부터 보고 첫 것."""
    if cmd.strip() == "":
        return "명령이 비었습니다"
    for sym, shown in BAD_CMD:
        if sym in cmd:
            return BAD_CMD_TEXT % shown
    if any(not c.isprintable() for c in cmd):
        return "명령에 제어 글자가 들었습니다"
    if len(cmd) > CMD_MAX:
        return "명령이 300자를 넘습니다"
    return None


def check_root(root):
    """None(받음) 또는 거절 까닭 글."""
    if not isinstance(root, str) or not os.path.isabs(root):
        return "뿌리는 절대 길이어야 합니다"
    if "|" in root or any(not c.isprintable() for c in root):
        return "뿌리 길에 「|」나 제어 글자를 쓸 수 없습니다"
    if root != root.strip():
        return "뿌리 길의 앞뒤에 빈칸이 있습니다"
    return None


def check_secs(text):
    """상한 초(int) 또는 None — `\\d{1,3}`이고 10–600일 때만 int."""
    if not isinstance(text, str) or re.fullmatch(r"\d{1,3}", text) is None:
        return None
    v = int(text)
    return v if SECS_MIN <= v <= SECS_MAX else None


def format_row(kind, root, day, secs=None, cmd=""):
    """허락 기록에 쓸 한 줄(끝에 줄 바꿈 없음)."""
    if kind == "test":
        return "- test | %s | %s | %d | %s" % (root, day, secs, cmd)
    return "- %s | %s | %s | |" % (kind, root, day)


def parse_row(line, n=0):
    """한 줄 → Row 또는 None(깨진 줄 · 빈 줄 · 주석)."""
    if not isinstance(line, str):
        return None
    if line.strip() == "" or line.lstrip().startswith("#"):
        return None
    if not line.startswith("- "):
        return None
    parts = line[2:].split("|")
    if len(parts) != 5:
        return None
    kind, root, day, secs, cmd = [p.strip() for p in parts]
    if kind not in KINDS or check_root(root) is not None or re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) is None:
        return None
    if kind == "test":
        s = check_secs(secs)
        if s is None or check_cmd(cmd) is not None:
            return None
        return Row(kind, root, day, s, cmd, n)
    if secs != "" or cmd != "":
        return None
    return Row(kind, root, day, None, "", n)


def parse_allow(text):
    """글 → (rows, bad). bad는 깨진 줄의 번호(1부터). 빈 줄 · `#` 줄은 어느 쪽에도 넣지 않는다."""
    rows, bad = [], []
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw[:-1] if raw.endswith("\r") else raw
        if line.strip() == "" or line.lstrip().startswith("#"):
            continue
        row = parse_row(line, n)
        if row is None:
            bad.append(n)
        else:
            rows.append(row)
    return rows, bad


def rows_for(rows, root):
    """그 뿌리의 줄만 {종류: Row} — 같은 종류가 둘이면 뒤의 줄이 이긴다."""
    out = {}
    for r in rows:
        if r.root == root:
            out[r.kind] = r
    return out


def load_allow(home):
    """("none", [], [], b"") · ("ok", rows, bad, 읽은 원래 바이트) · ("bad", None, 까닭, None)."""
    path = allow_path(home)
    if not os.path.lexists(path):
        return ("none", [], [], b"")
    big = "%d바이트를 넘습니다" % ALLOW_MAX_BYTES
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))      # 한 번 열어 그 fd로 본다 — 길로 보고 다시 여는 사이에 FIFO로 바뀌어도 멈추지 않는다
        try:
            st = os.fstat(fd)
            if st.st_size > ALLOW_MAX_BYTES:
                return ("bad", None, big, None)
            if (st.st_mode & _FMT_MASK) not in (_FMT_REG, _FMT_DIR):      # FIFO · 소켓 · 장치는 읽지 않는다
                return ("bad", None, "보통 파일이 아닙니다", None)
            chunks, got = [], 0
            while got <= ALLOW_MAX_BYTES:
                b = os.read(fd, ALLOW_MAX_BYTES + 1 - got)
                if not b:
                    break
                chunks.append(b)
                got += len(b)
        finally:
            os.close(fd)
    except OSError as e:
        return ("bad", None, "읽지 못했습니다(%s)" % type(e).__name__, None)
    raw = b"".join(chunks)
    if len(raw) > ALLOW_MAX_BYTES:
        return ("bad", None, big, None)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ("bad", None, "UTF-8이 아닙니다", None)
    rows, bad = parse_allow(text)
    return ("ok", rows, bad, raw)


def read_allow(home):
    """("none", [], []) · ("ok", rows, bad) · ("bad", None, 까닭)."""
    return load_allow(home)[:3]


def _finish():
    """같은 폴더의 finish.py를 읽어 그 전역 사전을 낸다 — 필요한 함수 · 글이 다 있지 않으면 None (어떤 예외든 None)."""
    try:
        import runpy
        g = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "finish.py"), run_name="devkit_finish")
        need = ("read_tail", "_plain", "project_root", "base_index", "should_speak", "edited_paths", "_below", "under_devkit",
                "parse_time", "may_have_changed", "skip_root", "changed_since", "tool_uses")
        if not all(callable(g.get(k)) for k in need):
            return None
        if not all(isinstance(g.get(k), str) for k in ("WAIT", "MARK", "SCAN_ENV")):
            return None
        return g
    except Exception:
        return None


def _text_of(obj):
    """줄의 message.content 글 — str이면 그대로, 목록이면 text 블록의 글을 줄 바꿈으로 이은 것, 그 밖은 빈 글."""
    msg = obj.get("message") if isinstance(obj, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b["text"] for b in content
                         if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def is_feedback(obj):
    """끝내기 훅의 되먹임 줄인가 — 사용자 줄 · isMeta 참 · 곁줄 아님 · 글이 FEEDBACK_HEAD로 시작."""
    return (isinstance(obj, dict) and obj.get("type") == "user" and obj.get("isMeta") is True
            and not obj.get("isSidechain") and _text_of(obj).startswith(FEEDBACK_HEAD))


def turn_base(lines, fin):
    """셈의 기준 줄 자리 — finish의 기준 줄이되, 압축 요약 줄이면 그 앞에서 다시 고른다. 없으면 None."""
    end = len(lines)
    while True:
        b = fin["base_index"](lines[:end])
        if b is None:
            return None
        o = lines[b]
        if isinstance(o, dict) and o.get("isCompactSummary"):
            end = b
            continue
        return b


def _runs(o, cmd, secs):
    """그 assistant 줄 안의 「승인된 실행」 tool_use 블록 id 목록 — 글자 그대로 · 상한 그대로 · 뒤에서 돌리지 않음."""
    out = []
    msg = o.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, list):
        return out
    for b in content:
        if not (isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash"):
            continue
        inp = b.get("input")
        if not isinstance(inp, dict):
            continue
        c = inp.get("command")
        if not (isinstance(c, str) and c.strip() == cmd):
            continue
        t = inp.get("timeout")
        if t is None:
            ok = secs == SECS_DEFAULT
        else:
            ok = isinstance(t, (int, float)) and not isinstance(t, bool) and t == secs * 1000
        if ok and inp.get("run_in_background") is not True and isinstance(b.get("id"), str) and b["id"]:
            out.append(b["id"])
    return out


def _pair(turn, start, tid, fin):
    """turn[start:]에서 tool_use_id가 tid인 tool_result가 든 첫 사용자 줄과 그 블록, 없으면 (None, None)."""
    for u in turn[start:]:
        if not (isinstance(u, dict) and fin["_plain"](u, "user")):
            continue
        msg = u.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for b in content:
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") == tid:
                return u, b
    return None, None


def last_run(turn, cmd, secs, fin):
    """이번 차례의 맨 뒤 승인된 실행 → None 또는 (state, i, t). state는 clean · broken · timeout · unknown."""
    found = None
    for i, o in enumerate(turn):
        if isinstance(o, dict) and fin["_plain"](o, "assistant"):
            for tid in _runs(o, cmd, secs):
                found = (i, tid)
    if found is None:
        return None
    i, tid = found
    u, blk = _pair(turn, i + 1, tid, fin)
    t = fin["parse_time"](u.get("timestamp")) if u is not None else None
    if u is None:
        return ("unknown", i, t)
    tur = u.get("toolUseResult")
    tur = tur if isinstance(tur, dict) else None
    if blk.get("is_error") is True or (tur is not None and tur.get("interrupted") is True):
        return ("broken", i, t)
    if tur is not None and "timedOutAfterMs" in tur:
        return ("timeout", i, t)
    if tur is not None and "backgroundTaskId" in tur:
        return ("unknown", i, t)
    if blk.get("is_error") is False and tur is not None:
        return ("clean", i, t)
    return ("unknown", i, t)


def passed(turn, i, t, raw_root, cwd, fin):
    """통과한 실행(turn[i]) 뒤에 뿌리 안 파일을 고치지 않았나 — ① 뒤 줄의 고친 길 ② 뒤 Bash가 바꿨을 수 있으면 시각 훑기."""
    after = [o for o in turn[i + 1:] if isinstance(o, dict)]
    for o in after:
        for p in fin["edited_paths"](o):
            rest = fin["_below"](p, raw_root)
            if rest is None:
                rest = fin["_below"](p, cwd)
            if rest is not None and not fin["under_devkit"](rest):
                return False
    if (fin["may_have_changed"](after) and not fin["skip_root"](raw_root)
            and os.environ.get(SCAN_ENV, "").strip().lower() != "off" and t is not None
            and fin["changed_since"](raw_root, t)):
        return False
    return True


def decide(data, home, fin):
    """(kind, text) 또는 None. kind는 "bounce1" · "bounce2" · "note" · "ask". 맞는 첫 줄에서 끝난다."""
    if os.environ.get(OFF_ENV, "").strip().lower() == "off":                       # 0
        return None
    if not isinstance(data, dict):                                                  # 1
        return None
    active, last = data.get("stop_hook_active"), data.get("last_assistant_message")
    cwd, tp = data.get("cwd"), data.get("transcript_path")
    if not isinstance(active, bool) or not isinstance(last, str):
        return None
    if not (isinstance(cwd, str) and cwd and isinstance(tp, str) and tp and os.path.isfile(tp)):
        return None
    if data.get("permission_mode") == "plan":
        return None
    try:
        lines = fin["read_tail"](tp)
    except (OSError, ValueError):
        return None
    if not isinstance(home, str) or home == "":
        return None
    raw_root = fin["project_root"](cwd)
    root = os.path.realpath(raw_root)
    if check_root(root) is not None:
        return None
    b = turn_base(lines, fin)
    turn = lines if b is None else lines[b + 1:]
    fb = [i for i, o in enumerate(turn) if is_feedback(o)]
    mine_b = [i for i in fb if MARK_BOUNCE in _text_of(turn[i])]
    mine_n = [i for i in fb if MARK_NOTE in _text_of(turn[i])]
    mine_a = [i for i in fb if MARK_ASK in _text_of(turn[i])]
    if active and not fb:                                                           # 2
        return None
    if mine_n or mine_a:                                                            # 3
        return None
    if len(mine_b) >= MAX_BOUNCE:                                                   # 4
        return None
    if len(fb) >= MAX_FEEDBACK:                                                     # 5
        return None
    if mine_b and not any(fin["tool_uses"](o) for o in turn[mine_b[-1] + 1:]):      # 6
        return None
    if BROKEN_HEAD in last.lstrip().split("\n")[0]:                                 # 7
        return None
    edited = fin["should_speak"](dict(data, stop_hook_active=False, last_assistant_message="")) or bool(mine_b)   # 8
    if not edited:
        return None
    st = read_allow(home)
    if st[0] == "bad":
        return None
    rows = rows_for(st[1], root)
    if "no-test" in rows:                                                           # 9
        return None
    if "test" not in rows:                                                          # 10
        if any(is_feedback(o) and MARK_ASK in _text_of(o) for o in lines):
            return None
        doctor = shlex.quote(os.path.join(os.path.dirname(os.path.abspath(__file__)), "doctor.py"))
        return ("ask", ASK_TEXT % {"root": root, "qroot": shlex.quote(root), "doctor": doctor})
    row = rows["test"]
    r = last_run(turn, row.cmd, row.secs, fin)
    if r is not None:
        if r[0] == "clean" and passed(turn, r[1], r[2], raw_root, cwd, fin):         # 11
            return None
        if r[0] == "timeout":                                                       # 12
            return ("note", NOTE_TEXT % {"secs": row.secs})
        if r[0] == "unknown":                                                       # 13
            return None
    why = WHY_NONE if r is None else (WHY_BROKEN if r[0] == "broken" else WHY_CHANGED)   # 14
    vals = {"why": why, "root": root, "secs": row.secs, "ms": row.secs * 1000, "cmd": row.cmd}
    if not mine_b:
        return ("bounce1", TEXT1 % vals)
    return ("bounce2", TEXT2 % vals)


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(data, dict):
            return 0
        fin = _finish()
        if fin is None:
            return 0
        res = decide(data, home_dir(os.environ), fin)
        if res is None:
            return 0
        sys.stdout.write(json.dumps({"decision": "block", "reason": res[1]}) + "\n")
        sys.stdout.flush()
    except Exception:                         # 고장 나면 조용히 끝낸다 — 끝내기를 막지 않는다
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
