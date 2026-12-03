"""fence — 막을 목록에 줄을 덧붙이고 보고 검사한다(doctor.py block add|check|show) · 겹 점검과 탐침, 승인된 값 적기(doctor.py fence).

표준 라이브러리만 쓴다. conduct · block은 함수 안에서만 들여온다(_mods). 줄 규칙은 block.parse_line ·
block.parse_text · block.read_list · block.decide를 그대로 부른다 — 훅과 같은 규칙으로 검사한 줄만 덧붙인다.
설정 파일은 user · project를 열어 읽기만 하고, 쓰는 곳은 프로젝트의 .claude/settings.local.json 하나(적을 것을 더하기만)다.
"""
import sys

sys.dont_write_bytecode = True

import errno
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess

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
MSG_FAIL_LATER = "(알림) 켜지 못하면 시작하지 않기(sandbox.failIfUnavailable)는 새 대화에서 doctor.py fence --probe 로 샌드박스가 걸린 것을 본 뒤에 적는다"
MSG_NOT_IGNORED = "(알림) .claude/settings.local.json이 git에 무시되지 않아 묶음 1 거부 후보를 적지 않습니다 — 막을 줄의 꼴이 커밋에 실릴 수 있다"
MSG_LINK = "설정 파일이 심볼릭 링크라 손대지 않았습니다: .claude/settings.local.json"
MSG_CHANGED = "그 사이 파일이 바뀌었습니다 — 다시 돌린다"
MSG_STALE = "보인 표와 지금 빠진 것이 다릅니다 — doctor.py fence 를 다시 돌려 보인다"
MSG_SHAPE = "설정 파일이 JSON으로 읽히지 않거나 꼴이 달라 손대지 않았습니다: .claude/settings.local.json"
MSG_NOTHING = "더할 것 없음"
MSG_OTHER_VALUE = "(알림) .claude/settings.local.json에 이미 다른 값이 있어 두었습니다: %s"
SHOW = "막을 목록: 줄 %d (막음 %d · 묻기 %d) · 묶음 1:%d 2:%d 3:%d 4:%d 5:%d · 내장 줄 4(늘 묻기)"
VERDICT_YES = "지켜보지 않고 돌려도 되는 자리인가: 예"
VERDICT_NO = "지켜보지 않고 돌려도 되는 자리인가: 아니오 — 빠진 것 %d"
NOT_SEEN = "보지 못하는 것: mod · 관리 설정과 관리자 강제 샌드박스 · --bare나 --settings로 연 대화 · WSL2에서 샌드박스의 seccomp 필터가 깔렸는지"
APPLY_NOTE = "(알림) 거부·묻기 규칙과 쓰기 허용은 다음 명령부터, 샌드박스를 켜고 끄는 것은 새 대화부터 먹는다고 본다 — 새 대화에서 doctor.py fence --probe 로 확인한다"
ROWS = ("PATH의 claude 판", "샌드박스 프로그램", "샌드박스 설정", "쓰기 허용", "샌드박스 예외", "거부·묻기 규칙", "막을 목록", "탐침")
MIN_VERSION = (2, 1, 314)
ONFAILURE_VERSION = (2, 1, 295)
RESULTS = "~/.devkit-grow/results"
CRED_PATHS = ("~/.ssh", "~/.aws", "~/.gnupg", "~/.netrc", "~/.git-credentials")
READ_DENY = ("Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.gnupg/**)", "Read(~/.netrc)", "Read(~/.git-credentials)", "Read(**/.env)")
EDIT_DENY = ("Edit(~/.devkit-grow/block/**)", "Edit(~/.devkit-guard-off)", "Edit(/.devkit/secret-names)")
ASK_RULES = ("Bash(git push *)", "Bash(claude *)")
PROBE_PREFIX = ".devkit-fence-probe-"
PROBE_BLOCKED = "만들지 못했다 — 샌드박스가 걸려 있다"
PROBE_OPEN = "만들어졌다(곧바로 지움) — 샌드박스가 걸려 있지 않다"
PROBE_RESULTS_FAIL = "결과 자리에도 쓰지 못했다 — 샌드박스가 아니라 다른 까닭일 수 있다"
PROBE_OTHER_HOME = "HOME이 이 계정의 홈과 다르다 — 탐침을 믿을 수 없다"

LIST_KEYS = ("permissions.allow", "permissions.deny", "permissions.ask", "permissions.additionalDirectories",
             "sandbox.filesystem.allowWrite", "sandbox.filesystem.denyRead", "sandbox.excludedCommands",
             "sandbox.network.allowUnixSockets")
ONE_KEYS = ("sandbox.enabled", "sandbox.failIfUnavailable", "sandbox.filesystem.disabled", "sandbox.network.allowAllUnixSockets",
            "disableAllHooks", "permissions.blockWritesOutsideWorkingDirectories")
UNSANDBOXED = "sandbox.allowUnsandboxedCommands"
INSTALL_HINT = "sudo apt-get install bubblewrap socat"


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


def _homes(home):
    out = [os.path.abspath(str(home))]
    try:
        r = os.path.realpath(str(home))
        if r not in out:
            out.append(r)
    except OSError:
        pass
    return out


def sh_path(path, home):
    """셸에 그대로 칠 수 있는 길 글. 홈이면 `~` · 홈 아래면 `~/` + 따옴표 친 나머지(물결과 빗금은 따옴표 밖) · 그 밖이면 따옴표 친 절대 길."""
    p = os.path.abspath(str(path))
    for h in _homes(home):
        if p == h:
            return "~"
        if p.startswith(h.rstrip(os.sep) + os.sep):
            return "~/" + shlex.quote(p[len(h.rstrip(os.sep)) + 1:])
    return shlex.quote(p)


def _place(path, home):
    """화면에 찍는 자리 글 — 홈이면 `~` · 홈 아래면 `~/나머지` · 그 밖이면 절대 길."""
    p = os.path.abspath(str(path))
    for h in _homes(home):
        if p == h:
            return "~"
        if p.startswith(h.rstrip(os.sep) + os.sep):
            return "~/" + p[len(h.rstrip(os.sep)) + 1:]
    return p


def _tilde(text, home):
    """글 안의 홈 길을 `~`로 줄인다."""
    for h in sorted(_homes(home), key=len, reverse=True):
        if len(h) > 1:
            text = re.sub(re.escape(h) + r"(?=/|$|[^\w.-])", "~", text)
    return text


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


# ---------- 겹 점검 ----------

def claude_version(env):
    """PATH의 claude --version의 첫 `x.y.z`를 정수 튜플로. 못 읽으면 None."""
    try:
        env = os.environ if env is None else env
        exe = shutil.which("claude", path=env.get("PATH")) or "claude"
        p = subprocess.run([exe, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=10, env=dict(env))
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", p.stdout.decode("utf-8", "replace"))
        return tuple(int(x) for x in m.groups()) if m else None
    except Exception:
        return None


def git_ignored(project):
    """.claude/settings.local.json이 git에 무시되는가 — True · False · None(git 저장소가 아니거나 git이 없음 · 시간 넘음)."""
    try:
        p = subprocess.run(["git", "-C", str(project), "check-ignore", "-q", "--", ".claude/settings.local.json"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception:
        return None
    if p.returncode == 0:
        return True
    if p.returncode == 1:
        return False
    return None


def _places(cfg, project):
    return [("user", None if cfg is None else os.path.join(str(cfg), "settings.json")),
            ("project", os.path.join(str(project), ".claude", "settings.json")),
            ("local", os.path.join(str(project), ".claude", "settings.local.json"))]


def layers(cfg, project):
    """[(이름, 사전 또는 None, 상태)] — user · project · local 차례. 상태는 none · bad · ok(사전이 아니면 bad)."""
    conduct, _block = _mods()
    out = []
    for name, path in _places(cfg, project):
        if path is None:
            out.append((name, None, "none"))
            continue
        state, data = conduct.read_json(path)
        if state == "ok" and not isinstance(data, dict):
            state, data = "bad", None
        out.append((name, data if state == "ok" else None, state))
    return out


def _get(d, dotted):
    cur = d
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return (False, None)
        cur = cur[k]
    return (True, cur)


def merged(lyr):
    """{"scalar": {열쇠: 값}, "lists": {열쇠: [글…]}, "local": {local에 적힌 한 값 열쇠}} — 배열은 이어 붙이고 한 값은 가장 높은 층이 이긴다."""
    scalar, lists, local = {}, dict((k, []) for k in LIST_KEYS), set()
    user_unsandboxed = None
    for name, data, _state in lyr:
        if data is None:
            continue
        for k in LIST_KEYS:
            ok, v = _get(data, k)
            if ok and isinstance(v, list):
                for x in v:
                    if isinstance(x, str) and x not in lists[k]:
                        lists[k].append(x)
        for k in ONE_KEYS + (UNSANDBOXED,):
            ok, v = _get(data, k)
            if ok:
                scalar[k] = v
                if name == "local":
                    local.add(k)
                if name == "user" and k == UNSANDBOXED:
                    user_unsandboxed = v
    if user_unsandboxed is False:
        scalar[UNSANDBOXED] = False
    return {"scalar": scalar, "lists": lists, "local": local}


def covers(entry, anchor, home, project, target):
    """항목 하나가 target(절대 길)을 덮는가. anchor는 "sandbox"(allowWrite · additionalDirectories) 또는 "rule"(Edit · Write 괄호 안).
    첫 글롭 글자 앞까지가 앞머리 — 앞머리가 target의 조상 · 같음 · 자손이면 덮는다. 낱말 가운데서 잘리면 그 낱말은 떼어 더 넓게 본다."""
    home = os.path.normpath(str(home))
    project = os.path.normpath(os.path.abspath(str(project)))
    e = str(entry)
    if anchor == "sandbox":
        if e == "~" or e.startswith("~/"):
            p = home + e[1:]
        elif e.startswith("/"):
            p = "/" + e.lstrip("/")
        else:
            p = project + "/" + e
    else:
        if e.startswith("//"):
            p = "/" + e[2:].lstrip("/")
        elif e == "~" or e.startswith("~/"):
            p = home + e[1:]
        elif e.startswith("/"):
            p = project + e
        else:
            p = project + "/" + e
    cut = len(p)
    for i, ch in enumerate(p):
        if ch in "*?[":
            cut = i
            break
    pre = p[:cut]
    if cut < len(p) and not pre.endswith("/"):
        pre = pre[:pre.rfind("/") + 1]
    if len(pre) > 1:
        pre = pre.rstrip("/")
    pre = os.path.normpath(pre or "/")
    tgt = os.path.normpath(str(target))
    return pre == tgt or tgt.startswith(pre.rstrip(os.sep) + os.sep) or pre.startswith(tgt.rstrip(os.sep) + os.sep)


def candidates(words):
    """묶음 1 줄의 거부 후보 — 만들 수 없으면 None(첫 낱말이 `*`이거나 낱말에 `?` · `[`)."""
    w = list(words)
    if not w or w[0] == "*" or any("?" in x or "[" in x for x in w):
        return None
    if len(w) == 1:
        return ["Bash(%s *)" % w[0]]
    rest = " ".join(w[1:])
    return ["Bash(%s %s *)" % (w[0], rest), "Bash(%s * %s *)" % (w[0], rest), "Bash(%s * %s)" % (w[0], rest)]


def _group1(lines):
    """(후보 글들, 후보를 만들지 못한 줄 수)."""
    cands, bad = [], 0
    for ln in lines:
        if ln.group != 1:
            continue
        got = candidates(ln.words)
        if got is None:
            bad += 1
            continue
        for c in got:
            if c not in cands:
                cands.append(c)
    return cands, bad


def _rule_path(entry):
    """`Edit(…)` · `Write(…)` 항목의 괄호 안 글. 그 밖이면 None."""
    for head in ("Edit(", "Write("):
        if entry.startswith(head) and entry.endswith(")"):
            return entry[len(head):-1]
    return None


def _first(s):
    parts = str(s).split()
    return parts[0] if parts else ""


def _programs(platform, which):
    """(예?, 글)."""
    if platform == "darwin":
        return (True, "")
    if platform == "win32":
        return (False, "Windows에서는 샌드박스가 돌지 않는다 — WSL2 안에서 쓴다")
    missing = [n for n in ("bubblewrap", "socat") if not which("bwrap" if n == "bubblewrap" else n)]
    if missing:
        return (False, "없음: %s — 사용자가 직접 깐다: %s" % (", ".join(missing), INSTALL_HINT))
    return (True, "")


def _dotted(v):
    return ".".join(str(x) for x in v)


def rows(m, lyr, places, home, project, ver, progs, platform, listing, not_ignored, cands, bad_cands):
    """줄 1~6 [(제목, 예?, 글)] — 글은 예일 때 덧붙이는 말이거나 아니오의 까닭. 줄 7 · 8은 _row7_8."""
    home = str(home)
    scalar, lists = m["scalar"], m["lists"]
    out = []
    # 1 판
    if ver is None:
        out.append((ROWS[0], False, "판을 읽지 못함"))
    elif tuple(ver) < MIN_VERSION:
        t = "%s — %s 이상이 필요" % (_dotted(ver), _dotted(MIN_VERSION))
        if tuple(ver) < ONFAILURE_VERSION:
            t += " · 고장이면 통과하는 판"
        out.append((ROWS[0], False, t))
    else:
        out.append((ROWS[0], True, "(%s)" % _dotted(ver)))
    # 2 프로그램
    out.append((ROWS[1], progs[0], progs[1]))
    # 3 설정
    miss = []
    for name, want in (("enabled", True), ("failIfUnavailable", True), ("allowUnsandboxedCommands", False)):
        key = UNSANDBOXED if name == "allowUnsandboxedCommands" else "sandbox." + name
        if scalar.get(key, None) is not want:
            miss.append(name)
    why = []
    bads = [_place(path, home) for (_name, path), (_n, _d, st) in zip(places, lyr) if st == "bad"]
    if bads:
        why.append("읽지 못한 설정 파일: " + ", ".join(bads))
    if miss:
        why.append("빠진 칸: " + ", ".join(miss))
    if scalar.get("sandbox.filesystem.disabled") is True:
        why.append("filesystem.disabled가 켜져 있다")
    if lists["sandbox.network.allowUnixSockets"] or scalar.get("sandbox.network.allowAllUnixSockets") is True:
        why.append("유닉스 소켓이 열려 있다 — WSL2에서 Windows 프로그램을 띄울 수 있다")
    out.append((ROWS[2], not why, " · ".join(why)))
    # 4 쓰기 허용
    target = os.path.join(os.path.normpath(home), ".devkit-grow", "block")
    why = []
    if not any(x.rstrip("/") == RESULTS for x in lists["sandbox.filesystem.allowWrite"]):
        why.append("쓰기 허용에 %s가 없다" % RESULTS)
    elif platform not in ("darwin", "win32") and not os.path.isdir(os.path.join(home, ".devkit-grow", "results")):
        why.append("폴더가 없어 먹지 않는다 — 사용자가 터미널에서 mkdir -p %s" % RESULTS)
    hit = []
    for k in ("sandbox.filesystem.allowWrite", "permissions.additionalDirectories"):
        hit += [x for x in lists[k] if covers(x, "sandbox", home, project, target)]
    for x in lists["permissions.allow"]:
        inner = _rule_path(x)
        if inner is not None and covers(inner, "rule", home, project, target):
            hit.append(x)
    if hit:
        why.append("막을 목록 자리를 덮는 항목: " + _tilde(", ".join(hit), home))
    if covers(os.path.abspath(str(project)), "sandbox", home, project, target):
        why.append("작업 폴더가 막을 목록 자리를 품는다(작업 폴더는 늘 쓰인다)")
    out.append((ROWS[3], not why, " · ".join(why)))
    # 5 예외
    excl = [_first(x) for x in lists["sandbox.excludedCommands"] if _first(x)]
    hit = []
    for ln in listing[1] if listing[0] == "ok" else ():
        if ln.group != 1 or not ln.words:
            continue
        w = ln.words[0]
        if (excl and w == "*") or any(fnmatch.fnmatchcase(w, e) or fnmatch.fnmatchcase(e, w) for e in excl):
            if w not in hit:
                hit.append(w)
    out.append((ROWS[4], not hit, "예외 목록에 든 묶음 1 프로그램: " + ", ".join(hit) if hit else ""))
    # 6 거부·묻기 규칙
    deny, ask = lists["permissions.deny"], lists["permissions.ask"]
    miss_deny = [x for x in READ_DENY + EDIT_DENY + tuple(cands) if x not in deny]
    miss_ask = [x for x in ASK_RULES if x not in ask and x not in deny]
    n = len(miss_deny) + len(miss_ask) + (0 if scalar.get("permissions.blockWritesOutsideWorkingDirectories") is True else 1)
    why = []
    if n:
        why.append("빠진 규칙 %d" % n)
    if bad_cands:
        why.append("후보를 만들지 못한 줄 %d" % bad_cands)
    if not_ignored and any(x in miss_deny for x in cands):
        why.append("후보를 적지 않음 — 설정 파일이 git에 무시되지 않는다")
    out.append((ROWS[5], not why, " · ".join(why)))
    return out


def _row7_8(m, listing, probe_res):
    """줄 7 · 8."""
    why = []
    if listing[0] == "bad":
        why.append("깨짐: %s" % listing[1])
    elif listing[0] == "none" or not listing[1]:
        why.append("막을 목록 없음 — 내장 줄만으로는 다섯 묶음을 덮지 못한다 · doctor.py block add 로 처음 줄을 적는다")
    if m["scalar"].get("disableAllHooks") is True:
        why.append("disableAllHooks가 켜져 훅이 돌지 않는다")
    seven = (ROWS[6], not why, " · ".join(why))
    if probe_res is None:
        eight = (ROWS[7], False, "안 봄 — 설정을 적은 뒤 연 새 대화에서 doctor.py fence --probe")
    elif probe_res[0] == "blocked":
        eight = (ROWS[7], True, "")
    elif probe_res[0] == "open":
        eight = (ROWS[7], False, "걸려 있지 않다")
    else:
        eight = (ROWS[7], False, probe_res[1])
    return seven, eight


def items(m, home, lines, progs_ok, platform, seen_blocked, ignored):
    """(적을 것 [(열쇠, "set"|"add", 값)], 알림 글들). 빠진 것만 · 한 값은 local에 그 열쇠가 없을 때만 적을 것으로 센다."""
    scalar, lists, local = m["scalar"], m["lists"], m["local"]
    its, notes = [], []

    def one(key, want):
        if scalar.get(key, None) is want:
            return
        if key in local:
            notes.append(MSG_OTHER_VALUE % key)
        else:
            its.append((key, "set", want))

    def many(key, vals, also=()):
        for v in vals:
            if v not in lists[key] and not any(v in lists[a] for a in also):
                its.append((key, "add", v))

    one("sandbox.enabled", True)
    if progs_ok:
        if scalar.get("sandbox.failIfUnavailable", None) is not True:
            if "sandbox.failIfUnavailable" in local:
                notes.append(MSG_OTHER_VALUE % "sandbox.failIfUnavailable")
            elif seen_blocked:
                its.append(("sandbox.failIfUnavailable", "set", True))
    one(UNSANDBOXED, False)
    many("sandbox.filesystem.allowWrite", (RESULTS,))
    many("sandbox.filesystem.denyRead", CRED_PATHS)
    cands, _bad = _group1(lines)
    many("permissions.deny", READ_DENY + EDIT_DENY + (tuple(cands) if ignored is not False else ()))
    many("permissions.ask", ASK_RULES, also=("permissions.deny",))
    one("permissions.blockWritesOutsideWorkingDirectories", True)
    return its, notes


def item_text(it):
    key, kind, val = it
    return "%s %s %s" % (key, "=" if kind == "set" else "+=", json.dumps(val, ensure_ascii=False))


def token(its):
    """적을 것의 목록만으로 셈한 표 — 탐침 결과는 넣지 않는다."""
    return hashlib.sha256("\n".join(item_text(i) for i in its).encode("utf-8")).hexdigest()[:16]


# ---------- 탐침 ----------

def _account_home():
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    except Exception:
        return None


def _make(folder):
    """folder에 탐침 파일을 만든다 — 만든 길 · 막혔으면 None. 다른 OSError는 그대로 올라간다."""
    path = os.path.join(folder, PROBE_PREFIX + os.urandom(4).hex())
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as e:
        if isinstance(e, PermissionError) or e.errno in (errno.EROFS, errno.EACCES, errno.EPERM):
            return None
        raise
    os.close(fd)
    return path


def probe(home, account_home=None):
    """(상태, 글) — 상태는 open · blocked · error. 만든 탐침 파일은 곧바로 지운다."""
    home = str(home)
    try:
        acct = (account_home or _account_home)()
    except Exception:
        acct = None
    if acct:
        try:
            if os.path.realpath(acct) != os.path.realpath(home):
                return ("error", PROBE_OTHER_HOME)
        except Exception:
            pass
    grow = os.path.join(home, ".devkit-grow")
    spots = [home]
    if os.path.isdir(os.path.join(grow, "block")):
        spots.append(os.path.join(grow, "block"))
    try:
        for folder in spots:
            made = _make(folder)
            if made is not None:
                return _unlink(made, home, ("open", PROBE_OPEN))
        results = os.path.join(grow, "results")
        if not os.path.isdir(results):
            return ("blocked", PROBE_BLOCKED)
        made = _make(results)
        if made is None:
            return ("error", PROBE_RESULTS_FAIL)
        return _unlink(made, home, ("blocked", PROBE_BLOCKED))
    except OSError as e:
        return ("error", "확인 못 함(%s)" % type(e).__name__)


def _unlink(path, home, ok):
    try:
        os.unlink(path)
    except OSError:
        return ("error", "만든 파일을 지우지 못했습니다: %s" % _place(path, home))
    return ok


# ---------- 적기 ----------

def _bytes_of(path):
    """파일의 바이트 · 없으면 None."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _apply(data, chosen):
    """data에 적을 것을 더한다. 꼴이 맞지 않으면 False."""
    for key, kind, val in chosen:
        parts = key.split(".")
        cur = data
        for k in parts[:-1]:
            if k not in cur:
                cur[k] = {}
            cur = cur[k]
            if not isinstance(cur, dict):
                return False
        last = parts[-1]
        if kind == "set":
            if last not in cur:
                cur[last] = val
        else:
            lst = cur.setdefault(last, [])
            if not isinstance(lst, list):
                return False
            if val not in lst:
                lst.append(val)
    return True


def _parse_only(only, n):
    """쉼표로 가른 번호(1..n · 겹침 없음) → 오름차순 번호들. 틀리면 None."""
    nums = []
    for tok in str(only).split(","):
        if not tok.isdigit() or tok != str(int(tok)):
            return None
        i = int(tok)
        if i < 1 or i > n or i in nums:
            return None
        nums.append(i)
    return sorted(nums)


def _approve_cmd(home, project, approved, only, seen_blocked):
    return "python3 %s/scripts/doctor.py fence --approved %s%s%s --project %s" % (
        sh_path(_package(), home), shlex.quote(str(approved)),
        "" if only is None else " --only " + shlex.quote(str(only)),
        " --seen-blocked" if seen_blocked else "", sh_path(project, home))


def _write_local(project, data, old_bytes):
    """data를 .claude/settings.local.json으로 바꿔 놓는다. 바이트 두 번 읽기로 사이에 바뀐 것을 본다. OSError는 올라간다(임시 파일은 지운다)."""
    d = os.path.join(project, ".claude")
    lp = os.path.join(d, "settings.local.json")
    tmp = os.path.join(d, ".settings.local.json.devkit-%d.tmp" % os.getpid())
    body = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        mode = (os.stat(lp).st_mode & 0o777) if old_bytes is not None else None
        os.makedirs(d, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            view = memoryview(body)
            while len(view):
                view = view[os.write(fd, view):]
            if mode is not None:
                os.chmod(tmp, mode)
            os.fsync(fd)
        finally:
            os.close(fd)
        if _bytes_of(lp) != old_bytes:
            os.unlink(tmp)
            return MSG_CHANGED
        os.replace(tmp, lp)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return None


def _approve(home, project, its, approved, only, seen_blocked):
    conduct, _block = _mods()
    if not its:
        return (0, MSG_NOTHING)
    if approved != token(its):
        return (1, MSG_STALE)
    chosen = its
    if only is not None:
        nums = _parse_only(only, len(its))
        if nums is None:
            return (1, None)
        chosen = [its[i - 1] for i in nums]
    lp = os.path.join(project, ".claude", "settings.local.json")
    if os.path.islink(lp):
        return (1, MSG_LINK)
    state, data = conduct.read_json(lp)
    if state == "bad" or (state == "ok" and not isinstance(data, dict)):
        return (1, MSG_SHAPE)
    data = {} if state == "none" else data
    try:
        old = _bytes_of(lp)
    except OSError:
        return (1, MSG_SHAPE)
    if not _apply(data, chosen):
        return (1, MSG_SHAPE)
    try:
        changed = _write_local(project, data, old)
    except OSError:
        has = any(k == "sandbox.failIfUnavailable" for k, _kind, _v in its)
        return (1, MSG_WRITE + "\n" + _approve_cmd(home, project, approved, only, seen_blocked and has))
    if changed is not None:
        return (1, changed)
    return (0, "적었습니다: %d개 — .claude/settings.local.json\n" % len(chosen) + APPLY_NOTE)


# ---------- 돌리기 ----------

def run(home, cfg, project, approved=None, only=None, probe_on=False, seen_blocked=False, env=None, version=None, which=None,
        platform=None, ignored=None, account_home=None):
    """(rc, 글). 가짜를 넘기지 않으면 진짜 claude · which · sys.platform · git · pwd를 쓴다. 끝남 값: 적을 것이 있으면 2 · 없고 여덟 줄이 다 예면 0 · 그 밖 1."""
    _conduct, block = _mods()
    home, project = str(home), os.path.abspath(str(project))
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    if which is None:
        def which(name):
            return shutil.which(name, path=env.get("PATH"))
    lyr = layers(cfg, project)
    m = merged(lyr)
    listing = block.read_list(home)
    lines = listing[1] if listing[0] == "ok" else ()
    cands, bad_cands = _group1(lines)
    ign = None
    if cands:
        ign = (ignored or git_ignored)(project)
    progs = _programs(platform, which)
    probe_res = probe(home, account_home) if (probe_on and approved is None) else None
    sb = bool(seen_blocked) or (probe_res is not None and probe_res[0] == "blocked")
    its, notes = items(m, home, lines, progs[0], platform, sb, ign)
    if approved is not None:
        return _approve(home, project, its, approved, only, bool(seen_blocked))
    try:
        ver = (version or (lambda: claude_version(env)))()
    except Exception:
        ver = None
    table = rows(m, lyr, _places(cfg, project), home, project, ver, progs, platform, listing,
                 ign is False, cands, bad_cands)
    seven, eight = _row7_8(m, listing, probe_res)
    table = table + [seven, eight]
    out = ["겹 점검 — " + _place(project, home)]
    for title, yes, text in table:
        out.append("- %s: %s" % (title, ("예" + (" " + text if text else "")) if yes else "아니오 — " + text))
    miss = sum(1 for _t, yes, _x in table if not yes)
    out.append(VERDICT_YES if miss == 0 else VERDICT_NO % miss)
    out.append(NOT_SEEN)
    probe_error = probe_res is not None and probe_res[0] == "error"
    if (progs[0] and m["scalar"].get("sandbox.failIfUnavailable", None) is not True and "sandbox.failIfUnavailable" not in m["local"]
            and not sb and not probe_error):
        out.append(MSG_FAIL_LATER)
    if ign is False and any(c not in m["lists"]["permissions.deny"] for c in cands):
        out.append(MSG_NOT_IGNORED)
    out.extend(notes)
    if its:
        out.append("적을 것(.claude/settings.local.json에 더하기만):")
        for i, it in enumerate(its, 1):
            out.append("  %d. %s" % (i, item_text(it)))
        has = any(k == "sandbox.failIfUnavailable" for k, _kind, _v in its)
        out.append("승인되면: doctor.py fence --approved %s%s --project %s" % (token(its), " --seen-blocked" if has else "", sh_path(project, home)))
        return (2, "\n".join(out))
    return (0 if miss == 0 else 1, "\n".join(out))
