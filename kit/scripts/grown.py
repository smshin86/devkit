"""devkit grown: 자란 도구(찾아 받은 스킬 · 만든 스킬)의 목록 · 선반 · 신호를 다룬다.

이 판(뼈대)에서 도는 것: 줄의 문법 · 이름 · 폴더 지문 · 「글만」 · `list` · `check`(읽기만).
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

# 이 판에서 도는 명령(나머지는 뒤 판에서 채운다 — 지금은 모르는 명령과 같게 답한다)
VALUED = {"list": ("--project",), "check": ("--from",)}


class GrownError(Exception):
    """까닭 글 하나를 들고 올라가는 오류."""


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
    """끝 `\\n` 없는 줄들을 `os.write` 한 번으로 덧붙인다(O_APPEND · 0600). 파일이 `\\n`으로 끝나지 않으면 앞에 `\\n`."""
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
        os.write(fd, data)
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


# ---------- 신호(이 판에는 자리만) ----------

def signals(cases, rows, tools, now, known, which):
    """→ [(갈래, 글)]. 이 판에서는 아직 비어 있다."""
    return []


# ---------- 명령 ----------

def _show(p, home):
    """홈 아래면 `~/…`, 아니면 그대로."""
    p = str(p)
    if home is not None:
        h = str(home).rstrip("/\\")
        if h and (p == h or p.startswith(h + "/")):
            return "~" + p[len(h):]
    return p


def _emit(cmd, rc, status, lines=()):
    text = "grown %s: %s\n" % (cmd, status) if cmd else "grown: %s\n" % status
    text += "".join(l + "\n" for l in lines)
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()
    return rc


def _usage(cmd):
    return _emit(cmd, 2, "거절 — " + MSG_BAD_USAGE, [USAGE])


def _parse(args, valued):
    """{열쇠: 값} 또는 None(모르는 열쇠 · 겹침 · 값 없음 · 위치 인수)."""
    opts = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a in valued and a not in opts and i + 1 < len(args) and args[i + 1] != "" and not args[i + 1].startswith("--"):
            opts[a] = args[i + 1]
            i += 2
        else:
            return None
    return opts


def _list_cmd(opts, home, env, cwd):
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
        rows = latest(items, lambda c: (c[1], c[2]))
        shown = [c for c in rows.values() if c[3] in LIVE or c[3] == "그대로"]
        if shown:
            for c in sorted(shown, key=lambda c: (c[0], c[1], c[2])):
                out.append("- %s | %s | %s | %s" % (c[1], c[2], c[3], c[4]))
        else:
            out.append("- 없음")
    except GrownError:
        out.append("- 읽지 못함(rows.md)")
    out.append("## 신호")
    out.append("- 없음")
    out.append("## 꼴이 깨진 줄")
    out += ["- " + t for t in bad_lines] if bad_lines else ["- 없음"]
    return _emit("list", 0, "됨", out)


def _check_cmd(opts, home, env, cwd):
    src = opts["--from"]
    if not os.path.isabs(src):
        src = os.path.join(cwd, src)
    src = os.path.normpath(src)

    def refuse(why):
        return _emit("check", 1, "거절 — " + MSG_NOT_MADE, ["- " + why])

    if os.path.islink(src):
        return refuse("초안이 심볼릭 링크다")
    if not os.path.isdir(src):
        return refuse("초안 폴더가 없다")
    try:
        entries, files = disk_entries(src)
    except GrownError as e:
        return refuse(str(e))
    sha = fingerprint(entries)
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
    if reasons:
        return _emit("check", 1, "거절 — " + MSG_NOT_MADE, ["- " + r for r in reasons])
    out = ["- 글만: 예",
           "- SKILL.md 줄 수: %d(한도 %d)" % (n_lines, MAX_SKILL_LINES),
           "- 파일: %d(한도 %d · .md만)" % (len(files), MAX_MAKE_FILES),
           "- 지문: " + sha,
           "- make에 넘길 인자: grown.py make --from %s --name %s --sha %s --where project|shelf --project <프로젝트 폴더>"
           % (_show(src, home), name, sha)]
    return _emit("check", 0, "됨", out)


def main(argv, env=None, cwd=None, git=None, claude=None, base_url=None, now=None, stdin_text=None):
    cmd = None
    try:
        env = os.environ if env is None else env
        if cwd is None:
            cwd = os.getcwd()
        argv = list(argv)
        if not argv:
            return 0      # 대화 시작 덩이(뒤 판)가 올 자리 — 지금은 아무것도 찍지 않는다
        if argv[0] not in VALUED:
            return _usage(argv[0] if RE_CMD_WORD.fullmatch(argv[0]) else None)
        cmd = argv[0]
        opts = _parse(argv[1:], VALUED[cmd])
        if opts is None or (cmd == "check" and "--from" not in opts):
            return _usage(cmd)
        if now is not None and not _time_ok(now):
            return _usage(cmd)
        home = _conduct().home_dir(env)
        if cmd == "check":
            return _check_cmd(opts, home, env, cwd)
        if home is None:
            return _emit(cmd, 1, "멈춤 — " + MSG_NO_HOME)
        return _list_cmd(opts, home, env, cwd)
    except Exception as e:
        return _emit(cmd, 1, "멈춤 — 예기치 못한 오류: " + type(e).__name__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
