#!/usr/bin/env python3
"""끝내기 훅(Stop)의 돌려보내기 — 사용자가 승인한 시험 명령이 마지막 고침 뒤에 통과했는지 본다 (python3 표준 라이브러리만).

허락 기록(`~/.devkit-grow/block/allow.md`)의 줄 읽기 · 가르기 · 쓸 꼴 만들기가 이 파일의 바탕이다.
`doctor.py allow`가 같은 함수로 적고, 훅이 같은 함수로 읽는다. 훅은 하위 프로세스를 부르지 않고 파일을 만들지 않는다.
"""
import sys
sys.dont_write_bytecode = True           # 꾸러미 폴더에 __pycache__를 만들지 않는다 (들여오기 전에)

import collections
import os
import re

ALLOW_PARTS = (".devkit-grow", "block", "allow.md")
KINDS = ("test", "no-test", "run")
CMD_MAX = 300
SECS_MIN = 10
SECS_MAX = 600
SECS_DEFAULT = 120
ALLOW_MAX_BYTES = 32768
BAD_CMD = (("|", "|"), (";", ";"), ("&", "&"), ("<", "<"), (">", ">"), ("`", "`"), ("$(", "$("), ("$'", "$'"), ("\n", "줄 바꿈"))
Row = collections.namedtuple("Row", "kind root day secs cmd n")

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
        if os.stat(path).st_size > ALLOW_MAX_BYTES:
            return ("bad", None, big, None)
        with open(path, "rb") as f:
            raw = f.read(ALLOW_MAX_BYTES + 1)
    except OSError as e:
        return ("bad", None, "읽지 못했습니다(%s)" % type(e).__name__, None)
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
