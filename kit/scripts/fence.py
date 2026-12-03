"""fence — 막을 목록에 줄을 덧붙이고 보고 검사한다(doctor.py block add|check|show).

표준 라이브러리만 쓴다. conduct · block은 함수 안에서만 들여온다(_mods). 줄 규칙은 block.parse_line ·
block.parse_text · block.read_list · block.decide를 그대로 부른다 — 훅과 같은 규칙으로 검사한 줄만 덧붙인다.
"""
import sys

sys.dont_write_bytecode = True

import os
import shlex

MSG_WRITE = "쓰지 못했습니다 — 샌드박스 안이면 밖에서 돌려야 합니다. 사용자가 제 터미널에서 칩니다:"
MSG_LIST_BROKEN = "막을 목록이 깨졌습니다: %s — 고장이면 모든 셸 명령이 막힌다. 사용자가 제 터미널에서 ~/.devkit-grow/block/block.md 를 고친다"
MSG_NO_LIST = "막을 목록 없음 — 내장 줄 4만 돈다"
MSG_LIST_OK = "막을 목록: 깨진 줄 없음 — 줄 %d"
MSG_ADDED = "적었습니다: %s"
MSG_SAME = "이미 있습니다: %s"
MSG_BAD_LINE = "적지 않았습니다 — 줄이 꼴에 맞지 않음: %s"
MSG_TOO_WIDE = "적지 않았습니다 — 너무 넓은 꼴: `%s`에도 걸린다"
SELF_TEST = ("ls", "cd /tmp", "git status", "python3 doctor.py block check", "python3 doctor.py block show",
             "python3 doctor.py fence", "claude plugin disable devkit")
SHOW = "막을 목록: 줄 %d (막음 %d · 묻기 %d) · 묶음 1:%d 2:%d 3:%d 4:%d 5:%d · 내장 줄 4(늘 묻기)"


def _mods():
    """conduct · block을 함수 안에서 들여온다(제 폴더를 sys.path 맨 앞에 둔 뒤). conduct는 맨 위에서 doctor를 들여온다."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path[:1]:
        sys.path.insert(0, here)
    import conduct
    import block
    return conduct, block


def _package():
    """꾸러미(kit) 폴더 — fence.py가 있는 폴더의 위 폴더."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sh_path(path, home):
    """셸에 그대로 칠 수 있는 길 글. 홈이면 `~` · 홈 아래면 `~/` + 따옴표 친 나머지(물결과 빗금은 따옴표 밖) · 그 밖이면 따옴표 친 절대 길."""
    p = os.path.abspath(str(path))
    homes = [os.path.abspath(str(home))]
    try:
        homes.append(os.path.realpath(str(home)))
    except OSError:
        pass
    for h in homes:
        if p == h:
            return "~"
        if p.startswith(h.rstrip(os.sep) + os.sep):
            return "~/" + shlex.quote(p[len(h.rstrip(os.sep)) + 1:])
    return shlex.quote(p)


def _read_raw(block, home):
    """목록 파일의 바이트(없으면 b"")."""
    try:
        with open(block.list_path(home), "rb") as f:
            return f.read(block.MAX_BYTES + 1)
    except FileNotFoundError:
        return b""


def _line_text(line):
    return "- %d | %s | %s | %s | %s" % (line.group, line.weight, " ".join(line.words), line.reason, line.seen)


def _write_cmd(home, group, weight, form, why, seen):
    return "python3 %s/scripts/doctor.py block add --group %s --weight %s --form %s --why %s --seen %s" % (
        sh_path(_package(), home), shlex.quote(str(group)), shlex.quote(weight), shlex.quote(form), shlex.quote(why), shlex.quote(seen))


def block_add(home, group, weight, form, why, seen):
    """(rc, 글) — 훅과 같은 규칙으로 검사한 줄만 덧붙인다."""
    _conduct, block = _mods()
    home = str(home)
    text = "- %s | %s | %s | %s | %s" % (group, weight, form, why, seen)
    line, bad = block.parse_line(text)
    if line is None:
        return (1, MSG_BAD_LINE % bad)
    for c in SELF_TEST:
        if block.decide((line,), c) is not None:
            return (1, MSG_TOO_WIDE % c)
    state, got = block.read_list(home)
    if state == "bad":
        return (1, MSG_LIST_BROKEN % got)
    new = _line_text(line)
    if state == "ok":
        for old in got:
            if (old.group, old.weight, old.words) == (line.group, line.weight, line.words):
                return (0, MSG_SAME % _line_text(old))
    raw = _read_raw(block, home) if state == "ok" else b""
    sep = "\n" if raw and not raw.endswith(b"\n") else ""
    body = (sep + new + "\n").encode("utf-8")
    if len(raw) + len(body) > block.MAX_BYTES:
        return (1, MSG_BAD_LINE % "파일이 32768바이트를 넘음")
    lines, bad = block.parse_text(raw.decode("utf-8-sig") + sep + new + "\n")
    if lines is None:
        return (1, MSG_BAD_LINE % bad)
    try:
        grow_dir = os.path.join(home, ".devkit-grow")
        block_dir = os.path.join(grow_dir, "block")
        for d in (grow_dir, block_dir):
            if not os.path.isdir(d):
                os.mkdir(d, 0o700)
        fd = os.open(block.list_path(home), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, body)
        finally:
            os.close(fd)
    except OSError:
        return (1, MSG_WRITE + "\n" + _write_cmd(home, group, weight, form, why, seen))
    return (0, MSG_ADDED % new)


def block_check(home):
    """(rc, 글)."""
    _conduct, block = _mods()
    state, got = block.read_list(str(home))
    if state == "none":
        return (0, MSG_NO_LIST)
    if state == "ok":
        return (0, MSG_LIST_OK % len(got))
    return (1, MSG_LIST_BROKEN % got)


def block_show(home):
    """(rc, 글)."""
    _conduct, block = _mods()
    state, got = block.read_list(str(home))
    if state == "bad":
        return (1, MSG_LIST_BROKEN % got)
    got = got if state == "ok" else ()
    by_group = [sum(1 for ln in got if ln.group == g) for g in (1, 2, 3, 4, 5)]
    return (0, SHOW % ((len(got), sum(1 for ln in got if ln.weight == "막음"), sum(1 for ln in got if ln.weight == "묻기")) + tuple(by_group)))
