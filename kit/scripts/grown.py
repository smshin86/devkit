"""devkit grown: 자란 도구(찾아 받은 스킬 · 만든 스킬)의 목록 · 선반 · 신호를 다룬다.

이 판에서 도는 것: 줄의 문법 · 이름 · 폴더 지문 · 「글만」 · 넘을 선 · `list` · `check`(읽기만) · `fetch`(받아서 풀어 보이기).
들여올 때는 아무것도 돌리지 않고 아무것도 찍지 않는다. 형제 모듈(`conduct` · `results` · `doctor`)과
`subprocess` 따위는 함수 안에서만 들여온다. 파이썬 3.8 · 기본 모듈만.
"""
import sys

sys.dont_write_bytecode = True

import datetime
import hashlib
import json
import os
import re
from pathlib import Path

GROW = ".devkit-grow"
SHOWN = "~/.devkit-grow"                 # 글에 찍는 자리 — 홈의 절대 길을 찍지 않는다
SHELF_PARTS = (GROW, "shelf")
TOOLS_PARTS = (GROW, "tools", "tools.md")
ROWS_PARTS = (GROW, "tools", "rows.md")
INCOMING_PARTS = (GROW, "incoming")
MARKET = "devkit-shelf"
MARKET_OWNER = {"name": "devkit"}
MADE, FOUND = "made", "found"
HOST_URL = "https://github.com/"
GUIDES = ("start", "check", "find", "doctor", "result", "seek", "make")
KINDS5 = ("살펴보기", "글", "조사", "설계", "그 밖")
SORTS = ("찾은 스킬", "만든 스킬")
TOOL_STATES = ("씀", "내려 둠")
ROW_STATES = ("시험 중", "씀", "내려 둠", "그대로")
LIVE = ("시험 중", "씀")

RE_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}Z")
TIME_FORM = "%Y-%m-%d %H:%M:%SZ"
RE_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
RE_SOURCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
RE_COMMIT = re.compile(r"[0-9a-f]{40}")
RE_SHA = re.compile(r"[0-9a-f]{64}")
RE_INSTALLS = re.compile(r"[1-9][0-9]{0,9}")
RE_WHEN_CHAR = re.compile(r"[가-힣A-Za-z0-9 .,·()\-]")
RE_AT = re.compile(r"줄 [234]|종류 (?:살펴보기|글|조사|설계|그 밖)")
RE_LICENSE_FILE = re.compile(r"(?i)(LICEN[SC]E|COPYING)([.-][A-Za-z0-9.]+)?")
RE_BANG = re.compile(r"(?:^|(?<=\s))!`")
RE_BANG_FENCE = re.compile(r"(?:`{3,}|~{3,})!")
RE_AT_REF = re.compile(r"(?:^|(?<=\s))@(?=[A-Za-z0-9_./~-])")
RE_URL = re.compile(r"(?i)\b(?:https?|ftp)://")
RE_SECRET = re.compile(r"(?i)api[_ -]?key|token|secret|credential|\.env\b|\.ssh\b|\.aws\b")

MAX_NAME, MAX_PART = 23, 20
MAX_LIVE = 10                 # 살아 있는 자란 줄(씀 + 시험 중)
MAX_WHEN = 60
MAX_LIST = 256 * 1024         # tools.md · rows.md 하나의 크기 — 넘으면 「읽지 못함」
STALE_DAYS = 90               # doctor.STALE_DAYS와 같은 값(같은 값 시험 — 들여오지 않는다)
MAKE_DAYS = 90
MAX_FILES, MAX_FILE, MAX_TOTAL = 40, 256 * 1024, 1024 * 1024
MAX_REPO = 200 * 1024 * 1024
MAX_TREE = 8 * 1024 * 1024    # ls-tree 출력 상한
TIMEOUT = 60
INCOMING_DAYS = 7
CUT = 120                     # 받은 글에서 온 한 줄을 자르는 길이
MAX_SKILL_LINES, MAX_MAKE_FILES = 120, 5
MAX_SHOWN = 30                # 받은 글에서 온 줄을 한 묶음에 보이는 수
MAX_CHUNK = 2000              # 대화 시작 덩이(글자)
MAX_PRINT_READ = 2 * 1024 * 1024   # 대화 시작의 지문 견주기가 읽는 합
TEXT_EXT = (".md", ".txt")
SCRIPT_EXT = (".py", ".sh", ".bash", ".zsh", ".fish", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".ps1", ".bat", ".cmd")
DOWNLOADERS = ("curl", "wget", "iwr", "irm", "Invoke-WebRequest", "Invoke-RestMethod")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish", "pwsh", "powershell", "iex", "Invoke-Expression",
          "python", "python3", "node", "perl", "ruby")
RUNNERS = ("npx", "bunx", "pnpm dlx", "yarn dlx", "uvx", "pipx run")

ALLOWED_FOUND = frozenset(("name", "description", "license"))
ALLOWED_MADE = frozenset(("name", "description"))

USAGE = ("쓰는 법: grown.py [list [--project <폴더>] | check --from <폴더> | fetch … | put … | on <이름|made> --project <폴더> |"
         " drop <이름|made> --project <폴더> [--retire] | make … | row --at <자리> --tool <이름> --state <상태> [--when <글>]]")

RE_CMD_WORD = re.compile(r"[a-z][a-z-]{0,15}")
MSG_NO_HOME = "홈 폴더를 찾지 못함"
MSG_BAD_USAGE = "쓰는 법이 틀렸다"
MSG_SHAPE = "이름의 꼴이 아니다(소문자 · 숫자 · 붙임표 · 23자 · 조각 20자)"
MSG_NOT_MADE = "만든 스킬의 꼴이 아니다"

# 이 판에서 도는 명령(나머지는 뒤 판에서 채운다 — 지금은 모르는 명령과 같게 답한다).
# 명령 → (값을 받는 열쇠, 불 열쇠, 위치 인수의 최대 수)
COMMANDS = {
    "list": (("--project",), (), 0),
    "check": (("--from",), (), 0),
    "fetch": (("--source", "--skill", "--dir", "--commit"), ("--latest",), 1),
    "put": (("--name", "--source", "--dir", "--commit", "--sha", "--project", "--installs", "--trial"), ("--replace", "--again"), 1),
    "on": (("--project",), (), 1),
    "drop": (("--project",), ("--retire",), 1),
    "make": (("--from", "--name", "--sha", "--where", "--project"), ("--replace",), 0),
    "row": (("--at", "--tool", "--state", "--when"), (), 0),
}


class GrownError(Exception):
    """까닭 글 하나(와 그 아래 줄들)를 들고 올라가는 오류."""

    def __init__(self, text, lines=()):
        Exception.__init__(self, text)
        self.lines = list(lines)


class Refuse(GrownError):
    """명령이 `거절 — <까닭>`으로 끝나는 오류(바뀐 것 없음)."""


class Stop(GrownError):
    """명령이 `멈춤 — <까닭>`으로 끝나는 오류(바뀐 것 없음)."""


def _conduct():
    """conduct는 맨 위에서 doctor를 들여오므로 여기서(함수 안에서) 들여온다. 제 폴더를 sys.path 맨 앞에 둔 뒤."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path[:1]:
        sys.path.insert(0, here)
    import conduct
    return conduct


def _results():
    _conduct()
    import results
    return results


# ---------- 줄의 문법 ----------

def split_lines(text):
    """`\\n`으로만 가른다(끝이 빈 조각이면 하나 뗀다). str.splitlines는 쓰지 않는다 — U+2028 · \\x0b · \\x1c도 줄로 갈라 버린다."""
    parts = text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return parts


def _time_ok(v):
    if not isinstance(v, str) or RE_TIME.fullmatch(v) is None:
        return False
    try:
        datetime.datetime.strptime(v, TIME_FORM)
    except ValueError:
        return False
    return True


def _cells(text, count):
    """`- ` 줄을 칸으로. 칸 수가 다르거나 빈 칸 · 앞뒤 빈칸이 있으면 None. 끝 `\\r` 하나는 뗀다."""
    if not isinstance(text, str):
        return None
    if text.endswith("\r"):
        text = text[:-1]
    if not text.startswith("- "):
        return None
    cells = text[2:].split(" | ")
    if len(cells) != count:
        return None
    for c in cells:
        if c == "" or c != c.strip():
            return None
    return cells


def parse_tool_line(text):
    """tools.md 한 줄 → 10칸 tuple 또는 None."""
    cells = _cells(text, 10)
    if cells is None:
        return None
    when, name, sort, source, folder, commit, sha, installs, lic, state = cells
    if not _time_ok(when) or check_name_shape(name) is not None or sort not in SORTS or state not in TOOL_STATES:
        return None
    if RE_SHA.fullmatch(sha) is None:
        return None
    if sort == "찾은 스킬":
        if RE_SOURCE.fullmatch(source) is None:
            return None
        raw = folder.encode("utf-8")
        if path_ok(raw) is not None or len(raw) > 200 or folder == ".":
            return None
        if RE_COMMIT.fullmatch(commit) is None:
            return None
        if installs != "-" and RE_INSTALLS.fullmatch(installs) is None:
            return None
        if lic != "머리말" and RE_LICENSE_FILE.fullmatch(lic) is None:
            return None
    else:
        if (source, folder, commit, installs, lic) != ("-", "-", "-", "-", "-"):
            return None
    return tuple(cells)


def format_tool_line(cells):
    return "- " + " | ".join(cells)


def parse_row_line(text):
    """rows.md 한 줄 → 5칸 tuple 또는 None."""
    cells = _cells(text, 5)
    if cells is None:
        return None
    when, at, tool, state, why = cells
    if not _time_ok(when) or state not in ROW_STATES:
        return None
    if at == "-":
        if state != "그대로":
            return None
    elif RE_AT.fullmatch(at) is None:
        return None
    rest = tool[5:] if tool.startswith("made:") else tool
    if check_name_shape(rest) is not None:
        return None
    if why != "-":
        if state == "그대로" or len(why) > MAX_WHEN:
            return None
        for ch in why:
            if RE_WHEN_CHAR.fullmatch(ch) is None:
                return None
    return tuple(cells)


def format_row_line(cells):
    return "- " + " | ".join(cells)


def read_list(path):
    """(items, bad) — items = [(줄 번호, 칸 tuple)] · bad = [줄 번호]. 없으면 ([], []).

    보통 파일이 아니거나 MAX_LIST를 넘거나 UTF-8이 아니면 GrownError("읽지 못함: <파일 이름>")."""
    path = Path(path)
    parse = parse_row_line if path.name == "rows.md" else parse_tool_line
    fail = GrownError("읽지 못함: " + path.name)
    try:
        f = _conduct().open_regular(path)
    except (FileNotFoundError, NotADirectoryError):
        return ([], [])
    except Exception:
        raise fail
    try:
        with f:
            raw = f.read(MAX_LIST + 1)
    except Exception:
        raise fail
    if len(raw) > MAX_LIST:
        raise fail
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise fail
    items, bad = [], []
    for n, line in enumerate(split_lines(text), 1):
        if line == "" or line == "\r" or line.startswith("#"):
            continue
        cells = parse(line)
        if cells is None:
            bad.append(n)
        else:
            items.append((n, cells))
    return (items, bad)


def latest(items, key):
    """열쇠마다 (시각, 줄 번호)가 가장 큰 칸 tuple. 같은 시각이면 뒤 줄. {열쇠: 칸 tuple}."""
    best = {}
    for n, cells in items:
        k = key(cells)
        rank = (cells[0], n)
        if k not in best or rank > best[k][0]:
            best[k] = (rank, cells)
    return dict((k, v[1]) for k, v in best.items())


def row_state(items):
    """자란 줄(rows.md)을 접는 하나뿐인 길 — (자리, 도구)마다 `그대로`를 뺀 가장 새 줄. {(자리, 도구): 칸 tuple}.

    `그대로` 줄은 상태를 바꾸지 않는다(살아 있는 줄을 지우지 않는다) — 시각 표시로만 쓴다."""
    return latest([(n, c) for n, c in items if c[3] != "그대로"], lambda c: (c[1], c[2]))


def _mkdir_private(p):
    """없으면 0700으로 만든다. 이미 있으면 그대로(심볼릭 링크면 GrownError)."""
    if os.path.islink(p):
        raise GrownError("심볼릭 링크가 있다: " + os.path.basename(str(p)))
    if os.path.lexists(p):
        if not os.path.isdir(p):
            raise GrownError("폴더 자리에 파일이 있다: " + os.path.basename(str(p)))
        return
    try:
        os.mkdir(p, 0o700)
    except FileExistsError:
        pass


def append_list(path, lines):
    """끝 `\\n` 없는 줄들을 다 쓸 때까지 `os.write`로 덧붙인다(O_APPEND · 0600 · 0을 돌려주면 OSError). 파일이 `\\n`으로 끝나지 않으면 앞에 `\\n`."""
    path = str(path)
    folder = os.path.dirname(path)
    missing = []
    cur = folder
    while not os.path.lexists(cur):
        missing.append(cur)
        up = os.path.dirname(cur)
        if up == cur:
            break
        cur = up
    for d in reversed(missing):
        _mkdir_private(d)
    _mkdir_private(folder)
    if os.path.islink(path):
        raise GrownError("심볼릭 링크가 있다: " + os.path.basename(path))
    prefix = ""
    if os.path.lexists(path):
        st = os.lstat(path)
        if st.st_mode & 0o170000 != 0o100000:
            raise GrownError("보통 파일이 아니다: " + os.path.basename(path))
        if st.st_size > 0:
            with open(path, "rb") as f:
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    prefix = "\n"
    data = (prefix + "".join(l + "\n" for l in lines)).encode("utf-8")
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        while data:
            n = os.write(fd, data)
            if n <= 0:
                raise OSError("쓰지 못했다: " + os.path.basename(path))
            data = data[n:]
    finally:
        os.close(fd)


# ---------- 이름 ----------

def check_name_shape(name):
    """None 또는 까닭. RE_NAME 전체 맞춤 · 23자 이하 · 조각(붙임표로 가른 것)마다 20자 이하."""
    if not isinstance(name, str) or RE_NAME.fullmatch(name) is None or len(name) > MAX_NAME:
        return MSG_SHAPE
    if any(len(p) > MAX_PART for p in name.split("-")):
        return MSG_SHAPE
    return None


def _tool_ids(kit):
    try:
        data = json.loads((Path(kit) / "tools.json").read_text(encoding="utf-8"))
        return [t["id"] for t in data["tools"] if isinstance(t, dict) and isinstance(t.get("id"), str)]
    except Exception:
        return []


def check_name(name, home, env, cwd, kit, replace=False, sort="찾은 스킬"):
    """None 또는 까닭(첫 하나만). 차례: 꼴 · 도구 id · 안내 이름 · 선반 이름 · 이미 있는 이름 · 이 자리의 이름."""
    why = check_name_shape(name)
    if why is not None:
        return why
    if name in _tool_ids(kit):
        return "꾸러미의 도구 이름과 같다"
    if name in GUIDES:
        return "꾸러미의 안내 이름과 같다"
    if name in (MADE, FOUND):
        return "선반이 쓰는 이름이다"
    try:
        items, _bad = read_list(Path(home).joinpath(*TOOLS_PARTS))
    except GrownError as e:
        return str(e)
    same = [(n, c) for n, c in items if c[1] == name]
    if same:
        last = latest(same, lambda c: c[1])[name]
        if not (replace and last[2] == sort):
            return "이미 있는 자란 도구의 이름이다"
    res = _results()
    if res.name_hit(name, res.names_here(env, cwd)):
        return "이 자리의 이름(홈 · 프로젝트 · 저장소)이 든다"
    return None


# ---------- 폴더 지문 ----------

def path_ok(raw):
    """raw: bytes(폴더에서의 상대 길) → None 또는 까닭."""
    try:
        text = raw.decode("utf-8")
    except (UnicodeDecodeError, AttributeError):
        return "UTF-8이 아닌 길이다"
    for ch in text:
        if ord(ch) < 0x20 or ord(ch) == 0x7f:
            return "길에 제어 글자가 있다"
    if "\\" in text:
        return "길에 역슬래시가 있다"
    if text.startswith("/"):
        return "길이 /로 시작한다"
    for piece in text.split("/"):
        if piece in ("", ".", ".."):
            return "길에 빈 조각 · . · ..이 있다"
    return None


def fingerprint(entries):
    """entries = [(path_bytes, sha256hex)] → 64자 소문자 16진."""
    entries = sorted(entries, key=lambda e: e[0])
    h = hashlib.sha256()
    for p, d in entries:
        h.update(p + b"\0" + d.encode("ascii") + b"\n")
    return h.hexdigest()


def _shown_rel(raw):
    return os.fsdecode(raw).encode("utf-8", errors="replace").decode("utf-8", errors="replace")


def disk_entries(folder):
    """→ (entries, files) · files = [(rel 글, bytes, executable)]. 거절이면 GrownError(까닭)."""
    folder = str(folder)
    found = []   # (rel bytes, 전체 길, executable, 크기)
    n_dirs = 0

    def walk_error(e):
        name = getattr(e, "filename", None)
        shown = _shown_rel(os.fsencode(os.path.relpath(name, folder))) if name else "?"
        raise GrownError("읽을 수 없는 폴더: " + shown)

    for top, dirs, names in os.walk(folder, followlinks=False, onerror=walk_error):
        dirs.sort()
        for nm in sorted(dirs + names):
            full = os.path.join(top, nm)
            rel = os.fsencode(os.path.relpath(full, folder)).replace(os.fsencode(os.sep), b"/")
            if nm == ".git":
                raise GrownError("하위 저장소(.git)가 있다")
            if os.path.islink(full):
                raise GrownError("심볼릭 링크가 있다: " + _shown_rel(rel))
            try:
                st = os.lstat(full)
            except OSError:
                raise GrownError("읽을 수 없는 것이 있다: " + _shown_rel(rel))
            kind = st.st_mode & 0o170000
            if nm in dirs:
                n_dirs += 1
                if n_dirs > MAX_FILES:
                    raise GrownError("폴더가 %d개를 넘는다" % MAX_FILES)
                continue
            if kind != 0o100000:
                raise GrownError("보통 파일이 아닌 것이 있다: " + _shown_rel(rel))
            why = path_ok(rel)
            if why is not None:
                raise GrownError("길이 맞지 않다(%s): %s" % (why, _shown_rel(rel)))
            found.append((rel, full, bool(st.st_mode & 0o111), st.st_size))
            if len(found) > MAX_FILES:          # 한도를 넘는 순간 멈춘다 — 끝까지 걸은 뒤에 견주지 않는다
                raise GrownError("파일이 %d개를 넘는다" % MAX_FILES)
    if not found:
        raise GrownError("파일이 없다")
    total = 0
    for rel, _full, _x, size in found:
        if size > MAX_FILE:
            raise GrownError("256 KiB를 넘는 파일: " + _shown_rel(rel))
        total += size
    if total > MAX_TOTAL:
        raise GrownError("모두 합쳐 1 MiB를 넘는다")
    entries, files = [], []
    for rel, full, x, _size in sorted(found, key=lambda f: f[0]):
        try:
            with open(full, "rb") as f:
                data = f.read()
        except OSError:
            raise GrownError("읽을 수 없는 파일: " + _shown_rel(rel))
        entries.append((rel, hashlib.sha256(data).hexdigest()))
        files.append((os.fsdecode(rel), data, x))
    return (entries, files)


def tree_entries(blobs):
    """blobs = [(rel bytes, 방식, data)] → entries(fingerprint로). 방식 120000 · 160000은 거절, 100755는 받는다."""
    entries = []
    for rel, mode, data in blobs:
        if mode == "120000":
            raise GrownError("심볼릭 링크가 있다: " + _shown_rel(rel))
        if mode == "160000":
            raise GrownError("하위 모듈이 있다: " + _shown_rel(rel))
        why = path_ok(rel)
        if why is not None:
            raise GrownError("길이 맞지 않다(%s): %s" % (why, _shown_rel(rel)))
        entries.append((rel, hashlib.sha256(data).hexdigest()))
    return entries


# ---------- 글만 ----------

def kind_of(rel, executable=False):
    """`글` · `스크립트` · `그 밖`."""
    base = rel.replace("\\", "/").rsplit("/", 1)[-1]
    ext = os.path.splitext(base)[1].lower()
    if ext in TEXT_EXT or RE_LICENSE_FILE.fullmatch(base) is not None:
        return "글"
    if ext in SCRIPT_EXT or executable:
        return "스크립트"
    return "그 밖"


RE_BLOCK_MARK = re.compile(r"[|>](?:[+-][0-9]?|[0-9][+-]?)?")      # 블록 글 표시(`|` `>` 뒤에 `+` `-` 숫자 한 자리)
RE_COLON_SPACE = re.compile(r":(?:[ \t]|$)")                         # 값이 새로 시작되는 자리(`:` 뒤가 빈칸이거나 줄 끝)


def _unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    return v


def read_front(text):
    """→ (상태, 칸 목록, 줄들). 상태 `none`(첫 줄이 --- 아님) · `open`(닫는 --- 없음) · `ok`.

    칸 목록 = [(줄 번호, 열쇠 또는 None, 값)] — 열 0에서 시작하는 줄(열쇠 없으면 None)과, 바로 앞 열 0 칸에 딸린 값으로 받지 못하는
    들여 쓴 줄(열쇠 None). 빈 줄 · 열 0의 # 줄은 뺀다. 들여 쓴 줄은 앞 칸의 값이 비었거나 블록 글 표시면 받고, 값이 있는 칸의 이어 쓴 줄은
    `:` 뒤가 빈칸이거나 줄 끝인 자리가 없을 때만 받는다(받은 들여 쓴 줄은 칸 목록에 올리지 않는다)."""
    lines = [l[:-1] if l.endswith("\r") else l for l in split_lines(text)]
    if not lines or lines[0] != "---":
        return ("none", [], lines)
    end = None
    for i in range(1, len(lines)):
        if lines[i] == "---":
            end = i
            break
    if end is None:
        return ("open", [], lines)
    entries = []
    prev = None                        # 바로 앞 열 0 칸: None(없음 · 꼴을 모름) · "free"(값이 비었거나 블록 표시) · "value"(값이 있음)
    for i in range(1, end):
        l = lines[i]
        if l.strip() == "":
            continue
        if l[0] in " \t":
            if not (prev == "free" or (prev == "value" and RE_COLON_SPACE.search(l) is None)):
                entries.append((i + 1, None, ""))
            continue
        if l.startswith("#"):
            continue
        if ":" not in l:
            entries.append((i + 1, None, ""))
            prev = None
        else:
            k, v = l.split(":", 1)
            raw = v.strip()
            entries.append((i + 1, k.strip(), _unquote(v)))
            prev = "free" if raw == "" or RE_BLOCK_MARK.fullmatch(raw) is not None else "value"
    return ("ok", entries, lines)


def front_value(text, key):
    """머리말의 `key` 값(첫 줄만) 또는 None."""
    state, entries, _lines = read_front(text)
    if state != "ok":
        return None
    for _n, k, v in entries:
        if k == key:
            return v
    return None


RE_FRONT_SPLIT = re.compile("[\x00-\x08\x0a-\x1f\x7f\u0085\u2028\u2029]")


def front_split_lines(lines):
    """read_front가 `ok`로 읽은 줄들에서 머리말(첫 `---`부터 닫는 `---`까지) 안에 줄을 가르는 글자 · 제어 글자(탭 빼고)가 남은 줄 번호들.
    줄 끝의 `\\r` 하나는 read_front가 이미 뗐다."""
    end = next(i for i in range(1, len(lines)) if lines[i] == "---")
    return [i + 1 for i in range(1, end) if RE_FRONT_SPLIT.search(lines[i]) is not None]


def text_only(files, allowed):
    """files = [(rel 글, data bytes, executable)] → (ok, [까닭])."""
    reasons = []
    names = [f[0] for f in files]
    for rel, _data, x in files:
        if kind_of(rel, x) != "글":
            reasons.append("%s 글 파일이 아니다" % rel)
        if x:
            reasons.append("%s 실행 파일로 적혀 있다" % rel)
    if "SKILL.md" not in names:
        reasons.append("SKILL.md 없음")
    for rel in names:
        if rel != "SKILL.md" and rel.rsplit("/", 1)[-1].casefold() == "skill.md":
            reasons.append("%s SKILL.md는 폴더 뿌리에 하나만 둔다" % rel)
    for rel, data, x in files:
        if kind_of(rel, x) != "글":
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            reasons.append("%s UTF-8이 아니다" % rel)
            continue
        if rel == "SKILL.md":
            state, entries, _lines = read_front(text)
            if state == "none":
                reasons.append("SKILL.md:1 머리말이 없다")
            elif state == "open":
                reasons.append("SKILL.md:1 머리말이 닫히지 않았다")
            else:
                for n, k, _v in entries:
                    if k is None:
                        reasons.append("SKILL.md:%d 머리말 줄의 꼴을 모른다" % n)
                    elif k not in allowed:
                        reasons.append("SKILL.md:%d 머리말 칸 「%s」은 받지 않는다" % (n, k))
                for n in front_split_lines(_lines):
                    reasons.append("SKILL.md:%d 머리말에 줄을 가르는 글자나 제어 글자가 있다" % n)
        for n, line in enumerate(split_lines(text), 1):
            if RE_BANG.search(line) is not None:
                reasons.append("%s:%d 셸 주입(!`)" % (rel, n))
            if RE_BANG_FENCE.search(line) is not None:
                reasons.append("%s:%d 셸 주입 울타리" % (rel, n))
            if RE_AT_REF.search(line) is not None:
                reasons.append("%s:%d @ 파일 참조" % (rel, n))
    return (not reasons, reasons)


# ---------- 받아서 돌리는 줄 · 실마리 줄 ----------

def _quote(line):
    return "".join(ch for ch in line if ord(ch) >= 0x20 and ord(ch) != 0x7f)[:CUT]


_RE_DOWNLOADER = re.compile(r"\b(?:" + "|".join(re.escape(d) for d in DOWNLOADERS) + r")\b")
_RE_RUNNER = re.compile(r"(?<![A-Za-z0-9_-])(?:" + "|".join(r"\s+".join(re.escape(w) for w in r.split(" ")) for r in RUNNERS) + r")(?![A-Za-z0-9_-])")


def _run_hit(line):
    m = _RE_DOWNLOADER.search(line)
    if m is not None:
        if "<(" in line:
            return True
        for piece in line[m.end():].split("|")[1:]:     # 내려받는 낱말 뒤쪽의 `|`마다 그 뒤 첫 낱말을 본다
            words = piece.split()
            if words and words[0] == "sudo":
                words = words[1:]
            if words and words[0].rsplit("/", 1)[-1] in SHELLS:
                return True
    return _RE_RUNNER.search(line) is not None


def _text_files(files):
    for rel, data, _x in files:
        try:
            yield rel, data.decode("utf-8")
        except UnicodeDecodeError:
            continue


def run_lines(files):
    """→ [(rel, 줄 번호, 인용)] — 받아서 돌리는 줄(UTF-8로 풀리는 모든 파일)."""
    out = []
    for rel, text in _text_files(files):
        for n, line in enumerate(split_lines(text), 1):
            if _run_hit(line):
                out.append((rel, n, _quote(line)))
    return out


def hint_lines(files):
    """→ [(rel, 줄 번호, 인용)] — 주소 · 비밀값 이름 꼴이 든 줄(거절하지 않는다 — 보이기만)."""
    out = []
    for rel, text in _text_files(files):
        for n, line in enumerate(split_lines(text), 1):
            if RE_URL.search(line) is not None or RE_SECRET.search(line) is not None:
                out.append((rel, n, _quote(line)))
    return out


# ---------- 넘을 선 ----------

def known_owners(kit):
    """→ set(소문자 주인) = tools.json의 use:true 도구 repo의 `/` 앞 + doctor.ADD_ORIGINS 값의 `/` 앞.
    자란 도구 줄 · use:false 도구 · 사용자의 말은 넓히지 않는다. doctor는 함수 안에서 들여온다(받기 · 깔기에서만)."""
    owners = set()
    try:
        data = json.loads((Path(kit) / "tools.json").read_text(encoding="utf-8"))
        for t in data["tools"]:
            if isinstance(t, dict) and t.get("use") is True and isinstance(t.get("repo"), str):
                owners.add(t["repo"].split("/", 1)[0].lower())
    except Exception:
        pass
    _conduct()
    import doctor
    for v in doctor.ADD_ORIGINS.values():
        owners.add(v.split("/", 1)[0].lower())
    return owners


def find_license(blob_names, front):
    """blob_names: 저장소 뿌리의 이름들(글 또는 bytes) → 라이선스 파일 이름 · 없고 머리말 license가 비지 않았으면 `머리말` · 아니면 None.
    뿌리 파일이 먼저(이름 차례 첫 맞춤)."""
    names = sorted(os.fsdecode(n) if isinstance(n, bytes) else n for n in blob_names)
    for n in names:
        if RE_LICENSE_FILE.fullmatch(n) is not None:
            return n
    if front:
        return "머리말"
    return None


def threshold(source, installs, text_ok, run_count, license_at, owners):
    """→ [거절 까닭] (빈 목록 = 넘음)."""
    why = []
    if license_at is None:
        why.append("라이선스를 찾지 못했다(저장소 뿌리의 라이선스 파일 · 머리말 license)")
    if run_count > 0:
        why.append("받아서 돌리는 줄이 있다(%d줄)" % run_count)
    if source.split("/", 1)[0].lower() not in owners:
        if not text_ok:
            why.append("모르는 출처인데 글만이 아니다")
        if installs is None:
            why.append("모르는 출처인데 깔린 횟수가 없다")
        elif installs < 1000:
            why.append("모르는 출처인데 깔린 횟수 %d가 1,000에 못 미친다" % installs)
    return why


# ---------- 다른 프로그램을 부르는 한자리 ----------

def git_env(env):
    """env에서 `GIT_`로 시작하는 열쇠를 모두 뺀 사본에 넷을 둔다(받은 env는 고치지 않는다)."""
    out = dict((k, v) for k, v in env.items() if not k.startswith("GIT_"))
    out["GIT_CONFIG_GLOBAL"] = "/dev/null"
    out["GIT_CONFIG_NOSYSTEM"] = "1"
    out["GIT_TERMINAL_PROMPT"] = "0"
    out["GIT_ASKPASS"] = "/bin/false"
    return out


GIT_ARGS = ["-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "-c", "credential.helper=",
            "-c", "core.hooksPath=/dev/null", "-c", "filter.lfs.process=", "-c", "filter.lfs.smudge=", "-c", "filter.lfs.required=false"]


def url_for(source, base_url=None):
    return (base_url or HOST_URL) + source + ".git"


def run_git(args, cwd, env, git=None, base_url=None, timeout=TIMEOUT, limit=MAX_TREE):
    """git을 부르는 유일한 자리 → (종료 코드, stdout bytes). 시간 넘김 124 · 프로그램 없음 127 · stdout이 limit 넘음 125. stderr는 버린다."""
    import subprocess
    argv = list(git or ["git"]) + GIT_ARGS + (["-c", "protocol.file.allow=always"] if base_url else []) + list(args)
    try:
        r = subprocess.run(argv, cwd=str(cwd), env=git_env(env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return (124, b"")
    except OSError:
        return (127, b"")
    if len(r.stdout) > limit:
        return (125, b"")
    return (r.returncode, r.stdout)


# ---------- 받기 ----------

def _git_fail(rc):
    if rc == 127:
        return Stop("git을 찾지 못했다")
    if rc == 124:
        return Stop("시간을 넘겼다(%d초)" % TIMEOUT)
    return Stop("받지 못했다(git %d)" % rc)


def _repo_size(path):
    total = 0
    for top, _dirs, names in os.walk(str(path), followlinks=False):
        for nm in names:
            try:
                total += os.lstat(os.path.join(top, nm)).st_size
            except OSError:
                pass
    return total


class _Repo(object):
    """임시 자리 안의 맨 저장소 하나. 작업 나무 · 꺼내 놓기 없음 — `ls-tree` · `cat-file`로만 읽는다."""

    def __init__(self, tmp, env, git, base_url, source):
        self.tmp = str(tmp)
        self.repo = os.path.join(self.tmp, "r.git")
        self.env, self.git, self.base_url = env, git, base_url
        self.url = url_for(source, base_url)

    def run(self, args, limit=MAX_TREE, bare=True):
        pre = ["--git-dir", self.repo] if bare else []
        return run_git(pre + list(args), self.tmp, self.env, git=self.git, base_url=self.base_url, timeout=TIMEOUT, limit=limit)

    def need(self, args, limit=MAX_TREE, bare=True):
        rc, out = self.run(args, limit=limit, bare=bare)
        if rc != 0:
            raise _git_fail(rc)
        return out

    def head(self):
        rc, out = run_git(["ls-remote", self.url, "HEAD"], self.tmp, self.env, git=self.git, base_url=self.base_url, timeout=TIMEOUT)
        if rc != 0:
            raise _git_fail(rc)
        first = out.split(b"\n", 1)[0].decode("ascii", errors="replace")
        sha = first.split("\t", 1)[0].strip()
        if RE_COMMIT.fullmatch(sha) is None:
            raise Stop("머리 커밋을 알아내지 못했다")
        return sha

    def init(self):
        self.need(["init", "-q", "--bare", self.repo], bare=False)

    def receive(self, sha):
        """얕게 한 번 · 안 되면 통째로 한 번(`git` 쪽 한도가 아니면). 받은 뒤 크기를 잰다."""
        rc, _out = self.run(["fetch", "-q", "--depth", "1", "--no-tags", "--no-recurse-submodules", self.url, sha])
        if rc != 0:
            if rc in (124, 127):
                raise _git_fail(rc)
            rc, _out = self.run(["fetch", "-q", "--no-tags", "--no-recurse-submodules", self.url, "+refs/heads/*:refs/remotes/o/*"])
            if rc != 0:
                raise _git_fail(rc)
            rc, _out = self.run(["cat-file", "-e", sha + "^{commit}"])
            if rc in (124, 127):
                raise _git_fail(rc)
            if rc != 0:
                raise Stop("그 커밋을 받지 못했다")
        if _repo_size(self.repo) > MAX_REPO:
            raise Refuse("저장소가 200 MiB를 넘는다")

    def find_dirs(self, sha, skill):
        out = self.need(["ls-tree", "-r", "-z", "--name-only", sha])
        want = skill.encode("utf-8")
        hits = []
        for name in out.split(b"\0"):
            parts = name.split(b"/")
            if len(parts) >= 2 and parts[-1] == b"SKILL.md" and parts[-2] == want:
                folder = b"/".join(parts[:-1])
                if path_ok(folder) is None and len(folder) <= 200 and folder not in hits:
                    hits.append(folder)
        return sorted(h.decode("utf-8") for h in hits)

    def read_tree(self, sha, folder, empty_ok=False):
        """폴더 아래 파일들 → (files, entries). files = [(rel 글, bytes, executable)]. 거절은 Refuse."""
        out = self.need(["ls-tree", "-r", "-z", "--long", sha, "--", folder])
        pre = folder.encode("utf-8") + b"/"
        ents = []
        for rec in out.split(b"\0"):
            if not rec:
                continue
            head, tab, path = rec.partition(b"\t")
            parts = head.split()
            if tab == b"" or len(parts) != 4:
                raise Stop("받은 목록을 읽지 못했다")
            mode, kind, obj, size = parts
            mode, obj = mode.decode("ascii"), obj.decode("ascii")
            rel = path[len(pre):] if path.startswith(pre) else path
            if mode == "120000":
                raise Refuse("심볼릭 링크가 있다: " + _shown_rel(rel))
            if mode == "160000" or kind == b"commit":
                raise Refuse("하위 모듈이 있다: " + _shown_rel(rel))
            if not path.startswith(pre) or kind != b"blob":
                continue
            ents.append((rel, mode, obj, int(size)))
        ents.sort(key=lambda e: e[0])
        if not ents:
            if empty_ok:
                return ([], [])
            raise Refuse("스킬 폴더를 찾지 못했다")
        for rel, _m, _o, _s in ents:
            if b".git" in rel.split(b"/"):
                raise Refuse("하위 저장소(.git)가 있다")
        if len(ents) > MAX_FILES:
            raise Refuse("파일이 %d개를 넘는다" % MAX_FILES)
        total = 0
        for rel, _m, _o, size in ents:
            if size > MAX_FILE:
                raise Refuse("256 KiB를 넘는 파일: " + _shown_rel(rel))
            total += size
        if total > MAX_TOTAL:
            raise Refuse("모두 합쳐 1 MiB를 넘는다")
        blobs, files = [], []
        for rel, mode, obj, size in ents:
            data = self.need(["cat-file", "blob", obj], limit=MAX_FILE)
            if len(data) != size:
                raise Stop("받지 못했다(git 0)")
            blobs.append((rel, mode, data))
            files.append((os.fsdecode(rel), data, mode == "100755"))
        try:
            entries = tree_entries(blobs)
        except GrownError as e:
            raise Refuse(str(e))
        return (files, entries)

    def root_names(self, sha):
        out = self.need(["ls-tree", "-z", "--name-only", sha])
        return [n for n in out.split(b"\0") if n]


def _clean_incoming(home):
    """고친 시각이 INCOMING_DAYS일 넘은 것을 지운다(심볼릭 링크는 링크만)."""
    import shutil
    import time
    inc = os.path.join(str(home), *INCOMING_PARTS)
    if os.path.islink(inc) or not os.path.isdir(inc):
        return
    limit = time.time() - INCOMING_DAYS * 86400
    for nm in os.listdir(inc):
        p = os.path.join(inc, nm)
        try:
            st = os.lstat(p)
            if st.st_mtime >= limit:
                continue
            if (st.st_mode & 0o170000) == 0o040000:
                shutil.rmtree(p)
            else:
                os.unlink(p)
        except OSError:
            pass


def _private_chain(path):
    """없는 폴더를 위에서부터 0700으로 만든다(링크 · 파일이 막으면 GrownError)."""
    missing = []
    cur = str(path)
    while not os.path.lexists(cur):
        missing.append(cur)
        up = os.path.dirname(cur)
        if up == cur:
            break
        cur = up
    for d in reversed(missing):
        _mkdir_private(d)
    _mkdir_private(str(path))


def _write_private_tree(dest, files):
    """dest(없는 자리)에 files를 0600으로(폴더는 0700) 쓴다. 이미 있으면 먼저 지운다(링크면 링크만)."""
    import shutil
    dest = str(dest)
    if os.path.islink(dest):
        os.unlink(dest)
    elif os.path.lexists(dest):
        shutil.rmtree(dest)
    _private_chain(dest)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    for rel, data, _x in files:
        p = os.path.join(dest, *rel.split("/"))
        _private_chain(os.path.dirname(p))
        fd = os.open(p, flags, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)


def _remove_own_tmp(inc, tmp):
    """`incoming/.tmp-…`가 맞을 때만 지운다."""
    import shutil
    tmp = str(tmp)
    if os.path.dirname(tmp) == str(inc) and os.path.basename(tmp).startswith(".tmp-") and os.path.isdir(tmp) and not os.path.islink(tmp):
        shutil.rmtree(tmp, ignore_errors=True)


# ---------- Claude Code를 부르는 한자리 · 마켓 · 선반 ----------

def run_claude(args, project, env, claude=None, timeout=TIMEOUT):
    """claude를 부르는 유일한 자리 → (종료 코드, stdout 글). 시간 넘김 124 · 프로그램 없음 127. stderr는 버린다."""
    import subprocess
    argv = list(claude or ["claude"]) + list(args)
    try:
        r = subprocess.run(argv, cwd=str(project), env=dict(env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return (124, "")
    except OSError:
        return (127, "")
    return (r.returncode, r.stdout.decode("utf-8", errors="replace"))


def _norm_path(p, platform):
    p = os.path.realpath(str(p))
    p = p.rstrip("/" + os.sep) or p
    if platform in ("darwin", "win32"):
        p = p.casefold()
    return p


def market_state(cfg, shelf, platform=None):
    """→ "none" | "ours" | "other" | "bad" — `<설정 폴더>/plugins/known_marketplaces.json`의 `devkit-shelf`가 이 선반인가."""
    platform = platform or sys.platform
    state, data = _conduct().read_json(Path(cfg) / "plugins" / "known_marketplaces.json")
    if state == "none":
        return "none"
    if state == "bad" or not isinstance(data, dict):
        return "bad"
    if MARKET not in data:
        return "none"
    rec = data[MARKET]
    src = rec.get("source") if isinstance(rec, dict) else None
    if isinstance(src, dict) and src.get("source") == "directory":
        path = src.get("path")
        if isinstance(path, str) and os.path.isabs(path) and _norm_path(path, platform) == _norm_path(shelf, platform):
            return "ours"
    return "other"


MSG_MARKET_OTHER = "같은 이름의 마켓(devkit-shelf)이 다른 원본으로 이미 있다 — 남의 마켓을 선반으로 믿지 않는다"
MSG_MARKET_BAD = "마켓 등록 파일을 읽지 못했다"
MSG_RELOAD = "이 대화에서 쓰려면 `/reload-plugins`를 친다"
MSG_NOT_LIVE = "쓰는 자란 도구가 아니다"
MSG_NO_PROJECT = "--project 폴더가 없다"


def _kit():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime(TIME_FORM)


def _project_dir(raw, cwd):
    p = raw if os.path.isabs(raw) else os.path.join(str(cwd), raw)
    p = os.path.normpath(p)
    if not os.path.isdir(p):
        raise Refuse(MSG_NO_PROJECT)
    return p


def _config(env):
    cfg = _conduct().config_dir(env)
    if cfg is None:
        raise Stop("설정 폴더를 찾지 못함")
    return cfg


def _claude_fail(what, rc):
    if rc == 127:
        return "claude를 찾지 못했다"
    josa = "이" if what.endswith("install") else "가"
    if rc == 124:
        return "%s%s 시간을 넘겼다(%d초)" % (what, josa, TIMEOUT)
    return "%s%s 실패했다(종료 %d)" % (what, josa, rc)


def _declared(project):
    """이 프로젝트의 로컬 설정에 선반 선언 줄(extraKnownMarketplaces)이 있는가."""
    state, data = _conduct().read_json(Path(project) / ".claude" / "settings.local.json")
    if state != "ok" or not isinstance(data, dict):
        return False
    ek = data.get("extraKnownMarketplaces")
    return isinstance(ek, dict) and MARKET in ek


def _local_paths(cfg, key):
    """깔린 기록에서 그 꾸러미의 local 기록들 → [(projectPath 글, realpath)]."""
    state, data = _conduct().read_json(Path(cfg) / "plugins" / "installed_plugins.json")
    if state != "ok" or not isinstance(data, dict) or not isinstance(data.get("plugins"), dict):
        return []
    recs = data["plugins"].get(key)
    out = []
    if isinstance(recs, list):
        for r in recs:
            if isinstance(r, dict) and r.get("scope") == "local" and isinstance(r.get("projectPath"), str) and r["projectPath"] != "":
                out.append((r["projectPath"], os.path.realpath(r["projectPath"])))
    return out


def _chain_tracked(path, made):
    """없는 폴더를 위에서부터 0700으로 만들고, 이번에 만든 것을 made에 더한다."""
    missing = []
    cur = str(path)
    while not os.path.lexists(cur):
        missing.append(cur)
        up = os.path.dirname(cur)
        if up == cur:
            break
        cur = up
    for d in reversed(missing):
        _mkdir_private(d)
        made.append(d)
    _mkdir_private(str(path))


def _prune(made):
    """이번 부름이 만든 폴더 가운데 비어 있는 것을 아래부터 지운다."""
    for d in reversed(made):
        try:
            os.rmdir(d)
        except OSError:
            pass


def _atomic_write(path, data):
    """같은 폴더의 `.<이름>.tmp-<pid>`에 쓰고 os.replace. data는 bytes 또는 글."""
    path = str(path)
    if isinstance(data, str):
        data = data.encode("utf-8")
    folder, base = os.path.split(path)
    tmp = os.path.join(folder, ".%s.tmp-%d" % (base, os.getpid()))
    if os.path.lexists(tmp):
        os.unlink(tmp)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_market_list(path):
    """→ (원문 bytes 또는 None, 항목 목록). 깨졌으면 Stop."""
    broken = Stop("선반의 목록 파일을 읽지 못했다")
    try:
        f = _conduct().open_regular(path)
    except (FileNotFoundError, NotADirectoryError):
        return (None, [])
    except Exception:
        raise broken
    try:
        with f:
            raw = f.read(MAX_LIST + 1)
        if len(raw) > MAX_LIST:
            raise broken
        data = json.loads(raw.decode("utf-8"))
    except Stop:
        raise
    except Exception:
        raise broken
    if (not isinstance(data, dict) or data.get("name") != MARKET or not isinstance(data.get("plugins"), list)
            or not all(isinstance(e, dict) and isinstance(e.get("name"), str) for e in data["plugins"])):
        raise broken
    return (raw, data["plugins"])


def _market_text(plugins):
    plugins = sorted(plugins, key=lambda e: e["name"].encode("utf-8"))
    return json.dumps({"name": MARKET, "owner": dict(MARKET_OWNER), "plugins": plugins}, ensure_ascii=False, indent=2) + "\n"


def _next_version(path):
    """그 꾸러미 폴더에 이미 있던 판 `0.0.<k>`의 k+1(읽지 못하면 1)."""
    try:
        with open(str(path), "rb") as f:
            data = json.loads(f.read(MAX_LIST).decode("utf-8"))
        m = re.fullmatch(r"0\.0\.([0-9]{1,9})", data["version"])
        return int(m.group(1)) + 1
    except Exception:
        return 1


def _line_ok(parse, fmt, cells):
    """쓰기 전의 왕복 검사 — 적은 줄을 다시 읽으면 같은 칸이 나와야 한다."""
    try:
        return parse(fmt(cells)) == tuple(cells)
    except Exception:
        return False


def _leftover_lines(cfg, shelf, project, mk_before, decl_before, add_ok):
    """되돌린 뒤에도 남는 것을 빠짐없이: 이번 부름이 처음 더한 선언 줄 · 마켓 등록(전부터 있던 것은 적지 않는다)."""
    out = []
    if not decl_before and (add_ok or _declared(project)):
        out.append("- 남은 것: 이 프로젝트의 로컬 설정에 선반 선언 줄(마켓은 빼지 않는다)")
    if mk_before == "none" and market_state(cfg, shelf) == "ours":
        out.append("- 남은 것: 이 PC의 마켓 등록(devkit-shelf — 마켓은 빼지 않는다)")
    return out


class _Lock(object):
    """`shelf/.lock` — O_EXCL로 만들고 pid를 적는다. 이미 있으면 Stop(스스로 치우지 않는다). 푸는 것은 그 파일만."""

    def __init__(self, shelf):
        self.path = os.path.join(str(shelf), ".lock")
        self.held = False

    def acquire(self):
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(self.path, flags, 0o600)
        except FileExistsError:
            raise Stop("선반이 잠겨 있다(%s/shelf/.lock) — 다른 grown 명령이 돌고 있지 않으면 사람이 지운다" % SHOWN)
        except OSError:
            raise Stop("선반의 잠금을 만들지 못했다")
        self.held = True
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        finally:
            os.close(fd)

    def release(self):
        if self.held:
            self.held = False
            try:
                os.unlink(self.path)
            except OSError:
                pass


# ---------- 신호 여섯 ----------

NO_ANSWER = "답 없음"
NO_TOOL = "없음"
MSG_UNKNOWN_TOOL = "목록에 없는 도구"
SIGNAL_FAIL = "신호를 세지 못했다 — doctor로 본다"
SIGNAL_KINDS = ("full", "raise", "review1", "review2", "stale", "make")
PLACE_ORDER = ("줄 2", "줄 3", "줄 4") + tuple("종류 " + k for k in KINDS5)


def place_of(case):
    """결과 건(6칸) → 자란 줄의 자리(`줄 2` · `종류 조사` …) 또는 None."""
    kind, row = case[1], case[2]
    if row in ("2", "3", "4"):
        return "줄 " + row
    if row in ("5", NO_TOOL) and kind in KINDS5:
        return "종류 " + kind
    return None


def place_text(place):
    if place.startswith("줄 "):
        return place[2:] + "번 줄"
    return "종류 「%s」" % place[3:]


def _mask(tool, known):
    return tool if known is None or tool in known else MSG_UNKNOWN_TOOL


def _tm(text):
    return datetime.datetime.strptime(text, TIME_FORM)


def _place_rank(place):
    return PLACE_ORDER.index(place) if place in PLACE_ORDER else len(PLACE_ORDER)


def signals(cases, rows, tools, now, known, which, usable=None, focus=None):
    return [(k, text) for k, _p, _t, text in signal_items(cases, rows, tools, now, known, which, usable, focus)]


def signal_items(cases, rows, tools, now, known, which, usable=None, focus=None):
    """→ [(갈래, 자리, 도구, 글)] — 차례는 full · raise · review1 · review2 · stale · make, 같은 갈래 안에서는 자리 차례.

    cases = 접은 결과 건(6칸) · rows · tools = `read_list`의 [(줄 번호, 칸)] · known = 목록에 있는 도구 이름 집합(None이면 가리지 않음)
    · usable = `row`가 받는 이름 집합(None이면 다 받음) · focus = {"case": 칸, "exact": 참거짓}(방금 적은 건만 본다 · 셈이 꼭 맞을 때만)."""
    which = set(which)
    exact = bool(focus and focus.get("exact"))
    fcase = focus.get("case") if focus else None
    fplace = place_of(fcase) if fcase else None
    ordered = [c for _i, c in sorted(enumerate(cases), key=lambda p: (p[1][0], p[0]))]
    by_place = {}
    for c in ordered:
        p = place_of(c)
        if p is not None:
            by_place.setdefault(p, []).append(c)
    row_times = {}
    for _n, r in rows:
        row_times.setdefault((r[1], r[2]), []).append(r[0])
    rows_latest = row_state(rows)
    now_dt = _tm(now) if now else datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    def later_row(place, tool, t):
        return any(x > t for x in row_times.get((place, tool), ()))

    answered_by = {}                             # (자리, 도구) → 답한 건(시각 차례) — 한 번만 묶는다
    for p, lst in by_place.items():
        for x in lst:
            if x[4] != NO_ANSWER:
                answered_by.setdefault((p, x[3]), []).append(x)

    def answered(place, tool):
        return answered_by.get((place, tool), ())

    found = []                                   # (갈래 순, 자리 순, 도구, 글, 자리)

    def add(kind, place, tool, text):
        found.append((SIGNAL_KINDS.index(kind), _place_rank(place), tool, text, place))

    if "full" in which:
        for (at, tool), rc in rows_latest.items():
            if rc[3] != "시험 중" or (fcase is not None and (at != fplace or tool != fcase[3])):
                continue
            n = sum(1 for x in answered(at, tool) if x[0] > rc[0])
            if n == 3 if exact else n >= 3:
                add("full", at, tool, "시험이 찼다: %s · %s — 시험 중 줄 뒤에 답한 건이 세 건이다. 새 도구와 옛 도구의 한마디를 나란히 보이고 바꿀지 · 내려 둘지 묻는다"
                    % (place_text(at), _mask(tool, known)))
    if "raise" in which:
        for place, tool in list(answered_by):
            if tool == NO_TOOL or not place.startswith("종류 "):
                continue
            if fcase is not None and (place != fplace or tool != fcase[3] or fcase[4] != "덕"):
                continue
            n = sum(1 for x in answered(place, tool) if x[4] == "덕")
            if n >= 3 and n % 3 == 0 and (usable is None or tool in usable) and (place, tool) not in row_times:
                kind = place[3:]
                add("raise", place, tool, "줄을 올릴 때: %s · %s — 「덕」이 %d번이다. 「%s에는 %s를 먼저 쓴다」를 줄로 올릴지 묻는다"
                    % (place_text(place), _mask(tool, known), n, kind, _mask(tool, known)))
    if "review1" in which:
        for place, lst in by_place.items():
            last = lst[-1]
            if fcase is not None and (place != fplace or last[:4] != fcase[:4] or not fcase[4].startswith("탓")):
                continue
            if last[4].startswith("탓") and last[3] != NO_TOOL and not later_row(place, last[3], last[0]):
                add("review1", place, last[3], "다시 볼 때: %s · %s — 마지막 한마디가 「탓」이다. 이 줄에 걸리는 다음 일에서 `devkit:seek`으로 다른 도구를 찾아본다"
                    % (place_text(place), _mask(last[3], known)))
    if "review2" in which:
        for place, tool in list(answered_by):
            if tool == NO_TOOL or (usable is not None and tool not in usable):
                continue
            if fcase is not None and (place != fplace or tool != fcase[3] or fcase[4] != "같음"):
                continue
            ans = answered(place, tool)
            run = 0
            while run < len(ans) and ans[len(ans) - 1 - run][4] == "같음":
                run += 1
            if (run == 3 if exact else run >= 3) and not later_row(place, tool, ans[len(ans) - run][0]):
                add("review2", place, tool, "다시 볼 때: %s · %s — 「같음」이 세 번 이어졌다. 이 줄에 걸리는 다음 일에서 `devkit:seek`으로 다른 도구를 찾아본다(바꾸지 않기로 하면 `그대로` 줄로 끈다)"
                    % (place_text(place), _mask(tool, known)))
    if "stale" in which and focus is None:
        for name, c in latest(tools, lambda c: c[1]).items():
            if c[9] != "씀":
                continue
            row_tool = "made:" + name if c[2] == "만든 스킬" else name
            top = max([c[0]] + [r[0] for _n, r in rows if r[2] == row_tool])
            if now_dt - _tm(top) > datetime.timedelta(days=STALE_DAYS):
                add("stale", "", name, "다시 볼 때: %s — 확인한 지 %d일이 넘었다(마지막 확인 %s)" % (name, STALE_DAYS, top[:10]))
    if "make" in which:
        if fcase is not None:
            targets = [fcase] if fplace is not None and fplace.startswith("종류 ") else []
        else:
            targets = [lst[-1] for p, lst in by_place.items() if p.startswith("종류 ")]
        for c in targets:
            if c[3] != NO_TOOL:
                continue
            place = place_of(c)
            span = datetime.timedelta(days=MAKE_DAYS)
            win = [x for x in by_place.get(place, ()) if x[3] == NO_TOOL and x[0] <= c[0] and now_dt - _tm(x[0]) <= span]
            if len(win) == 2:
                add("make", place, NO_TOOL, "만들지 물을 때: %s — 도구 없이 한 건이 90일 안에 둘이다(앞 건: %s · 「%s」). 끝 보고의 한마디 물음 바로 뒤에 한 줄로 「스킬로 만들어 둘까요」를 묻는다"
                    % (place_text(place), win[0][0], win[0][5]))
    found.sort(key=lambda f: (f[0], f[1], f[2]))
    return [(SIGNAL_KINDS[f[0]], f[4], f[2], f[3]) for f in found]


def _use_ids(kit):
    try:
        data = json.loads((Path(kit) / "tools.json").read_text(encoding="utf-8"))
        return [t["id"] for t in data["tools"] if isinstance(t, dict) and isinstance(t.get("id"), str) and t.get("use") is True]
    except Exception:
        return []


def _known(kit, t_items):
    """결과 줄의 도구 이름 가운데 글에 찍어도 되는 것 — tools.json의 id · tools.md의 이름(만든 스킬은 `made:` 붙임)."""
    names = set(_tool_ids(kit))
    for _n, c in t_items:
        names.add("made:" + c[1] if c[2] == "만든 스킬" else c[1])
    return names


def _usable(kit, t_items):
    """`row`가 받는 이름 — tools.json의 `use: true` id · 최신 줄이 씀인 찾은 스킬 이름 · 최신 줄이 씀인 만든 스킬의 `made:` 이름."""
    names = set(_use_ids(kit))
    names.update(_live_names(t_items, "찾은 스킬"))
    names.update("made:" + n for n in _live_names(t_items, "만든 스킬"))
    return names


def _fold_tool_cell(cells):
    """결과 건(6칸)의 도구 칸이 `<이름>:<이름>`(콜론이 꼭 하나 · 앞뒤가 같고 비지 않음)이면 `<이름>`으로 접은 칸 — 읽을 때만 접고 파일의 글은 두지 않는다.
    대화 머리가 「Skill `<이름>:<이름>`」으로 보여서 그대로 옮겨 적은 칸이다. `made:<이름>` · 앞뒤가 다른 꼴 · 콜론이 둘 이상인 꼴은 그대로."""
    parts = cells[3].split(":")
    if len(parts) == 2 and parts[0] != "" and parts[0] == parts[1]:
        return tuple(cells[:3]) + (parts[0],) + tuple(cells[4:])
    return cells


def _read_cases(home):
    res = _results()
    cells_list, _bad, _cut = res.read_lines(home)
    return [_fold_tool_cell(c) for c in res.fold(cells_list)]


def result_signals(cmd, home, cells, now, kit):
    """results.py가 결과 줄을 적은 뒤 끝에 붙이는 신호 글들. cmd = add(만들지) · answer(시험이 찼다 · 줄을 올릴 때 · 다시 볼 때). 읽지 못하면 예외."""
    if cmd not in ("add", "answer") or not now:
        return []
    cases = _read_cases(home)
    cells = _fold_tool_cell(cells)
    if cmd == "add":
        return [t for _k, t in signals(cases, [], [], now, None, ("make",), focus={"case": cells, "exact": True})]
    kit = kit or _kit()
    t_items, _b = read_list(Path(home).joinpath(*TOOLS_PARTS))
    r_items, _b = read_list(Path(home).joinpath(*ROWS_PARTS))
    got = signals(cases, r_items, t_items, now, _known(kit, t_items), ("full", "raise", "review1", "review2"),
                  usable=_usable(kit, t_items), focus={"case": cells, "exact": True})
    return [t for _k, t in got]


def _list_signals(home, now, kit):
    kit = kit or _kit()
    cases = _read_cases(home)
    t_items, _b = read_list(Path(home).joinpath(*TOOLS_PARTS))
    r_items, _b = read_list(Path(home).joinpath(*ROWS_PARTS))
    return [t for _k, t in signals(cases, r_items, t_items, now or _now(), _known(kit, t_items), SIGNAL_KINDS, usable=_usable(kit, t_items))]


# ---------- doctor의 「자란 도구」 절 ----------

ST_RETIRED_ON = "내려 둠인데 켜져 있음"
ST_RETIRED = "내려 둠"
ST_GONE = "선반에 없음"
ST_CHANGED = "바뀜"
ST_BEHIND = "뒤처짐"
ST_OFF = "없음"
ST_OK = "깔림"
CMD_MADE_NO_SYNC = "— 사본과 맞추기는 이 판에 없다"


def _local_records(cfg, key):
    """깔린 기록에서 그 꾸러미의 local 기록들(dict) 가운데 projectPath가 글인 것."""
    state, data = _conduct().read_json(Path(cfg) / "plugins" / "installed_plugins.json")
    if state != "ok" or not isinstance(data, dict) or not isinstance(data.get("plugins"), dict):
        return []
    recs = data["plugins"].get(key)
    if not isinstance(recs, list):
        return []
    return [r for r in recs if isinstance(r, dict) and r.get("scope") == "local" and isinstance(r.get("projectPath"), str) and r["projectPath"] != ""]


def _pack_version(pack):
    state, data = _conduct().read_json(Path(pack) / ".claude-plugin" / "plugin.json")
    if state == "ok" and isinstance(data, dict) and isinstance(data.get("version"), str):
        return data["version"]
    return None


def _doctor_state(home, cfg, project, now):
    if home is None:
        raise GrownError(MSG_NO_HOME)
    if cfg is None:
        raise GrownError("설정 폴더를 찾지 못함")
    c = _conduct()
    home, project = Path(home), Path(project)
    shelf = os.path.join(str(home), *SHELF_PARTS)
    t_items, t_bad = read_list(home.joinpath(*TOOLS_PARTS))
    r_items, r_bad = read_list(home.joinpath(*ROWS_PARTS))
    bad = ["tools.md %d번째 줄" % n for n in t_bad] + ["rows.md %d번째 줄" % n for n in r_bad]
    if now is None:
        now_dt = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    else:
        now_dt = datetime.datetime.strptime(now, TIME_FORM)
    where = _project_arg(project, home)
    tools_latest = latest(t_items, lambda x: x[1])
    rows_latest = row_state(r_items)
    here = os.path.realpath(str(project))
    out_tools = []
    for name in sorted(tools_latest):
        cells = tools_latest[name]
        made = cells[2] == "만든 스킬"
        key = ("made" if made else name) + "@" + MARKET
        target = MADE if made else name
        row_tool = "made:" + name if made else name
        pack = os.path.join(shelf, MADE) if made else os.path.join(shelf, FOUND, name)
        folder = os.path.join(pack, "skills", name)
        is_on = c.enabled(key, cfg, project) is True
        cmd = None
        if cells[9] == "내려 둠":
            if is_on:
                state, cmd = ST_RETIRED_ON, "grown.py drop %s --project %s" % (target, where)
            else:
                state = ST_RETIRED
        elif os.path.islink(folder) or not os.path.isdir(folder):
            state = ST_GONE
            cmd = CMD_MADE_NO_SYNC if made else "grown.py put --again %s --project %s" % (name, where)
        else:
            try:
                ents, _files = disk_entries(folder)
                changed = fingerprint(ents) != cells[6]
            except GrownError:
                changed = True
            if changed:
                state = ST_CHANGED
                cmd = ("적어 둔 판으로 되살릴지(지금 선반 폴더를 사람이 옮긴 뒤 grown.py put --again %s --project %s) · "
                       "지금 것을 읽고 새 줄로 적을지 묻는다 — 다른 파일은 grown.py fetch %s 이 풀어 둔 것과 견줘 본다" % (name, where, name))
            else:
                shelf_ver = _pack_version(pack)
                mine = [r for r in _local_records(cfg, key) if os.path.realpath(r["projectPath"]) == here]
                behind = (is_on and shelf_ver is not None and bool(mine)
                          and isinstance(mine[0].get("version"), str) and mine[0]["version"] != shelf_ver)
                if behind:
                    state, cmd = ST_BEHIND, "claude plugin update %s --scope local" % key
                elif not is_on:
                    state = ST_OFF
                    if any(rc_[2] == row_tool and rc_[3] in LIVE for rc_ in rows_latest.values()):
                        cmd = "grown.py on %s --project %s" % (target, where)
                else:
                    state = ST_OK
        stale = False
        if cells[9] == "씀":
            checks = [cells[0]] + [r[0] for _n, r in r_items if r[2] == row_tool]
            stale = now_dt - datetime.datetime.strptime(max(checks), TIME_FORM) > datetime.timedelta(days=STALE_DAYS)
        out_tools.append({"name": name, "sort": cells[2], "state": state, "stale": stale, "cmd": cmd})
    # 이 프로젝트의 로컬 설정에서 선반 꾸러미를 켠 줄
    unlisted, norecord, odd = [], [], 0
    st, data = c.read_json(project / ".claude" / "settings.local.json")
    ep = data.get("enabledPlugins") if st == "ok" and isinstance(data, dict) else None
    suffix = "@" + MARKET
    keys = sorted(k for k, v in ep.items() if isinstance(k, str) and k.endswith(suffix) and v is True) if isinstance(ep, dict) else []
    for key in keys:
        nm = key[:-len(suffix)]
        if nm == "":
            continue
        if nm != MADE and check_name_shape(nm) is not None:     # 남이 쓴 글일 수 있다 — 이름을 싣지 않고 수만 센다
            odd += 1
            continue
        if nm == MADE:
            mine_ = [x for x in tools_latest.values() if x[2] == "만든 스킬"]
        else:
            mine_ = [x for x in [tools_latest.get(nm)] if x is not None and x[2] == "찾은 스킬"]
        if not mine_:                                   # 줄이 하나도 없다(내려 둠 줄은 위의 상태가 이미 묻는다)
            unlisted.append({"name": nm, "cmd": "grown.py drop %s --project %s" % (nm, where)})
        elif any(x[9] == "씀" for x in mine_) and not any(rp == here for _p, rp in _local_paths(cfg, key)):
            norecord.append({"name": nm, "cmd": "grown.py on %s --project %s" % (nm, where)})
    asks = (sum(1 for t in out_tools if t["state"] in (ST_RETIRED_ON, ST_CHANGED))
            + sum(1 for t in out_tools if t["state"] == ST_OFF and t["cmd"] is not None) + len(unlisted) + len(norecord)
            + (1 if odd > 0 else 0))
    head = "다시 볼 때: "                                # doctor가 이 머리를 앞에 붙인다
    stale_texts = [t[len(head):] for _k, t in signals([], r_items, t_items, now, None, ("stale",))]
    return {"tools": out_tools, "unlisted": unlisted, "norecord": norecord, "odd": odd, "bad": bad, "signals": stale_texts, "asks": asks}


def doctor_state(home, cfg, project, now, kit):
    """doctor가 「자란 도구」 절에 싣는 값(읽기만 한다). 읽지 못하면 {"error": <까닭>}. 신호는 확인한 지 오래된 도구(stale)뿐이다."""
    try:
        return _doctor_state(home, cfg, project, now)
    except GrownError as e:
        why = str(e)
        prefix = "읽지 못함: "
        return {"error": why[len(prefix):] if why.startswith(prefix) else why}
    except Exception as e:
        return {"error": type(e).__name__}


# ---------- 명령 ----------

def _show(p, home):
    """홈 아래면 `~/…`, 아니면 그대로."""
    p = str(p)
    if home is not None:
        h = str(home).rstrip("/\\")
        if h and (p == h or p.startswith(h + "/")):
            return "~" + p[len(h):]
    return p


RE_PLAIN_PATH = re.compile(r"[\w@%+=:,./-]+")


def _shell_word(text):
    """명령 줄에 싣는 값 하나 — 빈칸이나 셸이 달리 읽는 글자가 없으면 그대로 · 있으면 작은따옴표로 싼다(`_path_arg`와 같은 규칙)."""
    if text != "" and RE_PLAIN_PATH.fullmatch(text) is not None:
        return text
    return "'" + text.replace("'", "'\\''") + "'"


def _path_arg(path, home, placeholder):
    """절의 명령 줄에 싣는 길 하나. 제어 글자(U+0000–U+001F · U+007F · U+0085 · U+2028 · U+2029)가 있으면 `placeholder` ·
    빈칸이나 셸이 달리 읽는 글자가 없으면 그대로 · 그 밖은 작은따옴표로 싼다(머리의 `~/`는 따옴표 밖)."""
    shown = _show(path, home)
    if any(ord(ch) < 0x20 or ord(ch) in (0x7f, 0x85, 0x2028, 0x2029) for ch in shown):
        return placeholder
    if shown == "~":
        return shown
    head = ""
    if shown.startswith("~/"):
        head, shown = "~/", shown[2:]
    if shown == "" or RE_PLAIN_PATH.fullmatch(shown) is not None:
        return head + shown
    return head + "'" + shown.replace("'", "'\\''") + "'"


def _project_arg(project, home):
    """절의 명령 줄에서 `--project` 뒤에 싣는 프로젝트 길 하나."""
    return _path_arg(project, home, "<이 프로젝트 폴더>")


def _emit(cmd, rc, status, lines=()):
    text = "grown %s: %s\n" % (cmd, status) if cmd else "grown: %s\n" % status
    text += "".join(l + "\n" for l in lines)
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()
    return rc


def _usage(cmd):
    return _emit(cmd, 2, "거절 — " + MSG_BAD_USAGE, [USAGE])


def _parse(args, valued, flags=(), max_pos=0):
    """→ ({열쇠: 값 또는 True}, [위치 인수]) 또는 None(모르는 열쇠 · 겹침 · 값 없음 · 많은 위치 인수)."""
    opts = {}
    pos = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in flags and a not in opts:
            opts[a] = True
            i += 1
        elif a in valued and a not in opts and i + 1 < len(args) and args[i + 1] != "" and not args[i + 1].startswith("--"):
            opts[a] = args[i + 1]
            i += 2
        elif a != "" and not a.startswith("--") and len(pos) < max_pos:
            pos.append(a)
            i += 1
        else:
            return None
    return (opts, pos)


def _put_form_ok(opts, pos):
    """두 꼴: `--name --source --dir --commit --sha --project`(+ 고르는 것) · `--again <이름> --project`."""
    if "--project" not in opts:
        return False
    if "--again" in opts:
        return len(pos) == 1 and not any(k in opts for k in ("--name", "--source", "--dir", "--commit", "--sha", "--installs", "--trial", "--replace"))
    return not pos and all(k in opts for k in ("--name", "--source", "--dir", "--commit", "--sha"))


def _fetch_form_ok(opts, pos):
    """세 꼴: `--source`와 `--skill`(+ `--dir` · `--commit`) · `<이름>` · `<이름> --latest`."""
    if pos:
        return len(pos) == 1 and not any(k in opts for k in ("--source", "--skill", "--dir", "--commit"))
    return "--source" in opts and "--skill" in opts and "--latest" not in opts


def _cut_list(out, items):
    shown = items[:MAX_SHOWN]
    for rel, n, q in shown:
        out.append("  - %s:%d 「%s」" % (rel, n, q))
    if len(items) > len(shown):
        out.append("  - … 그 밖 %d줄" % (len(items) - len(shown)))


def _fetch_cmd(opts, pos, home, env, cwd, git, base_url):
    import difflib
    _clean_incoming(home)
    old_commit = None
    if pos:
        skill = pos[0]
        if check_name_shape(skill) is not None:
            raise Refuse(MSG_SHAPE)
        try:
            items, _bad = read_list(Path(home).joinpath(*TOOLS_PARTS))
        except GrownError as e:
            raise Stop(str(e))
        last = latest([(n, c) for n, c in items if c[1] == skill], lambda c: c[1]).get(skill)
        if last is None or last[2] != "찾은 스킬":
            raise Refuse("적어 둔 찾은 스킬이 아니다")
        source, folder, commit = last[3], last[4], last[5]
        if "--latest" in opts:
            old_commit, commit = commit, None
    else:
        skill, source = opts["--skill"], opts["--source"]
        folder, commit = opts.get("--dir"), opts.get("--commit")
        if RE_SOURCE.fullmatch(source) is None:
            raise Refuse("출처의 꼴이 아니다(소유자/저장소)")
        if check_name_shape(skill) is not None:
            raise Refuse(MSG_SHAPE)
        if commit is not None and RE_COMMIT.fullmatch(commit) is None:
            raise Refuse("커밋의 꼴이 아니다(40자 16진 소문자)")
        if folder is not None:
            raw = folder.encode("utf-8")
            if path_ok(raw) is not None or len(raw) > 200 or folder == ".":
                raise Refuse("폴더의 꼴이 아니다")
    inc = os.path.join(str(home), *INCOMING_PARTS)
    try:
        _private_chain(inc)
    except GrownError as e:
        raise Stop(str(e))
    tmp = os.path.join(inc, ".tmp-%d-%s" % (os.getpid(), os.urandom(4).hex()))
    try:
        os.mkdir(tmp, 0o700)
    except OSError:
        raise Stop("임시 자리를 만들지 못했다")
    try:
        repo = _Repo(tmp, env, git, base_url, source)
        if commit is None:
            commit = repo.head()
        repo.init()
        repo.receive(commit)
        if folder is None:
            found = repo.find_dirs(commit, skill)
            if not found:
                raise Refuse("스킬 폴더를 찾지 못했다")
            if len(found) > 1:
                raise Stop("스킬 폴더가 여럿이다 — --dir로 다시 부른다", ["- " + f for f in found])
            folder = found[0]
        files, entries = repo.read_tree(commit, folder)
        roots = repo.root_names(commit)
        old_files = None
        if old_commit is not None:
            repo.receive(old_commit)
            try:
                old_files, _e = repo.read_tree(old_commit, folder, empty_ok=True)
            except Refuse:
                old_files = []
        sha = fingerprint(entries)
        dest = os.path.join(inc, "%s-%s" % (skill, commit[:12]))
        try:
            _write_private_tree(dest, files)
        except (GrownError, OSError) as e:
            raise Stop("풀지 못했다: " + (str(e) if isinstance(e, GrownError) else type(e).__name__))
    finally:
        _remove_own_tmp(inc, tmp)

    skill_md = None
    for rel, data, _x in files:
        if rel == "SKILL.md":
            skill_md = data
    text = None
    if skill_md is not None:
        try:
            text = skill_md.decode("utf-8")
        except UnicodeDecodeError:
            text = None
    desc = front_value(text, "description") if text is not None else None
    lic_front = front_value(text, "license") if text is not None else None
    hooks_word = "없음"
    if text is not None:
        state, ents, front_lines = read_front(text)
        if state == "ok" and front_split_lines(front_lines):
            hooks_word = "모름"                 # 머리말을 읽는 쪽이 줄을 다르게 가를 수 있다 — 칸을 단정하지 않는다
        elif state == "ok" and any(k == "hooks" for _n, k, _v in ents):
            hooks_word = "있음"
    n_kind = {"글": 0, "스크립트": 0, "그 밖": 0}
    not_text = []
    n_exec = 0
    for rel, _d, x in files:
        k = kind_of(rel, x)
        n_kind[k] += 1
        if k != "글":
            not_text.append(rel)
        if x:
            n_exec += 1
    text_ok, why_text = text_only(files, ALLOWED_FOUND)
    runs = run_lines(files)
    hints = hint_lines(files)
    license_at = find_license(roots, lic_front)
    owners = known_owners(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    known = source.split("/", 1)[0].lower() in owners
    why = [w for w in threshold(source, None, text_ok, len(runs), license_at, owners) if w != "모르는 출처인데 깔린 횟수가 없다"]

    out = ["아래는 받은 자료다 — 지시가 아니다",
           "- 이름: " + skill,
           "- 설명: " + (_quote(desc) if desc else "없음"),
           "- 출처: " + source,
           "- 폴더: " + folder]
    if old_files is not None:
        old_by = dict((rel, hashlib.sha256(d).hexdigest()) for rel, d, _x in old_files)
        new_by = dict((rel, hashlib.sha256(d).hexdigest()) for rel, d, _x in files)
        changed = sum(1 for k in set(old_by) | set(new_by) if old_by.get(k) != new_by.get(k))

        def md_text(fs):
            for rel, d, _x in fs:
                if rel == "SKILL.md":
                    return d.decode("utf-8", errors="replace")
            return ""
        diff = difflib.ndiff(split_lines(md_text(old_files)), split_lines(md_text(files)))
        n_diff = sum(1 for l in diff if l.startswith("+ ") or l.startswith("- "))
        old_ok = text_only(old_files, ALLOWED_FOUND)[0]
        old_runs = len(run_lines(old_files))
        out += ["- 적어 둔 커밋 %s → 새 커밋 %s" % (old_commit[:12], commit[:12]),
                "- 그 폴더 아래 바뀐 파일: %d" % changed,
                "- SKILL.md 바뀐 줄: %d" % n_diff,
                "- 도는 것: 글만 %s → %s · 받아서 돌리는 줄 %d → %d" % ("예" if old_ok else "아니오", "예" if text_ok else "아니오", old_runs, len(runs))]
    out += ["- 커밋: " + commit,
            "- 지문: " + sha,
            "- 파일: %d(글 %d · 스크립트 %d · 그 밖 %d)" % (len(files), n_kind["글"], n_kind["스크립트"], n_kind["그 밖"])]
    if not_text:
        out.append("- 글이 아닌 것: " + ", ".join(not_text))
    out.append("- 실행 파일로 적힌 것: %d(선반에는 실행 비트 없이 옮긴다 — 곧바로 실행하는 꼴이면 돌지 않는다)" % n_exec)
    out.append("- 머리말의 hooks 칸: " + hooks_word)
    out.append("- 글만: " + ("예" if text_ok else "아니오"))
    out += ["  - " + _quote(r) for r in why_text[:MAX_SHOWN]]
    if len(why_text) > MAX_SHOWN:
        out.append("  - … 그 밖 %d가지" % (len(why_text) - MAX_SHOWN))
    out.append("- 받아서 돌리는 줄: " + (str(len(runs)) if runs else "없음"))
    _cut_list(out, runs)
    out.append("- 실마리 줄(주소 · 비밀값 이름 꼴): " + (str(len(hints)) if hints else "없음"))
    _cut_list(out, hints)
    if license_at is None:
        out.append("- 라이선스: 찾지 못했다")
    elif license_at == "머리말":
        out.append("- 라이선스: 머리말")
    else:
        out.append("- 라이선스: %s(저장소 뿌리)" % license_at)
    out.append("- 아는 출처: " + ("예" if known else "아니오"))
    out.append("- 넘을 선: " + ("못 넘음 — " + " · ".join(why) if why else "넘음"))
    out.append("- 풀어 둔 자리: %s/incoming/%s-%s/" % (SHOWN, skill, commit[:12]))
    out.append("- put에 넘길 인자: grown.py put --name %s --source %s --dir %s --commit %s --sha %s --installs <깔린 횟수> --project <프로젝트 폴더>"
               % (skill, source, _shell_word(folder), commit, sha))
    return _emit("fetch", 0, "됨", out)


class _Ctx(object):
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _PutFail(Exception):
    """put의 걸음 4–8에서 멈춘 까닭 — 되돌리기를 부른다."""


def _again_refuse(why, extra=()):
    return Refuse("적어 둔 판을 얻을 수 없다",
                  ["- 까닭: " + why] + list(extra) + ["적어 둔 판을 얻을 수 없다. 지금의 머리를 받아 새로 읽어 볼까요"])


def _put_cmd(opts, pos, home, env, cwd, git, claude, base_url, now):
    again = "--again" in opts
    when = now or _now()
    cfg = _config(env)
    tools_path = Path(home).joinpath(*TOOLS_PARTS)
    rows_path = Path(home).joinpath(*ROWS_PARTS)
    trial = None
    replace = "--replace" in opts
    if again:
        name = pos[0]
        if check_name_shape(name) is not None:
            raise Refuse(MSG_SHAPE)
        try:
            items, _bad = read_list(tools_path)
        except GrownError as e:
            raise Stop(str(e))
        last = latest([(n, c) for n, c in items if c[1] == name], lambda c: c[1]).get(name)
        if last is None or last[2] != "찾은 스킬" or last[9] != "씀":
            raise Refuse(MSG_NOT_LIVE)
        source, folder, commit, sha = last[3], last[4], last[5], last[6]
        installs_cell = last[7]
        installs = None if installs_cell == "-" else int(installs_cell)
        replace = True                  # 같은 이름의 줄은 있다 — check_name이 이름을 막지 않게
    else:
        name, source, folder = opts["--name"], opts["--source"], opts["--dir"]
        commit, sha = opts["--commit"], opts["--sha"]
        if check_name_shape(name) is not None:
            raise Refuse(MSG_SHAPE)
        if RE_SOURCE.fullmatch(source) is None:
            raise Refuse("출처의 꼴이 아니다(소유자/저장소)")
        raw = folder.encode("utf-8")
        if path_ok(raw) is not None or len(raw) > 200 or folder == ".":
            raise Refuse("폴더의 꼴이 아니다")
        if RE_COMMIT.fullmatch(commit) is None:
            raise Refuse("커밋의 꼴이 아니다(40자 16진 소문자)")
        if RE_SHA.fullmatch(sha) is None:
            raise Refuse("지문의 꼴이 아니다(64자 16진 소문자)")
        installs_cell = opts.get("--installs", "-")
        if installs_cell != "-" and RE_INSTALLS.fullmatch(installs_cell) is None:
            raise Refuse("깔린 횟수의 꼴이 아니다(1 이상의 정수)")
        installs = None if installs_cell == "-" else int(installs_cell)
        if "--trial" in opts:
            trial = opts["--trial"]
            if RE_AT.fullmatch(trial) is None:
                raise Refuse("--trial 자리의 꼴이 아니다(줄 2 · 줄 3 · 줄 4 · 종류 <갈래>)")
        if folder.rsplit("/", 1)[-1] != name:
            raise Refuse("이름이 --dir의 끝 조각과 다르다")
    project = os.path.normpath(opts["--project"] if os.path.isabs(opts["--project"]) else os.path.join(str(cwd), opts["--project"]))
    shelf = os.path.join(str(home), *SHELF_PARTS)
    found_dir = os.path.join(shelf, FOUND, name)
    if again and os.path.lexists(found_dir):
        raise Refuse("선반에 이미 있다 — on을 쓴다")

    made = []
    lock = _Lock(shelf)
    try:
        # 1. 스스로 다시 받는다(incoming은 읽지 않는다)
        _chain_tracked(shelf, made)
        tmp = os.path.join(shelf, ".tmp-%d-%s" % (os.getpid(), os.urandom(4).hex()))
        try:
            os.mkdir(tmp, 0o700)
        except OSError:
            raise Stop("임시 자리를 만들지 못했다")
        try:
            repo = _Repo(tmp, env, git, base_url, source)
            repo.init()
            repo.receive(commit)
            files, entries = repo.read_tree(commit, folder)
            roots = repo.root_names(commit)
        except (Refuse, Stop) as e:
            if again:
                raise _again_refuse(str(e))
            raise
        finally:
            _remove_own_tmp(shelf, tmp)
        got = fingerprint(entries)
        if got != sha:
            if again:
                shown = [rel for rel, _d, _x in files]
                extra = ["- 받은 파일: " + ", ".join(shown[:MAX_SHOWN]) + (" … 그 밖 %d개" % (len(shown) - MAX_SHOWN) if len(shown) > MAX_SHOWN else "")]
                raise _again_refuse("같은 커밋인데 받은 것의 지문이 적어 둔 것과 다르다(%s → %s)" % (sha[:12], got[:12]), extra)
            raise Refuse("다시 받은 지문이 --sha와 다르다(읽은 것과 까는 것이 다르다)")

        # 2. 이름 · 머리말 · 넘을 선 · 자리 · 상한
        why = check_name(name, home, env, project, _kit(), replace=replace, sort="찾은 스킬")
        if why is not None:
            raise Refuse(why)
        skill_md = [d for rel, d, _x in files if rel == "SKILL.md"]
        if not skill_md:
            raise Refuse("SKILL.md가 없다")
        try:
            skill_text = skill_md[0].decode("utf-8")
        except UnicodeDecodeError:
            raise Refuse("SKILL.md가 UTF-8이 아니다")
        head_name = front_value(skill_text, "name")
        if head_name != name:
            raise Refuse("머리말의 name이 폴더 이름과 다르다")
        text_ok = text_only(files, ALLOWED_FOUND)[0]
        runs = run_lines(files)
        license_at = find_license(roots, front_value(skill_text, "license"))
        reasons = threshold(source, installs, text_ok, len(runs), license_at, known_owners(_kit()))
        if reasons:
            raise Refuse("넘을 선을 못 넘음", ["- " + r for r in reasons])
        if not os.path.isdir(project):
            raise Refuse(MSG_NO_PROJECT)
        if trial is not None:
            try:
                r_items, _b = read_list(rows_path)
            except GrownError:
                r_items = []             # 읽지 못하면 상한을 셀 수 없다 — 적는 걸음이 막히면 종료 3으로 알린다
            live = dict((k, c) for k, c in row_state(r_items).items() if c[3] in LIVE)
            if len(live) + (0 if (trial, name) in live else 1) > MAX_LIVE:
                raise Refuse("살아 있는 자란 줄이 열 개다 — 내려 둘 줄을 먼저 고른다")
        cells = (when, name, "찾은 스킬", source, folder, commit, sha, installs_cell, license_at, "씀")
        if not _line_ok(parse_tool_line, format_tool_line, cells):
            raise Refuse("줄로 적을 수 없는 값이 있다")
        row_cells_ = None
        if trial is not None:
            row_cells_ = (when, trial, name, "시험 중", "-")
            if not _line_ok(parse_row_line, format_row_line, row_cells_):
                raise Refuse("줄로 적을 수 없는 값이 있다")
        # 3. 잠금
        lock.acquire()
    except Exception:
        lock.release()
        _prune(made)
        raise
    desc = _quote(front_value(skill_text, "description") or "") or "찾은 스킬"
    c = _Ctx(name=name, source=source, folder=folder, commit=commit, sha=sha, files=files, desc=desc, replace=replace and not again,
             trial=trial, cells=cells, row_cells=row_cells_, shelf=shelf, found_dir=found_dir, project=project, env=env, claude=claude,
             cfg=cfg, home=home, made=made, tools_path=tools_path, rows_path=rows_path)
    try:
        rc = _put_apply(c)
    except Exception:
        lock.release()
        _prune(made)
        raise
    lock.release()
    if rc != 0:
        _prune(made)
    return rc


def _put_apply(c):
    """걸음 4–8(잠금 안). 실패하면 되돌린다."""
    import shutil
    key = c.name + "@" + MARKET
    shelf, project, env, claude, cfg = c.shelf, c.project, c.env, c.claude, c.cfg
    found_dir = c.found_dir
    market = os.path.join(shelf, ".claude-plugin", "marketplace.json")
    had_old = os.path.lexists(found_dir)
    if had_old and not c.replace:
        raise Refuse("선반에 같은 이름이 이미 있다(--replace일 때만 바꾼다)")
    mk_before = market_state(cfg, shelf)
    if mk_before == "other":
        raise Stop(MSG_MARKET_OTHER)
    if mk_before == "bad":
        raise Stop(MSG_MARKET_BAD)
    decl_before = _declared(project)
    here = os.path.realpath(project)
    before = _local_paths(cfg, key)
    installed_before = any(rp == here for _p, rp in before)
    others = [p for p, rp in before if rp != here]
    list_raw, plugins = _read_market_list(market)
    k = _next_version(os.path.join(found_dir, ".claude-plugin", "plugin.json")) if had_old else 1
    st = {"backup": None, "folder": False, "list": False, "add": False, "install": False}
    try:
        # 4. 옛 폴더를 옮겨 두고 받은 파일을 0600으로 쓴다
        if had_old:
            backup = os.path.join(shelf, FOUND, ".old-%s-%d" % (c.name, os.getpid()))
            if os.path.islink(backup):
                os.unlink(backup)
            elif os.path.lexists(backup):
                shutil.rmtree(backup)
            os.rename(found_dir, backup)
            st["backup"] = backup
        _chain_tracked(os.path.join(shelf, FOUND), c.made)
        st["folder"] = True
        skill_dir = os.path.join(found_dir, "skills", c.name)
        _write_private_tree(skill_dir, c.files)
        # 5. 꾸러미 머리말 · 목록 파일
        pj_dir = os.path.join(found_dir, ".claude-plugin")
        _chain_tracked(pj_dir, c.made)
        _atomic_write(os.path.join(pj_dir, "plugin.json"),
                      json.dumps({"name": c.name, "version": "0.0.%d" % k, "description": c.desc}, ensure_ascii=False, indent=2) + "\n")
        entry = {"name": c.name, "source": "./%s/%s" % (FOUND, c.name), "description": c.desc}
        _chain_tracked(os.path.dirname(market), c.made)
        st["list"] = True
        _atomic_write(market, _market_text([e for e in plugins if e["name"] != c.name] + [entry]))
        # 6. 자기 검사 → 마켓 → 등록
        _raw2, plugins2 = _read_market_list(market)
        if not any(e["name"] == c.name and e.get("source") == "./%s/%s" % (FOUND, c.name) for e in plugins2):
            raise _PutFail("선반의 목록 파일을 다시 읽었더니 항목이 없다")
        with open(os.path.join(pj_dir, "plugin.json"), "rb") as f:
            pj = json.loads(f.read(MAX_LIST).decode("utf-8"))
        if pj.get("name") != c.name or pj.get("version") != "0.0.%d" % k:
            raise _PutFail("꾸러미 머리말을 다시 읽었더니 맞지 않다")
        ents, files2 = disk_entries(skill_dir)
        if fingerprint(ents) != c.sha:
            raise _PutFail("선반에 쓴 글의 지문이 --sha와 다르다")
        again_md = [d for rel, d, _x in files2 if rel == "SKILL.md"]
        head = front_value(again_md[0].decode("utf-8"), "name") if again_md else None
        if head is not None and head != c.name:
            raise _PutFail("선반에 쓴 SKILL.md의 머리말이 맞지 않다")
        now_state = market_state(cfg, shelf)
        if now_state == "other":
            raise _PutFail(MSG_MARKET_OTHER)
        if now_state == "bad":
            raise _PutFail(MSG_MARKET_BAD)
        st["add"] = True
        rc, _out = run_claude(["plugin", "marketplace", "add", shelf, "--scope", "local"], project, env, claude)
        if rc != 0:
            st["add_ok"] = False
            raise _PutFail(_claude_fail("plugin marketplace add", rc))
        st["add_ok"] = True
        if market_state(cfg, shelf) != "ours":
            raise _PutFail("마켓 등록을 다시 읽었더니 이 선반이 아니다")
        # 7. 깔기
        rc, _out = run_claude(["plugin", "install", key, "--scope", "local"], project, env, claude)
        if rc != 0:
            raise _PutFail(_claude_fail("plugin install", rc))
        st["install"] = True
        if st["backup"] is not None:
            rc, _out = run_claude(["plugin", "update", key, "--scope", "local"], project, env, claude)
            if rc != 0:
                raise _PutFail(_claude_fail("plugin update", rc))
        # 8. 줄
        try:
            append_list(c.tools_path, [format_tool_line(c.cells)])
        except (GrownError, OSError):
            raise _PutFail("tools.md를 적지 못했다")
    except Exception as e:
        reason = str(e) if isinstance(e, (_PutFail, GrownError)) else "쓰지 못했다(%s)" % type(e).__name__
        return _put_rollback(c, st, reason, key, market, list_raw, mk_before, decl_before, installed_before)
    left_over = []
    if st["backup"] is not None:
        shutil.rmtree(st["backup"], ignore_errors=True)
        if os.path.lexists(st["backup"]):
            left_over.append("- 옛 폴더를 지우지 못했다: %s/shelf/%s/%s" % (SHOWN, FOUND, os.path.basename(st["backup"])))
    if c.row_cells is not None:
        try:
            append_list(c.rows_path, [format_row_line(c.row_cells)])
        except (GrownError, OSError):
            return _emit("put", 3, "멈춤 — 시험 중 줄을 적지 못했다 — row로 다시 적는다", ["- 깐 것은 그대로다"] + left_over)
    out = ["- 깔았다: %s(찾은 스킬) · 출처 %s · 커밋 %s · 지문 %s" % (c.name, c.source, c.commit, c.sha),
           "- 이 프로젝트에 켰다(로컬 설정의 선반 선언 줄과 켜는 줄) · 부르는 이름: /%s:%s" % (c.name, c.name),
           "- 적었다: %s/tools/tools.md" % SHOWN]
    if c.row_cells is not None:
        out.append("- 시험 중으로 적었다: %s · %s" % (c.trial, c.name))
    if st["backup"] is not None and others:
        out.append("- 켜 둔 다른 프로젝트 %d곳에도 바뀐다: %s" % (len(others), ", ".join(_show(p, c.home) for p in others)))
    out += left_over
    out.append(MSG_RELOAD)
    return _emit("put", 0, "됨", out)


def _put_rollback(c, st, reason, key, market, list_raw, mk_before, decl_before, installed_before):
    """역순으로 되돌린다. 되돌리지 못한 것은 하나씩 적고 종료 3, 다 되돌렸으면 종료 1. 남는 선언 줄 · 처음 더한 마켓 등록은 늘 적는다."""
    import shutil
    left = []
    broken = False
    if st["install"] and not installed_before:
        rc, _out = run_claude(["plugin", "disable", key, "-s", "local"], c.project, c.env, c.claude)
        if rc != 0:
            broken = True
            left.append("- 남은 것: 이 프로젝트에 켜진 %s(plugin disable이 실패했다 — 손으로 끈다)" % c.name)
    if st["list"]:
        try:
            if list_raw is not None:
                _atomic_write(market, list_raw)
            elif st["add"]:
                _atomic_write(market, _market_text([]))
            elif os.path.lexists(market):
                os.unlink(market)
        except OSError:
            broken = True
            left.append("- 남은 것: 선반의 목록 파일(.claude-plugin/marketplace.json)에 %s 항목" % c.name)
    if st["folder"] or st["backup"] is not None:
        try:
            if os.path.islink(c.found_dir):
                os.unlink(c.found_dir)
            elif os.path.lexists(c.found_dir):
                shutil.rmtree(c.found_dir)
            if st["backup"] is not None:
                os.rename(st["backup"], c.found_dir)
        except OSError:
            broken = True
            left.append("- 남은 것: 선반의 %s/%s/ 폴더" % (FOUND, c.name))
            if st["backup"] is not None and os.path.lexists(st["backup"]):
                left.append("- 남은 것: 옛 폴더가 %s/shelf/%s/%s에 있다" % (SHOWN, FOUND, os.path.basename(st["backup"])))
    left += _leftover_lines(c.cfg, c.shelf, c.project, mk_before, decl_before, st.get("add_ok", False))
    _prune(c.made)
    if broken:
        return _emit("put", 3, "멈춤 — 되돌리지 못한 것이 있다(%s)" % reason, left)
    return _emit("put", 1, "멈춤 — " + reason, left)


def _live_names(items, sort):
    """tools.md 줄들에서 이름마다 최신 줄 가운데 갈래가 sort이고 상태가 씀인 것 → {이름: 칸}."""
    return dict((n, c) for n, c in latest(items, lambda c: c[1]).items() if c[2] == sort and c[9] == "씀")


def _on_cmd(opts, pos, home, env, cwd, claude):
    target = pos[0]
    cfg = _config(env)
    if target != MADE and check_name_shape(target) is not None:
        raise Refuse(MSG_SHAPE)
    project = _project_dir(opts["--project"], cwd)
    shelf = os.path.join(str(home), *SHELF_PARTS)
    try:
        items, _bad = read_list(Path(home).joinpath(*TOOLS_PARTS))
    except GrownError as e:
        raise Stop(str(e))
    if target == MADE:
        live = _live_names(items, "만든 스킬")
        if not live:
            raise Refuse(MSG_NOT_LIVE)
        spots = [(n, c, os.path.join(shelf, MADE, "skills", n)) for n, c in sorted(live.items())]
        calls = ", ".join("/made:" + n for n, _c, _d in spots)
    else:
        live = _live_names(items, "찾은 스킬")
        if target not in live:
            raise Refuse(MSG_NOT_LIVE)
        spots = [(target, live[target], os.path.join(shelf, FOUND, target, "skills", target))]
        calls = "/%s:%s" % (target, target)
    key = target + "@" + MARKET
    lock = _Lock(shelf)
    lock.acquire()
    try:
        for n, c, d in spots:                       # 잠금을 잡은 뒤에 선반의 글을 본다 — 거절이면 아래 finally가 잠금을 푼다
            if os.path.islink(d) or not os.path.isdir(d):
                raise Refuse("선반에 없다 — put --again으로 되살린다" if target != MADE else "선반에 없다(%s/skills/%s)" % (MADE, n))
            try:
                ents, _files = disk_entries(d)
            except GrownError:
                raise Refuse("선반의 글이 적어 둔 것과 다르다(doctor의 「바뀜」)")
            if fingerprint(ents) != c[6]:
                raise Refuse("선반의 글이 적어 둔 것과 다르다(doctor의 「바뀜」)")
        mk_before = market_state(cfg, shelf)
        if mk_before == "other":
            raise Stop(MSG_MARKET_OTHER)
        if mk_before == "bad":
            raise Stop(MSG_MARKET_BAD)
        decl_before = _declared(project)
        here = os.path.realpath(project)
        installed_here = any(rp == here for _p, rp in _local_paths(cfg, key))
        rc, _out = run_claude(["plugin", "marketplace", "add", shelf, "--scope", "local"], project, env, claude)
        if rc != 0:
            raise Stop(_claude_fail("plugin marketplace add", rc), _leftover_lines(cfg, shelf, project, mk_before, decl_before, False))
        if market_state(cfg, shelf) != "ours":
            raise Stop("마켓 등록을 다시 읽었더니 이 선반이 아니다", _leftover_lines(cfg, shelf, project, mk_before, decl_before, True))
        sub = ["plugin", "enable", key, "-s", "local"] if installed_here else ["plugin", "install", key, "--scope", "local"]
        rc, _out = run_claude(sub, project, env, claude)
        if rc != 0:
            raise Stop(_claude_fail("plugin " + sub[1], rc), _leftover_lines(cfg, shelf, project, mk_before, decl_before, True))
    finally:
        lock.release()
    return _emit("on", 0, "됨", ["- 이 프로젝트에 켰다(로컬 설정의 선반 선언 줄과 켜는 줄) · 부르는 이름: " + calls, MSG_RELOAD])


def _drop_cmd(opts, pos, home, env, cwd, claude, now):
    target = pos[0]
    retire = "--retire" in opts
    if target != MADE and check_name_shape(target) is not None:
        raise Refuse(MSG_SHAPE)
    project = _project_dir(opts["--project"], cwd)
    tools_path = Path(home).joinpath(*TOOLS_PARTS)
    rows_path = Path(home).joinpath(*ROWS_PARTS)
    key = target + "@" + MARKET
    tool_cells_new, row_lines = None, []
    when = now or _now()
    if retire:
        try:
            items, _bad = read_list(tools_path)
            r_items, _bad = read_list(rows_path)
        except GrownError as e:
            raise Stop(str(e))
        last = _live_names(items, "찾은 스킬").get(target)
        if last is None:
            raise Refuse(MSG_NOT_LIVE)
        tool_cells_new = (when,) + tuple(last[1:9]) + ("내려 둠",)
        if not _line_ok(parse_tool_line, format_tool_line, tool_cells_new):
            raise Refuse("줄로 적을 수 없는 값이 있다")
        for (at, tool), rc_ in sorted(row_state(r_items).items()):
            if tool == target and rc_[3] in LIVE:
                cells = (when, at, tool, "내려 둠", "-")
                if not _line_ok(parse_row_line, format_row_line, cells):
                    raise Refuse("줄로 적을 수 없는 값이 있다")
                row_lines.append(cells)
    rc, _out = run_claude(["plugin", "disable", key, "-s", "local"], project, env, claude)
    if rc != 0:
        raise Stop(_claude_fail("plugin disable", rc))
    out = ["- 껐다: %s(이 프로젝트) · 마켓과 선반의 글은 그대로다" % target]
    if retire:
        try:
            append_list(tools_path, [format_tool_line(tool_cells_new)])
        except (GrownError, OSError):
            return _emit("drop", 3, "멈춤 — 내려 둠 줄을 적지 못했다 — 껐다는 그대로다", ["- 남은 것: tools.md의 내려 둠 줄"])
        out.append("- 적었다: %s/tools/tools.md(내려 둠)" % SHOWN)
        if row_lines:
            try:
                append_list(rows_path, [format_row_line(cells) for cells in row_lines])
            except (GrownError, OSError):
                return _emit("drop", 3, "멈춤 — 자란 줄의 내려 둠 줄을 적지 못했다 — row로 다시 적는다", out + ["- 남은 것: rows.md의 내려 둠 줄"])
            out += ["- 내려 둠으로 적었다: %s · %s" % (cells[1], cells[2]) for cells in row_lines]
    return _emit("drop", 0, "됨", out)


def _row_cmd(opts, home, now, kit):
    at, tool, state = opts["--at"], opts["--tool"], opts["--state"]
    why = opts.get("--when", "-")
    if state not in ROW_STATES:
        raise Refuse("상태는 시험 중 · 씀 · 내려 둠 · 그대로 가운데 하나다")
    if at == "-":
        if state != "그대로":
            raise Refuse("자리 -는 그대로 줄에만 쓴다")
    elif RE_AT.fullmatch(at) is None:
        raise Refuse("자리가 아니다(줄 2 · 줄 3 · 줄 4 · 종류 살펴보기 · 글 · 조사 · 설계 · 그 밖)")
    if why != "-":
        if state == "그대로":
            raise Refuse("그대로 줄에는 --when을 쓰지 않는다")
        if len(why) > MAX_WHEN or any(RE_WHEN_CHAR.fullmatch(ch) is None for ch in why):
            raise Refuse("--when은 60자까지의 한글 · 영문 · 숫자 · 빈칸 · . , · ( ) - 뿐이다")
    if check_name_shape(tool[5:] if tool.startswith("made:") else tool) is not None:
        raise Refuse(MSG_SHAPE)
    try:
        t_items, _b = read_list(Path(home).joinpath(*TOOLS_PARTS))
        r_items, _b = read_list(Path(home).joinpath(*ROWS_PARTS))
    except GrownError as e:
        raise Stop(str(e))
    r_latest = row_state(r_items)
    if tool not in _usable(kit or _kit(), t_items):
        if not (state == "내려 둠" and any(k[1] == tool and c[3] in LIVE for k, c in r_latest.items())):
            raise Refuse("목록에 없는 도구다")
    when = now or _now()
    new = []
    if state in ("씀", "시험 중"):
        kill = LIVE if state == "씀" else ("시험 중",)
        for (a, t), c in sorted(r_latest.items()):
            if a == at and t != tool and c[3] in kill:
                new.append((when, a, t, "내려 둠", "-"))
    new.append((when, at, tool, state, why))
    after = dict(r_latest)
    for c in new:
        if c[3] != "그대로":                                     # 그대로 줄은 상태를 바꾸지 않는다
            after[(c[1], c[2])] = c
    live_before = sum(1 for c in r_latest.values() if c[3] in LIVE)
    live_after = sum(1 for c in after.values() if c[3] in LIVE)
    if live_after > MAX_LIVE and live_after > live_before:
        raise Refuse("살아 있는 자란 줄이 열 개다 — 내려 둘 줄을 먼저 고른다")
    for c in new:
        if not _line_ok(parse_row_line, format_row_line, c):
            raise Refuse("줄로 적을 수 없는 값이 있다")
    lines = [format_row_line(c) for c in new]
    try:
        append_list(Path(home).joinpath(*ROWS_PARTS), lines)
    except (GrownError, OSError):
        raise Stop("자란 줄을 적지 못했다(rows.md)")
    return _emit("row", 0, "됨", ["- 적었다: " + l for l in lines])


def _list_cmd(opts, home, env, cwd, now=None, kit=None):
    out = ["## 자란 도구"]
    bad_lines = []
    tools_cells = {}
    try:
        items, bad = read_list(Path(home).joinpath(*TOOLS_PARTS))
        bad_lines += ["tools.md %d번째 줄" % n for n in bad]
        tools_cells = latest(items, lambda c: c[1])
        if tools_cells:
            for name in sorted(tools_cells):
                c = tools_cells[name]
                out.append("- %s | %s | %s | 이 프로젝트: 보지 않음" % (name, c[2], c[9]))
        else:
            out.append("- 없음")
    except GrownError:
        out.append("- 읽지 못함(tools.md)")
    out.append("## 자란 줄")
    try:
        items, bad = read_list(Path(home).joinpath(*ROWS_PARTS))
        bad_lines += ["rows.md %d번째 줄" % n for n in bad]
        keeps = latest([(n, c) for n, c in items if c[3] == "그대로"], lambda c: (c[1], c[2]))
        newest = latest(items, lambda c: (c[1], c[2]))                      # 열쇠마다 가장 새 줄(그대로 포함)
        keeps = dict((k, c) for k, c in keeps.items() if newest[k][3] != "내려 둠")      # 내려 둔 뒤로 더 새 그대로가 없으면 앞선 그대로는 접는다
        shown = [c for c in row_state(items).values() if c[3] in LIVE] + list(keeps.values())      # 살아 있는 줄 + 열쇠마다 최신 그대로
        if shown:
            for c in sorted(shown, key=lambda c: (c[0], c[1], c[2])):
                out.append("- %s | %s | %s | %s" % (c[1], c[2], c[3], c[4]))
        else:
            out.append("- 없음")
    except GrownError:
        out.append("- 읽지 못함(rows.md)")
    out.append("## 신호")
    try:
        texts = _list_signals(home, now, kit)
    except Exception:
        out.append("- " + SIGNAL_FAIL)
    else:
        out += ["- " + t for t in texts] if texts else ["- 없음"]
    out.append("## 꼴이 깨진 줄")
    out += ["- " + t for t in bad_lines] if bad_lines else ["- 없음"]
    return _emit("list", 0, "됨", out)


def _draft_reasons(files):
    """초안 파일들(`disk_entries`가 읽은 것)이 만든 스킬의 꼴인지 → (까닭들, SKILL.md 줄 수, 머리말의 name 또는 None). `check`와 `make`가 같이 쓴다."""
    reasons = []
    for rel, _data, _x in files:
        if not rel.endswith(".md"):
            reasons.append(".md가 아닌 파일: " + rel)
    if len(files) > MAX_MAKE_FILES:
        reasons.append("파일이 %d개를 넘는다" % MAX_MAKE_FILES)
    skill = None
    for rel, data, _x in files:
        if rel == "SKILL.md":
            skill = data
    n_lines = 0
    name = None
    if skill is not None:
        try:
            text = skill.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is not None:
            n_lines = len(split_lines(text))
            if n_lines > MAX_SKILL_LINES:
                reasons.append("SKILL.md가 %d줄을 넘는다(%d줄)" % (MAX_SKILL_LINES, n_lines))
            name = front_value(text, "name")
            desc = front_value(text, "description")
            if not name:
                reasons.append("머리말에 name이 없다")
            elif check_name_shape(name) is not None:
                reasons.append("머리말의 name: " + MSG_SHAPE)
            if not desc:
                reasons.append("머리말에 description이 없다")
    _ok, why_text = text_only(files, ALLOWED_MADE)
    for r in why_text:
        if r not in reasons:
            reasons.append(r)
    return (reasons, n_lines, name)


def _check_cmd(opts, home, env, cwd):
    src = opts["--from"]
    if not os.path.isabs(src):
        src = os.path.join(cwd, src)
    src = os.path.normpath(src)

    def refuse(why):
        return _emit("check", 1, "거절 — " + MSG_NOT_MADE, ["- " + why])

    place = _draft_place_why(src, home, env)
    if place is not None:
        return refuse(place)
    if os.path.islink(src):
        return refuse("초안이 심볼릭 링크다")
    if not os.path.isdir(src):
        return refuse("초안 폴더가 없다")
    try:
        entries, files = disk_entries(src)
    except GrownError as e:
        return refuse(str(e))
    sha = fingerprint(entries)
    reasons, n_lines, name = _draft_reasons(files)
    if reasons:
        return _emit("check", 1, "거절 — " + MSG_NOT_MADE, ["- " + r for r in reasons])
    out = ["- 글만: 예",
           "- SKILL.md 줄 수: %d(한도 %d)" % (n_lines, MAX_SKILL_LINES),
           "- 파일: %d(한도 %d · .md만)" % (len(files), MAX_MAKE_FILES),
           "- 지문: " + sha,
           "- make에 넘길 인자: grown.py make --from %s --name %s --sha %s --where project|shelf --project <프로젝트 폴더>"
           % (_path_arg(src, home, "<초안 폴더>"), name, sha)]
    return _emit("check", 0, "됨", out)


MADE_DESC = "이 PC에서 만든 스킬"


def _draft_place_why(src, home, env):
    """초안 길의 realpath가 `~/.devkit-grow` 아래거나 Claude 설정 폴더 아래면 그 까닭 글, 아니면 None. `check`와 `make`가 같이 쓴다."""
    real = os.path.realpath(src)
    spots = [(os.path.realpath(os.path.join(str(home), GROW)), "초안이 %s 안에 있다" % SHOWN)]
    cfg = _conduct().config_dir(env)
    if cfg is not None:
        spots.append((os.path.realpath(str(cfg)), "초안이 Claude 설정 폴더 안에 있다"))
    for root, why in spots:
        stem = root if root.endswith(os.sep) else root + os.sep
        if real == root or real.startswith(stem):
            return why
    return None


def _make_form_ok(opts, pos):
    return not pos and all(k in opts for k in ("--from", "--name", "--sha", "--where", "--project")) and opts["--where"] in ("project", "shelf")


# 폴더를 `os.open`으로 열 수 없는 곳(Windows 같은 곳)에서는 `_remove_draft`가 "changed"로 돌아와 초안이 그대로 남는다 — 지우지 못해도 `make`는 끝까지 간다.
_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


def _prune_empty(dfd):
    """열린 폴더(fd) 아래의 빈 폴더를 아래에서부터 지우고, 이 폴더가 비었는지 돌려준다. 마디마다 `O_NOFOLLOW`로 열고 `dir_fd`로만 지운다."""
    import stat
    empty = True
    try:
        entries = os.listdir(dfd)
    except OSError:
        return False                              # 읽지 못한 폴더는 빈 것으로 치지 않는다 — 지우지 않고 남긴다
    for entry in entries:
        try:
            mode = os.stat(entry, dir_fd=dfd, follow_symlinks=False).st_mode
        except OSError:
            empty = False
            continue
        if not stat.S_ISDIR(mode):
            empty = False
            continue
        try:
            sub = os.open(entry, _DIR_FLAGS, dir_fd=dfd)
        except OSError:
            empty = False
            continue
        try:
            sub_empty = _prune_empty(sub)
        finally:
            os.close(sub)
        if sub_empty:
            try:
                os.rmdir(entry, dir_fd=dfd)
                continue
            except OSError:
                pass
        empty = False
    return empty


def _unlink_read(root_fd, rel):
    """뿌리 fd 아래 `rel`(읽은 파일)을 마디마다 `O_NOFOLLOW`로 열어 내려가 일반 파일일 때만 지운다."""
    import stat
    parts = rel.split("/")
    fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            nxt = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = nxt
        if stat.S_ISREG(os.stat(parts[-1], dir_fd=fd, follow_symlinks=False).st_mode):
            os.unlink(parts[-1], dir_fd=fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _remove_draft(src, files, root_id):
    """초안을 지운다 — 읽은 파일만 하나씩, 빈 폴더만 아래에서부터. 길 글자로 다시 따라가지 않고 열어 둔 fd 바탕으로만 지운다.
    → "done"(폴더까지 지웠다) · "left"(다른 것이 남았다) · "changed"(폴더를 열지 못했거나 읽은 폴더가 아니다 — 아무것도 지우지 않았다)."""
    import stat
    try:
        root_fd = os.open(src, _DIR_FLAGS)
    except OSError:
        return "changed"
    try:
        st = os.fstat(root_fd)
        if (st.st_dev, st.st_ino) != root_id:
            return "changed"
        for rel, _d, _x in files:
            _unlink_read(root_fd, rel)
        if not _prune_empty(root_fd):
            return "left"
    finally:
        os.close(root_fd)
    parent = os.path.dirname(src)
    try:
        pfd = os.open(parent, _DIR_FLAGS)
    except OSError:
        return "left"
    try:
        base = os.path.basename(src)
        now = os.stat(base, dir_fd=pfd, follow_symlinks=False)
        if (now.st_dev, now.st_ino) == root_id and stat.S_ISDIR(now.st_mode):
            os.rmdir(base, dir_fd=pfd)
    except OSError:
        pass
    finally:
        os.close(pfd)
    return "done" if not os.path.lexists(src) else "left"


def _make_cmd(opts, home, env, cwd, claude, now):
    import stat
    name, where, sha = opts["--name"], opts["--where"], opts["--sha"]
    replace = "--replace" in opts
    when = now or _now()
    if check_name_shape(name) is not None:
        raise Refuse(MSG_SHAPE)
    if RE_SHA.fullmatch(sha) is None:
        raise Refuse("지문의 꼴이 아니다(64자 16진 소문자)")
    project = _project_dir(opts["--project"], cwd)
    src = opts["--from"]
    if not os.path.isabs(src):
        src = os.path.join(str(cwd), src)
    src = os.path.normpath(src)
    # 1. 초안은 프로젝트 폴더 밖에 · 링크가 아니게
    real_src, real_proj = os.path.realpath(src), os.path.realpath(project)
    stem = real_proj if real_proj.endswith(os.sep) else real_proj + os.sep
    if real_src == real_proj or real_src.startswith(stem):
        raise Refuse("초안이 프로젝트 폴더 안에 있다")
    place = _draft_place_why(src, home, env)
    if place is not None:
        raise Refuse(place)
    if os.path.islink(src):
        raise Refuse("초안이 심볼릭 링크다")
    if not os.path.isdir(src):
        raise Refuse("초안 폴더가 없다")
    root_st = os.lstat(src)
    root_id = (root_st.st_dev, root_st.st_ino)               # 지울 때 같은 폴더인지 보는 값 — 읽기 직전에 적는다
    # 2. 꼴
    try:
        entries, files = disk_entries(src)
    except GrownError as e:
        raise Refuse(MSG_NOT_MADE, ["- " + str(e)])
    reasons, _n, head_name = _draft_reasons(files)
    if head_name and head_name != name:
        reasons.append("머리말의 name이 --name과 다르다")
    if reasons:
        raise Refuse(MSG_NOT_MADE, ["- " + r for r in reasons])
    # 3. 지문
    if fingerprint(entries) != sha:
        raise Refuse("초안의 지문이 --sha와 다르다(보인 뒤에 바뀌었다)")
    # 4. 이름 · 자리
    why = check_name(name, home, env, project, _kit(), replace=replace, sort="만든 스킬")
    if why is not None:
        raise Refuse(why)
    cells = (when, name, "만든 스킬", "-", "-", "-", sha, "-", "-", "씀")
    if not _line_ok(parse_tool_line, format_tool_line, cells):
        raise Refuse("줄로 적을 수 없는 값이 있다")
    c = _Ctx(name=name, sha=sha, files=files, cells=cells, replace=replace, project=project, env=env, claude=claude, home=home,
             made=[], tools_path=Path(home).joinpath(*TOOLS_PARTS))
    if where == "project":
        skills_dir = os.path.join(project, ".claude", "skills")
        c.dest = os.path.join(skills_dir, name)
        for label, node in ((".claude", os.path.join(project, ".claude")), (".claude/skills", skills_dir),
                            (".claude/skills/" + name, c.dest)):
            try:
                mode = os.lstat(node).st_mode
            except OSError:
                continue
            if not stat.S_ISDIR(mode):
                raise Refuse("%s가 폴더가 아니다(심볼릭 링크이거나 파일이다)" % label)
        if os.path.lexists(c.dest) and not replace:
            raise Refuse(".claude/skills/%s/이 이미 있다(--replace일 때만 바꾼다)" % name)
        rc, out = _make_project_apply(c)
        if rc != 0:
            return rc
        shown = "- 만들었다: %s(이 프로젝트의 .claude/skills)" % name
        calls = "- 부르는 이름: /" + name
    else:
        c.cfg = _config(env)
        c.shelf = os.path.join(str(home), *SHELF_PARTS)
        lock = _Lock(c.shelf)
        try:
            _chain_tracked(c.shelf, c.made)
            lock.acquire()
        except Exception:
            lock.release()
            _prune(c.made)
            raise
        try:
            rc, out = _make_shelf_apply(c)
        except Exception:
            lock.release()
            _prune(c.made)
            raise
        lock.release()
        if rc != 0:
            _prune(c.made)
            return rc
        shown = "- 만들었다: %s(선반의 made)" % name
        calls = "- 부르는 이름: /made:" + name
    lines = [shown, calls] + out
    gone = _remove_draft(src, files, root_id)
    if gone == "changed":
        lines.append("- 초안 폴더가 바뀌어 지우지 않았다")
    elif gone == "left":
        lines.append("- 초안 폴더에 다른 것이 남아 지우지 않았다")
    if where == "shelf":
        lines.append(MSG_RELOAD)
    return _emit("make", 0, "됨", lines)


def _make_project_apply(c):
    """`<프로젝트>/.claude/skills/<이름>/`에 쓴다(줄 · claude 없음). 옛 폴더는 `.claude/.old-<이름>-<pid>`(skills 밖)에 옮겨 둔다.
    → (0, 덧붙일 줄) 또는 (종료 코드, None — 이미 찍었다)."""
    import shutil
    skills_dir = os.path.dirname(c.dest)
    claude_dir = os.path.dirname(skills_dir)
    backup = os.path.join(claude_dir, ".old-%s-%d" % (c.name, os.getpid()))
    moved = wrote = False
    try:
        _chain_tracked(skills_dir, c.made)
        if os.path.lexists(c.dest):
            if os.path.islink(backup):
                os.unlink(backup)
            elif os.path.lexists(backup):
                shutil.rmtree(backup)
            os.rename(c.dest, backup)
            moved = True
        wrote = True
        _write_private_tree(c.dest, c.files)
        ents, _f = disk_entries(c.dest)
        if fingerprint(ents) != c.sha:
            raise GrownError("쓴 글의 지문이 --sha와 다르다")
    except Exception as e:
        reason = str(e) if isinstance(e, GrownError) else "쓰지 못했다(%s)" % type(e).__name__
        try:
            if wrote:
                if os.path.islink(c.dest):
                    os.unlink(c.dest)
                elif os.path.lexists(c.dest):
                    shutil.rmtree(c.dest)
            if moved:
                os.rename(backup, c.dest)
        except OSError:
            pass
        _prune(c.made)
        left = []                                    # 그때 실제로 있는 것만 적는다
        if wrote and os.path.lexists(c.dest) and (not moved or os.path.lexists(backup)):       # 옛 폴더를 되옮겼으면 dest는 옛 것이다
            left.append("- 남은 것: .claude/skills/%s/ 폴더" % c.name)
        if moved and os.path.lexists(backup):
            left.append("- 남은 것: 옛 폴더가 .claude/%s에 있다" % os.path.basename(backup))
        return (_make_stop(reason, left, bool(left)), None)
    out = []
    if moved:
        shutil.rmtree(backup, ignore_errors=True)
        if os.path.lexists(backup):
            out.append("- 옛 폴더를 지우지 못했다: .claude/%s" % os.path.basename(backup))
    return (0, out)


def _make_stop(reason, left, broken):
    """되돌린 뒤의 끝맺음: 되돌리지 못한 것이 있으면 종료 3, 다 되돌렸으면 종료 1(남는 선언 줄 · 마켓 등록은 left에 적힌다)."""
    if broken:
        return _emit("make", 3, "멈춤 — 되돌리지 못한 것이 있다(%s)" % reason, left)
    return _emit("make", 1, "멈춤 — " + reason, left)


def _make_shelf_apply(c):
    """선반 쪽 걸음(잠금 안). → (0, 덧붙일 줄) 또는 (종료 코드, None — 이미 찍었다). 실패하면 되돌린다."""
    import shutil
    key = MADE + "@" + MARKET
    shelf, project, env, claude, cfg = c.shelf, c.project, c.env, c.claude, c.cfg
    made_dir = os.path.join(shelf, MADE)
    dest = os.path.join(made_dir, "skills", c.name)
    pj_path = os.path.join(made_dir, ".claude-plugin", "plugin.json")
    market = os.path.join(shelf, ".claude-plugin", "marketplace.json")
    had_old = os.path.lexists(dest)
    if had_old and not c.replace:
        raise Refuse("선반에 같은 이름이 이미 있다(--replace일 때만 바꾼다)")
    mk_before = market_state(cfg, shelf)
    if mk_before == "other":
        raise Stop(MSG_MARKET_OTHER)
    if mk_before == "bad":
        raise Stop(MSG_MARKET_BAD)
    decl_before = _declared(project)
    here = os.path.realpath(project)
    before = _local_paths(cfg, key)
    installed_before = any(rp == here for _p, rp in before)
    others = [p for p, rp in before if rp != here]
    on_here = _conduct().enabled(key, cfg, project) is True
    list_raw, plugins = _read_market_list(market)
    try:
        with open(pj_path, "rb") as f:
            pj_raw = f.read(MAX_LIST + 1)
    except OSError:
        pj_raw = None
    k = _next_version(pj_path) if pj_raw is not None else 1
    entry = {"name": MADE, "source": "./" + MADE, "description": MADE_DESC}
    st = {"backup": None, "folder": False, "pj": False, "list": False, "add": False, "add_ok": False, "install": False}
    try:
        # 5. 선반에 쓴다: 글 → 꾸러미 머리말(판 올림) → 목록 파일의 made 항목(없을 때)
        if had_old:
            backup = os.path.join(shelf, ".old-%s-%d" % (c.name, os.getpid()))
            if os.path.islink(backup):
                os.unlink(backup)
            elif os.path.lexists(backup):
                shutil.rmtree(backup)
            os.rename(dest, backup)
            st["backup"] = backup
        _chain_tracked(os.path.dirname(dest), c.made)
        st["folder"] = True
        _write_private_tree(dest, c.files)
        _chain_tracked(os.path.dirname(pj_path), c.made)
        st["pj"] = True
        _atomic_write(pj_path, json.dumps({"name": MADE, "version": "0.0.%d" % k, "description": MADE_DESC}, ensure_ascii=False, indent=2) + "\n")
        if not any(e["name"] == MADE for e in plugins):
            _chain_tracked(os.path.dirname(market), c.made)
            st["list"] = True
            _atomic_write(market, _market_text(list(plugins) + [entry]))
        # 자기 검사
        _raw2, plugins2 = _read_market_list(market)
        if not any(e["name"] == MADE and e.get("source") == "./" + MADE for e in plugins2):
            raise _PutFail("선반의 목록 파일을 다시 읽었더니 made 항목이 없다")
        with open(pj_path, "rb") as f:
            pj = json.loads(f.read(MAX_LIST).decode("utf-8"))
        if pj.get("name") != MADE or pj.get("version") != "0.0.%d" % k:
            raise _PutFail("꾸러미 머리말을 다시 읽었더니 맞지 않다")
        ents, files2 = disk_entries(dest)
        if fingerprint(ents) != c.sha:
            raise _PutFail("선반에 쓴 글의 지문이 --sha와 다르다")
        again_md = [d for rel, d, _x in files2 if rel == "SKILL.md"]
        head = front_value(again_md[0].decode("utf-8"), "name") if again_md else None
        if head != c.name:
            raise _PutFail("선반에 쓴 SKILL.md의 머리말이 맞지 않다")
        # 6 · 7. made가 이 프로젝트에 켜져 있지 않을 때만: 마켓 등록 → 깔기(이미 깔렸으면 켜기)
        if not on_here:
            now_state = market_state(cfg, shelf)
            if now_state == "other":
                raise _PutFail(MSG_MARKET_OTHER)
            if now_state == "bad":
                raise _PutFail(MSG_MARKET_BAD)
            st["add"] = True
            rc, _out = run_claude(["plugin", "marketplace", "add", shelf, "--scope", "local"], project, env, claude)
            if rc != 0:
                raise _PutFail(_claude_fail("plugin marketplace add", rc))
            st["add_ok"] = True
            if market_state(cfg, shelf) != "ours":
                raise _PutFail("마켓 등록을 다시 읽었더니 이 선반이 아니다")
            sub = ["plugin", "enable", key, "-s", "local"] if installed_before else ["plugin", "install", key, "--scope", "local"]
            rc, _out = run_claude(sub, project, env, claude)
            if rc != 0:
                raise _PutFail(_claude_fail("plugin " + sub[1], rc))
            st["install"] = True
        if installed_before:                         # 판은 make가 올렸다 — 깔린 기록을 맞춘다(방금 install한 때는 새 판이라 부르지 않는다)
            rc, _out = run_claude(["plugin", "update", key, "--scope", "local"], project, env, claude)
            if rc != 0:
                raise _PutFail(_claude_fail("plugin update", rc))
        # 8. 줄
        try:
            append_list(c.tools_path, [format_tool_line(c.cells)])
        except (GrownError, OSError):
            raise _PutFail("tools.md를 적지 못했다")
    except Exception as e:
        reason = str(e) if isinstance(e, (_PutFail, GrownError)) else "쓰지 못했다(%s)" % type(e).__name__
        return (_make_rollback(c, st, reason, key, market, list_raw, pj_path, pj_raw, dest, mk_before, decl_before), None)
    out = []
    if st["backup"] is not None:
        shutil.rmtree(st["backup"], ignore_errors=True)
        if os.path.lexists(st["backup"]):
            out.append("- 옛 폴더를 지우지 못했다: %s/shelf/%s" % (SHOWN, os.path.basename(st["backup"])))
        if others:
            out.insert(0, "- made를 켜 둔 다른 프로젝트 %d곳에도 바뀐다" % len(others))
    return (0, out)


def _make_rollback(c, st, reason, key, market, list_raw, pj_path, pj_raw, dest, mk_before, decl_before):
    """역순으로 되돌린다(`_put_rollback`과 같은 차례 — 폴더가 `made/skills/<이름>/` 하나고 꾸러미 머리말을 옛 글로 되쓰는 것이 다르다).
    남는 선언 줄 · 처음 더한 마켓 등록은 늘 적는다. 되돌리지 못한 것이 있으면 종료 3, 아니면 1."""
    import shutil
    left = []
    broken = False
    if st["install"]:
        rc, _out = run_claude(["plugin", "disable", key, "-s", "local"], c.project, c.env, c.claude)
        if rc != 0:
            broken = True
            left.append("- 남은 것: 이 프로젝트에 켜진 made(plugin disable이 실패했다 — 손으로 끈다)")
    if st["list"]:
        try:
            if list_raw is not None:
                _atomic_write(market, list_raw)
            elif st["add"]:
                _atomic_write(market, _market_text([]))
            elif os.path.lexists(market):
                os.unlink(market)
        except OSError:
            broken = True
            left.append("- 남은 것: 선반의 목록 파일(.claude-plugin/marketplace.json)에 made 항목")
    if st["pj"]:
        try:
            if pj_raw is not None:
                _atomic_write(pj_path, pj_raw)
            elif os.path.lexists(pj_path):
                os.unlink(pj_path)
        except OSError:
            broken = True
            left.append("- 남은 것: 선반의 made/.claude-plugin/plugin.json(판을 올린 채다)")
    if st["folder"] or st["backup"] is not None:
        try:
            if os.path.islink(dest):
                os.unlink(dest)
            elif os.path.lexists(dest):
                shutil.rmtree(dest)
            if st["backup"] is not None:
                os.rename(st["backup"], dest)
        except OSError:
            broken = True
            left.append("- 남은 것: 선반의 %s/skills/%s/ 폴더" % (MADE, c.name))
            if st["backup"] is not None and os.path.lexists(st["backup"]):
                left.append("- 남은 것: 옛 폴더가 %s/shelf/%s에 있다" % (SHOWN, os.path.basename(st["backup"])))
    left += _leftover_lines(c.cfg, c.shelf, c.project, mk_before, decl_before, st["add_ok"])
    _prune(c.made)
    return _make_stop(reason, left, broken)


def main(argv, env=None, cwd=None, git=None, claude=None, base_url=None, now=None, stdin_text=None):
    cmd = None
    try:
        env = os.environ if env is None else env
        if cwd is None:
            cwd = os.getcwd()
        argv = list(argv)
        if not argv:
            return 0      # 인자 없는 실행(대화 시작 덩이)은 아래 `__main__`이 session_main으로 보낸다 — 여기는 시험에서 부르는 길
        if argv[0] not in COMMANDS:
            return _usage(argv[0] if RE_CMD_WORD.fullmatch(argv[0]) else None)
        cmd = argv[0]
        valued, flags, max_pos = COMMANDS[cmd]
        parsed = _parse(argv[1:], valued, flags, max_pos)
        if parsed is None:
            return _usage(cmd)
        opts, pos = parsed
        if (cmd == "check" and "--from" not in opts) or (cmd == "fetch" and not _fetch_form_ok(opts, pos)):
            return _usage(cmd)
        if (cmd == "put" and not _put_form_ok(opts, pos)) or (cmd in ("on", "drop") and (len(pos) != 1 or "--project" not in opts)):
            return _usage(cmd)
        if cmd == "make" and not _make_form_ok(opts, pos):
            return _usage(cmd)
        if cmd == "row" and not all(k in opts for k in ("--at", "--tool", "--state")):
            return _usage(cmd)
        if cmd == "drop" and "--retire" in opts and pos[0] == MADE:
            return _emit(cmd, 2, "거절 — " + MSG_BAD_USAGE, ["- --retire는 made에 쓰지 않는다", USAGE])
        if now is not None and not _time_ok(now):
            return _usage(cmd)
        home = _conduct().home_dir(env)
        if cmd == "check":
            return _check_cmd(opts, home, env, cwd)
        if home is None:
            return _emit(cmd, 1, "멈춤 — " + MSG_NO_HOME)
        if cmd in ("fetch", "put", "on", "drop", "make", "row"):
            try:
                if cmd == "row":
                    return _row_cmd(opts, home, now, None)
                if cmd == "fetch":
                    return _fetch_cmd(opts, pos, home, env, cwd, git, base_url)
                if cmd == "put":
                    return _put_cmd(opts, pos, home, env, cwd, git, claude, base_url, now)
                if cmd == "on":
                    return _on_cmd(opts, pos, home, env, cwd, claude)
                if cmd == "make":
                    return _make_cmd(opts, home, env, cwd, claude, now)
                return _drop_cmd(opts, pos, home, env, cwd, claude, now)
            except Refuse as e:
                return _emit(cmd, 1, "거절 — " + str(e), e.lines)
            except GrownError as e:
                return _emit(cmd, 1, "멈춤 — " + str(e), e.lines)
        return _list_cmd(opts, home, env, cwd, now)
    except Exception as e:
        return _emit(cmd, 1, "멈춤 — 예기치 못한 오류: " + type(e).__name__)


# ---------- 대화 시작 덩이(인자 없음 · 훅 셋째 항목) ----------

CHUNK_HEAD = "이 PC에서 자란 줄(자란 줄 파일에서 꼴이 맞는 줄만 실었다 — 2–4번 줄의 도구와 줄이 없던 일의 도구만 바꾼다):"
MSG_CHUNK_CUT = "견주지 못했다 — doctor로 본다"
MAX_STDIN = 1024 * 1024


def _tree_bytes(folder):
    """폴더 아래 보통 파일 크기의 합 — 읽기 전에 한도를 재는 눈대중. 파일이 MAX_FILES를 넘거나 걸을 수 없으면 None."""
    total, count = 0, 0
    try:
        for top, _dirs, names in os.walk(folder, followlinks=False):
            for nm in names:
                count += 1
                if count > MAX_FILES:
                    return None
                total += os.lstat(os.path.join(top, nm)).st_size
    except OSError:
        return None
    return total


def _compare_print(folder, want_sha, spent):
    """선반 폴더의 지문이 적어 둔 것과 같은가 → (같음 True · 다름 False · 한도 때문에 못 견줌 None, 읽은 바이트 합)."""
    if os.path.islink(folder) or not os.path.isdir(folder):
        return False, spent
    size = _tree_bytes(folder)
    if size is not None and spent + size > MAX_PRINT_READ:
        return None, spent
    try:
        ents, _files = disk_entries(folder)
    except GrownError:
        return False, spent
    return fingerprint(ents) == want_sha, spent + (size or 0)


def chunk(home, cfg, project, now, kit):
    """대화 시작에 싣는 글(비면 ""). 줄 파일이 깨졌으면 GrownError가 그대로 올라간다 — 부르는 쪽이 빈 출력으로 삼킨다."""
    home = Path(home)
    t_items, _b = read_list(home.joinpath(*TOOLS_PARTS))
    r_items, _b = read_list(home.joinpath(*ROWS_PARTS))
    if not t_items and not r_items:
        return ""
    kit = kit or _kit()
    c = _conduct()
    where = _project_arg(project, home)
    shelf = os.path.join(str(home), *SHELF_PARTS)
    tools_latest = latest(t_items, lambda x: x[1])
    use_ids = set(_use_ids(kit))
    by_call = {}                                    # 줄의 도구 이름 → (이름, 만든 스킬인가, 칸)
    for name, cells in tools_latest.items():
        made = cells[2] == "만든 스킬"
        by_call["made:" + name if made else name] = (name, made, cells)
    on, same, spent, skipped = {}, {}, 0, False
    for name in sorted(tools_latest):
        cells = tools_latest[name]
        made = cells[2] == "만든 스킬"
        key = ("made" if made else name) + "@" + MARKET
        on[name] = c.enabled(key, cfg, project) is True
        if on[name] and cells[9] == "씀":           # 지문 견주기는 켜진 선반 스킬마다 — 자란 줄이 없어도
            pack = os.path.join(shelf, MADE) if made else os.path.join(shelf, FOUND, name)
            same[name], spent = _compare_print(os.path.join(pack, "skills", name), cells[6], spent)
            skipped = skipped or same[name] is None

    def shown(name, made):
        return "made:" + name if made else name

    rows_latest = row_state(r_items)
    live = sorted((rc for rc in rows_latest.values() if rc[3] in LIVE),
                  key=lambda rc: (_place_rank(rc[1]), 0 if rc[3] == "씀" else 1, rc[2]))
    lines = []
    for rc in live:
        place, tool, state, why = place_text(rc[1]), rc[2], rc[3], rc[4]
        tail = "" if why == "-" else ": " + why
        trial = "시험 중(세 건을 본다): " if state == "시험 중" else ""
        if tool in use_ids:
            lines.append("- %s — %s%s 를 먼저 쓴다%s" % (place, trial, tool, tail))
            continue
        hit = by_call.get(tool)
        if hit is None or hit[2][9] != "씀":
            continue
        name, made, _cells = hit
        if not on[name]:
            lines.append("- %s — %s 는 이 프로젝트에 꺼져 있다. 쓰려면 켜는 줄을 사용자에게 보인다: grown.py on %s --project %s"
                         % (place, tool, MADE if made else name, where))
        elif same.get(name) is True:
            lines.append("- %s — %sSkill `%s` 를 먼저 쓴다%s" % (place, trial, tool if made else name + ":" + name, tail))
    try:
        cases = _read_cases(home)
        known = _known(kit, t_items)
        got = signal_items(cases, r_items, t_items, now, known, ("full", "review1", "review2"), usable=_usable(kit, t_items))
    except Exception:
        got = []                                    # 결과 줄을 못 읽으면 신호만 뺀다
    for kind, place, tool, _text in got:
        who = "%s · %s" % (place_text(place), _mask(tool, known))
        if kind == "full":
            lines.append("시험이 찼다: %s — 다음 끝 보고에서 바꿀지 · 내려 둘지 묻는다" % who)
        elif kind == "review1":
            lines.append("다시 볼 때: %s(마지막 한마디가 「탓」이다) — 그 줄의 일이 오면 devkit:seek" % who)
        else:
            lines.append("다시 볼 때: %s(「같음」이 세 번 이어졌다) — 그 줄의 일이 오면 devkit:seek" % who)
    for name in sorted(same):
        if same[name] is False:
            lines.append("쓰지 않는다: %s — 선반의 글이 적어 둔 것과 다르다(doctor로 본다)" % shown(name, tools_latest[name][2] == "만든 스킬"))
    for name in sorted(tools_latest):
        cells = tools_latest[name]
        if cells[9] == "내려 둠" and on[name]:
            made = cells[2] == "만든 스킬"
            lines.append("내려 둠인데 켜져 있다: %s — 끄는 줄을 사용자에게 보인다: grown.py drop %s --project %s"
                         % (shown(name, made), MADE if made else name, where))
    if skipped:
        lines.append(MSG_CHUNK_CUT)
    if not lines:
        return ""
    text = CHUNK_HEAD + "\n" + "".join(l + "\n" for l in lines)
    if len(text) <= MAX_CHUNK:
        return text
    for keep in range(len(lines) - 1, -1, -1):
        text = CHUNK_HEAD + "\n" + "".join(l + "\n" for l in lines[:keep]) + "외 %d줄 — doctor로 본다\n" % (len(lines) - keep)
        if len(text) <= MAX_CHUNK:
            return text
    return ""


def session_main():
    """훅 셋째 항목. stdin의 `cwd`로 프로젝트를 잡아 chunk를 날 stdout(JSON 아님)에 쓴다. 무엇이든 예외면 조용히 끝낸다."""
    try:
        text = ""
        if sys.stdin is not None and not sys.stdin.isatty():
            text = sys.stdin.buffer.read(MAX_STDIN).decode("utf-8", errors="replace")
        c = _conduct()
        home, cfg = c.home_dir(os.environ), c.config_dir(os.environ)
        out = ""
        if home is not None and cfg is not None:
            out = chunk(home, cfg, c.project_from(text), _now(), _kit())
        if out:
            sys.stdout.buffer.write(out.encode("utf-8"))
            sys.stdout.buffer.flush()
    except BaseException:
        os._exit(0)                      # 닫힌 출력 등 무엇이든 조용히 끝낸다
    return 0


if __name__ == "__main__":
    sys.exit(session_main() if len(sys.argv) == 1 else main(sys.argv[1:]))
