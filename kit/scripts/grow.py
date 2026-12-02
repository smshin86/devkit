"""devkit grow: 자라는 목록을 비공개 사본과 맞춘다(견주기 · 훑기 · 승인 표 · 올리기 · 내려받기).

사본은 `~/.devkit-grow/copy.git`(작업 폴더 없는 저장소)이고 줄의 합집합으로 맞춘다. git은 `_run` 하나로만 부른다 —
stdin을 닫고 · 묻기를 끄고 · 망 호출은 20초로 끊고 · stderr 글자는 찍지 않고 낱말로만 가른다.
`conduct` · `results`는 함수 안에서만 들여온다(대화를 열 때 도는 사슬에 실리지 않게). 들여올 때는 아무것도 돌리지 않는다.
파이썬 3.8 · 기본 모듈만.
"""
import sys

sys.dont_write_bytecode = True

import datetime
import hashlib
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

WORDS = ("자격", "쓰기 권한 없음", "못 닿음", "시간 넘김", "그 밖")
ALLOWED_KEYS = ("core.repositoryformatversion", "core.filemode", "core.bare", "core.symlinks", "core.ignorecase",
                "core.precomposeunicode", "core.logallrefupdates", "remote.origin.url")
LIMIT = 1024 * 1024
MAX_UP = 20
ZERO = "0" * 40

RE_TOKEN = re.compile(r"([0-9a-f]{40}):([0-9]+):([0-9a-f]{64})")
RE_BAD_CHARS = re.compile(r"[\s\x00-\x1f\x7f]")
RE_SSH = re.compile(r"ssh://(?:[^@/]+@)?([^/:@]+)(?::[0-9]+)?/(.+)")
RE_SCP = re.compile(r"[A-Za-z0-9._-]+@([A-Za-z0-9.-]+):([^/].*)")
RE_MASK = re.compile("[\x00-\x1f\x7f‎‏‪-‮⁦-⁩  ]")

_SCRUB = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
          "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_DEFAULT_HASH")
RE_OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

_AUTH = ("authentication failed", "could not read username", "could not read password", "terminal prompts disabled",
         "permission denied (publickey", "invalid username or password", "http basic: access denied", "returned error: 401", "returned error: 403")
_WRITE = ("write access", "not allowed to push", "pre-receive hook declined", "protected branch")
_NET = ("could not resolve host", "connection refused", "connection timed out", "network is unreachable", "failed to connect",
        "could not read from remote repository", "host key verification failed", "unable to access")

MSG_NO_ADDR = "사본 주소가 없습니다 — doctor.py grow --copy <주소>"
MSG_LINK = "~/.devkit-grow 자리에 심볼릭 링크가 있어 멈춥니다"
MSG_PROBE = "쓰지 못했습니다 — 샌드박스 안이면 밖에서 돌려야 합니다"
MSG_READABLE = "자격 없이 읽히는 저장소입니다 — 비공개 저장소여야 합니다"
MSG_UNVERIFIED = "비공개인지 확인하지 못했습니다 — 사용자가 직접 확인한 뒤 --unverified를 붙여 다시"
MSG_UNREACH = "닿지 못했습니다(%s) — 터미널에서 그 저장소에 한 번 닿아 자격을 넣어 둔 뒤 다시"
MSG_CONFIG = "copy.git의 설정이 꾸러미가 만든 것과 다릅니다 — ~/.devkit-grow/copy.git 만 지우고 doctor.py grow --copy <주소>를 다시"
MSG_OTHER_ADDR = "이미 다른 사본 주소가 있습니다 — 바꾸려면 사람이 ~/.devkit-grow/copy.git 을 지우고 다시 준다"
MSG_MAKE = "사본 자리를 만들지 못했습니다(%s)"
MSG_NO_MAIN = "사본에 main 가지가 없습니다"
MSG_COMPARE = "사본을 견주지 못했습니다(%s)"
MSG_REWRITTEN = "사본의 기록이 바뀌었습니다 — 누가 강제로 고쳤는지 확인하세요"
MSG_COPY_BIG = "사본의 파일이 너무 큽니다"
MSG_PC_BIG = "남긴 결과 파일이 너무 큽니다"
MSG_PC_READ = "남긴 결과 파일을 읽지 못했습니다(%s)"
MSG_TOKEN_FORM = "--approved 표의 꼴이 다릅니다 — doctor.py grow가 보인 줄을 그대로 쓴다"
MSG_CHANGED = "보인 뒤에 바뀌었습니다"
MSG_READABLE_NOW = "사본이 자격 없이 읽힙니다 — 공개로 바뀌었는지 확인하세요"
MSG_PUSH = "올리지 못했습니다(%s) — doctor.py grow를 다시"
MSG_PUSH_HOW = "~/.devkit-grow/copy.git 만 지우고 --copy를 다시"
MSG_DOWN_FAIL = "내려받지 못했습니다(%s)"
MSG_HELD_HOW = "걸린 줄은 ~/.devkit-grow/results/results.md 에서 그 줄을 손으로 지우거나 고치면 풀린다"
MSG_NO_PROJ = "프로젝트 이름은 지금 폴더 것만 견줬습니다"
MSG_FORM_BAD = "공백이 든 길은 받지 않습니다"
MSG_FORM_DASH = "-로 시작하는 주소는 받지 않습니다"
MSG_FORM_KIND = "받지 않는 꼴의 주소입니다 — https:// · ssh:// · <사용자>@<호스트>:<길> · 이 PC의 절대 길만 받습니다"
MSG_FORM_TOKEN = "주소에 자격을 넣지 않습니다"
MSG_FORM_INSIDE = "devkit 저장소 안의 길은 받지 않습니다"
MSG_FORM_BARE = "작업 폴더 없는 저장소만 받습니다"
MSG_FORM_SELF = "devkit 저장소 자신의 원격은 받지 않습니다 — 사본은 비공개 저장소에"
MSG_SELF_COPY = "사본이 이 저장소 자신으로 보입니다 — ~/.devkit-grow/copy.git 만 지우고 다른 주소로"


def _mods():
    """conduct · results를 함수 안에서 들여온다(제 폴더를 sys.path 맨 앞에 둔 뒤). conduct는 맨 위에서 doctor를 들여온다."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path[:1]:
        sys.path.insert(0, here)
    import conduct
    import results
    return conduct, results


# ---------- 제 git 호출 ----------

def classify(stderr_text, timed_out):
    """git의 stderr를 낱말 하나로 가른다. 글자는 돌려주지 않는다(주소와 홈 길이 섞인다)."""
    if timed_out:
        return "시간 넘김"
    s = (stderr_text or "").lower()
    for p in _AUTH:
        if p in s:
            return "자격"
    if ("permission to " in s and " denied" in s) or any(p in s for p in _WRITE):
        return "쓰기 권한 없음"
    for p in _NET:
        if p in s:
            return "못 닿음"
    return "그 밖"


def _run(args, env, net=False, iso=None, cwd=None, extra=None):
    """git을 부른다. (rc, 표준 출력 bytes, 낱말 또는 None). rc 0이면 낱말은 None. stderr는 돌려주지 않는다."""
    e = dict(os.environ if env is None else env)
    for k in _SCRUB:
        e.pop(k, None)
    e["GIT_TERMINAL_PROMPT"] = "0"
    e["GCM_INTERACTIVE"] = "never"
    run_cwd = cwd
    if iso is not None:
        home, gitconfig = iso
        e["GIT_CONFIG_NOSYSTEM"] = "1"
        e["GIT_CONFIG_GLOBAL"] = str(gitconfig)
        e["HOME"] = str(home)
        e["USERPROFILE"] = str(home)
        for k in ("XDG_CONFIG_HOME", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"):
            e.pop(k, None)
        e["GIT_CEILING_DIRECTORIES"] = os.path.realpath(os.path.dirname(str(home)))   # 홈이 git 저장소여도 위로 올라가 읽지 않게
        run_cwd = str(home)
    if extra:
        # 부르는 쪽이 얹는 값은 걷어 낸 열쇠를 되살리지 못한다 — 다만 GIT_INDEX_FILE은 올리기가 일부러 얹는 것이라 그대로 먹는다
        e.update((k, v) for k, v in extra.items() if k not in _SCRUB or k == "GIT_INDEX_FILE")
    if args and str(args[0]).startswith("--git-dir="):
        # copy.git을 겨누는 호출(G(home)) — copy.git/commondir 파일이 설정을 다른 폴더에서 읽게 하지 못하도록 extra 뒤에 못 박는다
        e["GIT_COMMON_DIR"] = os.path.abspath(str(args[0])[len("--git-dir="):])
    try:
        p = subprocess.run(["git"] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=e, cwd=None if run_cwd is None else str(run_cwd), timeout=20 if net else 60)
    except subprocess.TimeoutExpired:
        return (124, b"", classify("", True))
    except OSError:
        return (127, b"", "그 밖")
    out = p.stdout if isinstance(p.stdout, bytes) else b""
    if p.returncode == 0:
        return (0, out, None)
    err = p.stderr.decode("utf-8", errors="replace") if isinstance(p.stderr, bytes) else ""
    return (p.returncode, out, classify(err, False))


# ---------- 주소 ----------

def _is_local(addr):
    return os.path.isabs(addr) and not addr.startswith("//")


def https_form(addr):
    """https 꼴 주소. https · ssh:// · <사용자>@<호스트>:<길>은 https://<호스트>/<길> · 이 PC의 길이나 그 밖은 None."""
    if addr.startswith("https://"):
        return addr
    m = RE_SSH.fullmatch(addr)
    if m is not None:
        return "https://%s/%s" % (m.group(1), m.group(2))
    m = RE_SCP.fullmatch(addr)
    if m is not None:
        return "https://%s/%s" % (m.group(1), m.group(2))
    return None


def norm(addr):
    """견줌 꼴. 네트워크 주소는 <호스트>/<길>을 소문자로 · 호스트 앞의 `<이름>@` · `www.` · 기본 포트 `:443` · 겹친 `/`를 접고 끝 `/` → `.git` → `/` 차례로 뗀 것 · 이 PC의 길은 realpath."""
    hf = https_form(addr)
    if hf is None:
        return os.path.realpath(addr) if _is_local(addr) else addr
    s = hf[len("https://"):].lower()
    host, _sl, path = s.partition("/")
    host = host.rpartition("@")[2]                      # 호스트 앞의 <이름>@
    if host.endswith(":443"):
        host = host[:-4]
    if host.startswith("www."):
        host = host[4:]
    s = host + "/" + "/".join(x for x in path.split("/") if x)
    if s.endswith("/"):
        s = s[:-1]
    if s.endswith(".git"):
        s = s[:-4]
    if s.endswith("/"):
        s = s[:-1]
    return s


def shown(addr):
    """화면에 찍는 주소 — <호스트>/…/<끝 이름> · 이 PC의 길이면 끝 이름만."""
    hf = https_form(addr)
    if hf is None:
        return addr.rstrip("/").rsplit("/", 1)[-1] or addr
    rest = hf[len("https://"):]
    host = rest.split("/", 1)[0]
    last = rest.rstrip("/").rsplit("/", 1)[-1]
    return "%s/…/%s" % (host, last)


def devkit_root():
    """이 스크립트가 든 devkit 저장소의 맨 위(realpath). git이 못 알려 주면 두 칸 위."""
    try:
        here = Path(__file__).resolve().parents[2]
    except IndexError:
        here = Path(__file__).resolve().parent
    rc, out, _w = _run(["rev-parse", "--show-toplevel"], None, cwd=str(here))
    if rc == 0:
        txt = out.decode("utf-8", errors="replace").strip()
        if txt:
            return Path(os.path.realpath(txt))
    return Path(os.path.realpath(str(here)))


def _form_error(addr):
    """받는 꼴만 본다(차례 1–5). 오류 글 또는 None."""
    if RE_BAD_CHARS.search(addr) is not None:
        return MSG_FORM_BAD
    if addr.startswith("-"):
        return MSG_FORM_DASH
    if addr.startswith("http://") or addr.startswith("git://"):
        return MSG_FORM_KIND
    if "?" in addr or "#" in addr:
        return MSG_FORM_TOKEN
    if addr.startswith("https://") and "@" in addr:
        return MSG_FORM_TOKEN
    if addr.startswith("ssh://"):
        auth = addr[len("ssh://"):].split("/", 1)[0]
        if "@" in auth and ":" in auth.split("@", 1)[0]:
            return MSG_FORM_TOKEN
    if addr.startswith("https://"):
        rest = addr[len("https://"):]
        if "/" not in rest or rest.split("/", 1)[0] == "" or rest.split("/", 1)[1] == "":
            return MSG_FORM_KIND
        return None
    if RE_SSH.fullmatch(addr) is not None or RE_SCP.fullmatch(addr) is not None or _is_local(addr):
        return None
    return MSG_FORM_KIND


def _is_bare_repo(path):
    if os.path.lexists(os.path.join(path, ".git")):
        return False
    return (os.path.isfile(os.path.join(path, "HEAD")) and os.path.isdir(os.path.join(path, "objects"))
            and os.path.isdir(os.path.join(path, "refs")))


def check_address(addr, root, env):
    """받을 수 있는 주소인가. 오류 글 또는 None. 앞의 것이 먼저 걸린다."""
    err = _form_error(addr)
    if err is not None:
        return err
    local = _is_local(addr)
    if local:
        rp = os.path.realpath(addr)
        rr = os.path.realpath(str(root))
        if rp == rr or rp.startswith(rr.rstrip(os.sep) + os.sep):
            return MSG_FORM_INSIDE
        if not _is_bare_repo(rp):
            return MSG_FORM_BARE
    rc, out, _w = _run(["-C", str(root), "config", "--get-regexp", r"^remote\..*\.url$"], env)
    if rc == 0:
        me = norm(addr)
        for line in out.decode("utf-8", errors="replace").splitlines():
            parts = line.split(" ", 1)
            if len(parts) == 2 and norm(parts[1].strip()) == me:
                return MSG_FORM_SELF
    return None


# ---------- 자리 · 비공개 확인 · 사본 만들기 · 설정 검사 ----------

def base(home):
    return Path(home) / ".devkit-grow"


def copy_dir(home):
    return base(home) / "copy.git"


def G(home):
    """copy.git을 겨누는 git 호출의 앞머리. 훅은 늘 빈 폴더(no-hooks)로 돌린다."""
    cd = copy_dir(home)
    return ["--git-dir=" + str(cd), "-c", "core.hooksPath=" + str(cd / "no-hooks")]


def _mkdir_private(p):
    if os.path.lexists(str(p)):
        return
    try:
        os.mkdir(str(p), 0o700)
    except FileExistsError:
        pass


def _make_iso(home):
    """떨어진 환경(빈 홈 · 빈 설정 파일)을 ~/.devkit-grow 아래 새 이름으로 만든다. (그 폴더, (빈 홈, 빈 설정 파일))."""
    b = base(home)
    os.makedirs(str(b), mode=0o700, exist_ok=True)
    top = b / ("tmp-iso-" + os.urandom(6).hex())
    os.mkdir(str(top), 0o700)
    h = top / "h"
    os.mkdir(str(h), 0o700)
    gc = top / "gitconfig"
    with open(str(gc), "wb"):
        pass
    return top, (h, gc)


def _drop(top):
    if top is not None:
        shutil.rmtree(str(top), ignore_errors=True)


def private_check(addr, home, env):
    """자격 없이 읽히나 — 떨어진 환경에서 ls-remote 한 번. '읽힘' · '자격' · '그 밖'."""
    hf = https_form(addr)
    if hf is None:
        return "그 밖"
    top = None
    try:
        try:
            top, iso = _make_iso(home)
        except OSError:
            return "그 밖"
        rc, _out, word = _run(["-c", "core.askPass=", "-c", "credential.helper=", "ls-remote", "--", hf], env, net=True, iso=iso)
        if rc == 0:
            return "읽힘"
        return "자격" if word == "자격" else "그 밖"
    finally:
        _drop(top)


def _copy_url(home, env):
    rc, out, _w = _run(["config", "--file", str(copy_dir(home) / "config"), "--get", "remote.origin.url"], env)
    if rc != 0:
        return None
    txt = out.decode("utf-8", errors="replace").strip()
    return txt or None


def place_ok(home):
    """copy.git의 자리 꼴 — copy.git · no-hooks · objects · refs가 링크 아닌 폴더 · no-hooks가 빔 · config가 링크 아닌 보통 파일 · commondir · objects/info/alternates 없음.
    git을 부르지 않고 파일 시스템만 본다(copy.git을 겨누는 첫 git 호출 앞에서 쓴다)."""
    cd = copy_dir(home)
    nh = cd / "no-hooks"
    cfg = cd / "config"
    try:
        for d in (cd, nh, cd / "objects", cd / "refs"):
            if os.path.islink(str(d)) or not os.path.isdir(str(d)):
                return False
        if os.listdir(str(nh)):
            return False
        if os.path.islink(str(cfg)) or not os.path.isfile(str(cfg)):
            return False
        return not os.path.lexists(str(cd / "commondir")) and not os.path.lexists(str(cd / "objects" / "info" / "alternates"))
    except OSError:
        return False


def config_ok(home, env, root):
    """자리 꼴이 맞고 copy.git/config의 키가 허용 목록 안이며 remote.origin.url이 한 번뿐이고 받는 꼴을 다시 통과하나."""
    if not place_ok(home):
        return False
    cfg = copy_dir(home) / "config"
    rc, out, _w = _run(["config", "--file", str(cfg), "--name-only", "--list"], env)
    if rc != 0:
        return False
    keys = [k.strip() for k in out.decode("utf-8", errors="replace").splitlines() if k.strip()]
    for k in keys:
        if k not in ALLOWED_KEYS:
            return False
    if keys.count("remote.origin.url") != 1:
        return False
    url = _copy_url(home, env)
    return url is not None and check_address(url, root, env) is None


def make_copy(addr, home, env):
    """copy.git을 옆자리에서 다 갖춘 뒤 이름을 바꿔 놓는다. 오류 글 또는 None."""
    b = base(home)
    cd = copy_dir(home)
    try:
        for name in os.listdir(str(b)):
            if name.startswith("copy.git.tmp-"):
                p = b / name
                if os.path.islink(str(p)) or not os.path.isdir(str(p)):
                    os.unlink(str(p))
                else:
                    shutil.rmtree(str(p), ignore_errors=True)
    except OSError as e:
        return MSG_MAKE % type(e).__name__
    t = b / ("copy.git.tmp-" + os.urandom(6).hex())
    top = None
    try:
        try:
            top, iso = _make_iso(home)
            os.mkdir(str(t), 0o700)
            os.mkdir(str(t / "no-hooks"), 0o700)
            os.mkdir(str(t / ".tmpl"), 0o700)
        except OSError as e:
            return MSG_MAKE % type(e).__name__
        rc, _o, word = _run(["init", "-q", "--bare", "--template=" + str(t / ".tmpl"), str(t)], env, iso=iso)
        if rc != 0:
            shutil.rmtree(str(t), ignore_errors=True)
            return MSG_MAKE % (word or "그 밖")
        shutil.rmtree(str(t / ".tmpl"), ignore_errors=True)
        rc, _o, word = _run(["--git-dir=" + str(t), "config", "remote.origin.url", addr], env, iso=iso)
        if rc != 0:
            shutil.rmtree(str(t), ignore_errors=True)
            return MSG_MAKE % (word or "그 밖")
        try:
            os.rename(str(t), str(cd))
        except OSError as e:
            shutil.rmtree(str(t), ignore_errors=True)
            return MSG_MAKE % type(e).__name__
        return None
    finally:
        _drop(top)
        if os.path.isdir(str(t)) and not os.path.isdir(str(cd)):
            shutil.rmtree(str(t), ignore_errors=True)


# ---------- 훑기 · 견주기 ----------

def _tail(p):
    parts = [x for x in re.split(r"[\\/]", p) if x]
    return parts[-1] if parts else ""


def scan_names(home, project, cfg):
    """(이름 목록, 프로젝트 기록이 있었나). 홈의 끝 이름 · project의 끝 이름과 그 폴더가 든 저장소 맨 위 폴더의 끝 이름 · devkit이 켜진 기록의 projectPath 끝 이름들."""
    conduct, _results = _mods()
    names = []
    had = False
    if home is not None:
        names.append(Path(home).name)
    if project:
        names.append(_tail(str(project)))
        top = conduct.git_top(project)                      # 하위 폴더에서 쳐도 저장소 맨 위 폴더의 이름을 놓치지 않게
        if top is not None:
            names.append(_tail(str(top)))
    if cfg is not None:
        state, data = conduct.read_json(Path(cfg) / "plugins" / "installed_plugins.json")
        if state == "ok" and isinstance(data, dict):
            plugins = data.get("plugins")
            recs = plugins.get("devkit@devkit") if isinstance(plugins, dict) else None
            if isinstance(recs, list):
                for rec in recs:
                    pp = rec.get("projectPath") if isinstance(rec, dict) else None
                    if isinstance(pp, str):
                        had = True
                        names.append(_tail(pp))
    out = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out, had


def token(commit, n, up):
    return "%s:%d:%s" % (commit, n, hashlib.sha256("\n".join(up).encode("utf-8")).hexdigest())


def _mask(text):
    return RE_MASK.sub("?", text)[:200]


def compare(pc_lines, copy_text, names):
    """PC 줄 목록과 사본 글을 견준다. up · held · down · copy_bad."""
    _conduct, results = _mods()
    copy_set = set()
    copy_cells = []
    copy_bad = 0
    for line in results.split_lines(copy_text):
        if line == "" or line == "\r":
            continue
        cells = results.parse_line(line)
        if cells is None:
            copy_bad += 1
        else:
            copy_cells.append(results.format_line(cells))
            copy_set.add(results.format_line(cells))
    pc_set = set()
    up = []
    held = []
    for line in pc_lines:
        if line == "" or line == "\r":
            continue
        cells = results.parse_line(line)
        if cells is None:
            held.append((_mask(line), "꼴이 다름"))
            continue
        f = results.format_line(cells)
        if f in pc_set:
            continue
        pc_set.add(f)
        if f in copy_set:
            continue
        if results.name_hit(f, names):
            held.append((f, "이름이 들어 있음"))
        else:
            up.append(f)
    down = []
    seen = set()
    for f in copy_cells:
        if f in pc_set or f in seen:
            continue
        seen.add(f)
        down.append(f)
    return {"up": up, "held": held, "down": down, "copy_bad": copy_bad}


# ---------- 맞추기 ----------

def _held_block(held, head):
    out = [head]
    out.extend("%s — %s" % (l, w) for (l, w) in held)
    out.append(MSG_HELD_HOW)
    return out


def _body(copy_shown, ups, extra, held, down_n, copy_bad, no_proj):
    out = ["사본: " + copy_shown]
    if ups:
        out.append("올릴 줄 %d개(사본에 없는 줄 — 전문):" % len(ups))
        out.extend(ups)
        if extra > 0:
            out.append("나머지 %d줄은 다음에" % extra)
    if held:
        out.extend(_held_block(held, "걸린 줄 %d개(올리지 않음):" % len(held)))
    out.append("내려올 줄: %d줄" % down_n)
    if copy_bad > 0:
        out.append("사본 쪽의 꼴이 다른 줄 %d개는 내려받지 않음" % copy_bad)
    if no_proj:
        out.append(MSG_NO_PROJ)
    return out


def _read_pc(home):
    """(바이트, 오류 글). 파일이 없으면 (b"", None)."""
    conduct, results = _mods()
    try:
        f = conduct.open_regular(results.place(home))
    except (FileNotFoundError, NotADirectoryError):
        return b"", None
    except OSError as e:
        return b"", MSG_PC_READ % type(e).__name__
    with f:
        raw = f.read(LIMIT + 1)
    if len(raw) > LIMIT:
        return b"", MSG_PC_BIG
    return raw, None


def _upload(home, env, commit, copy_raw, ups):
    """사본에 ups를 덧붙인 커밋 하나를 지어 올린다. 되면 None · 아니면 낱말 또는 오류 이름."""
    cd = copy_dir(home)
    gg = G(home)
    rnd = os.urandom(6).hex()
    tmp_md = cd / ("tmp-%s.md" % rnd)
    tmp_idx = cd / ("tmp-index-%s" % rnd)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + " +0000"
    who = {"GIT_AUTHOR_NAME": "devkit", "GIT_COMMITTER_NAME": "devkit", "GIT_AUTHOR_EMAIL": "devkit@localhost",
           "GIT_COMMITTER_EMAIL": "devkit@localhost", "GIT_AUTHOR_DATE": now, "GIT_COMMITTER_DATE": now}
    idx = {"GIT_INDEX_FILE": str(tmp_idx)}
    try:
        data = copy_raw
        if data and not data.endswith(b"\n"):
            data += b"\n"
        data += "".join(l + "\n" for l in ups).encode("utf-8")
        try:
            with open(str(tmp_md), "wb") as f:
                f.write(data)
        except OSError as e:
            return type(e).__name__
        rc, out, w = _run(gg + ["hash-object", "-w", "--no-filters", str(tmp_md)], env)
        if rc != 0:
            return w or "그 밖"
        blob = out.decode("utf-8", errors="replace").strip()
        if commit != ZERO:
            rc, _o, w = _run(gg + ["read-tree", commit], env, extra=idx)
            if rc != 0:
                return w or "그 밖"
        rc, _o, w = _run(gg + ["update-index", "--add", "--cacheinfo", "100644,%s,results/results.md" % blob], env, extra=idx)
        if rc != 0:
            return w or "그 밖"
        rc, out, w = _run(gg + ["write-tree"], env, extra=idx)
        if rc != 0:
            return w or "그 밖"
        tree = out.decode("utf-8", errors="replace").strip()
        args = gg + ["commit-tree", "--no-gpg-sign", tree]
        if commit != ZERO:
            args += ["-p", commit]
        args += ["-m", "남긴 결과 %d줄" % len(ups)]
        rc, out, w = _run(args, env, extra=who)
        if rc != 0:
            return w or "그 밖"
        new = out.decode("utf-8", errors="replace").strip()
        push = ["push"]
        url = _copy_url(home, env)
        if url is not None and _is_local(url):
            # 이 PC의 길이면 git이 그 저장소에서 receive-pack을 따로 띄워 -c 값이 닿지 않는다 — 그 저장소의 훅이 돌지 않게 받는 쪽 명령에 직접 준다
            push.append("--receive-pack=git -c core.hooksPath=%s receive-pack" % shlex.quote(str(cd / "no-hooks")))
        rc, _o, w = _run(gg + push + ["origin", "%s:refs/heads/main" % new], env, net=True)
        if rc != 0:
            return w or "그 밖"
        rc, _o, w = _run(gg + ["update-ref", "refs/remotes/origin/main", new], env)
        if rc != 0:
            return w or "그 밖"
        return None
    finally:
        for p in (tmp_md, tmp_idx):
            try:
                os.unlink(str(p))
            except OSError:
                pass


def _fetch(home, env, root=None):
    """(상태, 값). 상태 'ok' 값 (old, new) · 'err' 값 (rc, 글). new가 None이면 빈 사본.
    root(devkit 저장소)가 git 저장소이고 받은 커밋이 그 객체에 있거나 그 저장소의 뿌리 커밋이 받은 사본에 있으면 err(두 방향)."""
    gg = G(home)
    rc, out, _w = _run(gg + ["rev-parse", "--verify", "-q", "refs/remotes/origin/main^{commit}"], env)
    old = out.decode("utf-8", errors="replace").strip() if rc == 0 and out.strip() else None
    rc, out, w = _run(gg + ["ls-remote", "--heads", "origin"], env, net=True)
    if rc != 0:
        return "err", (1, MSG_UNREACH % (w or "그 밖"))
    heads = [l.split("\t", 1)[-1].strip() for l in out.decode("utf-8", errors="replace").splitlines() if l.strip()]
    if not heads:
        return "ok", (old, None)
    if "refs/heads/main" not in heads:
        return "err", (1, MSG_NO_MAIN)
    rc, _o, w = _run(gg + ["fetch", "--no-tags", "origin", "+refs/heads/main:refs/devkit/incoming"], env, net=True)
    if rc != 0:
        return "err", (1, MSG_UNREACH % (w or "그 밖"))
    rc, out, w = _run(gg + ["rev-parse", "--verify", "-q", "refs/devkit/incoming^{commit}"], env)
    new = out.decode("utf-8", errors="replace").strip()
    if rc != 0 or not new:
        return "err", (1, MSG_COMPARE % (w or "그 밖"))
    if root is not None and os.path.lexists(os.path.join(str(root), ".git")):
        rc, _o, _w = _run(["-C", str(root), "cat-file", "-e", new + "^{commit}"], env)
        if rc == 0:
            return "err", (1, MSG_SELF_COPY)
        # 반대 방향 — devkit의 복제가 원격보다 뒤처졌으면 위 확인이 지나가므로, devkit의 뿌리 커밋이 받은 사본에 있는지도 본다
        rc, out, _w = _run(["-C", str(root), "rev-list", "--max-parents=0", "HEAD"], env)
        if rc == 0:
            for r in out.decode("utf-8", errors="replace").split():
                if RE_OID.fullmatch(r) is None:
                    continue
                rc, _o, _w = _run(gg + ["cat-file", "-e", r + "^{commit}"], env)
                if rc == 0:
                    return "err", (1, MSG_SELF_COPY)
    return "ok", (old, new)


def _read_copy(home, env, new):
    """(원본 바이트, 오류(rc, 글) 또는 None). new가 None이면 빈 사본."""
    if new is None:
        return b"", None
    gg = G(home)
    rc, out, w = _run(gg + ["ls-tree", "-z", new, "--", "results/results.md"], env)
    if rc != 0:
        return b"", (1, MSG_COMPARE % (w or "그 밖"))
    ent = out.split(b"\0", 1)[0].decode("utf-8", errors="replace")
    if ent == "":
        return b"", None
    meta = ent.split("\t", 1)[0].split(" ")
    if len(meta) != 3 or meta[1] != "blob" or meta[0] not in ("100644", "100755"):
        return b"", (1, MSG_COMPARE % "그 밖")
    blob = meta[2]
    rc, out, w = _run(gg + ["cat-file", "-s", blob], env)
    if rc != 0:
        return b"", (1, MSG_COMPARE % (w or "그 밖"))
    try:
        size = int(out.decode("ascii", errors="replace").strip())
    except ValueError:
        return b"", (1, MSG_COMPARE % "그 밖")
    if size > LIMIT:
        return b"", (1, MSG_COPY_BIG)
    rc, out, w = _run(gg + ["cat-file", "blob", blob], env)
    if rc != 0:
        return b"", (1, MSG_COMPARE % (w or "그 밖"))
    return out, None


def run(home, cfg, project, copy=None, unverified=False, approved=None, env=None):
    """사본과 맞춘다. (끝남 값, 글). 0 했거나 할 것 없음 · 1 멈춤 · 2 승인 필요."""
    _conduct, results = _mods()
    if home is None:
        return (1, results.MSG_NO_HOME)
    e = dict(os.environ if env is None else env)
    m_tok = None
    if approved is not None:
        m_tok = RE_TOKEN.fullmatch(approved)
        if m_tok is None:
            return (1, MSG_TOKEN_FORM)
    b = base(home)
    cd = copy_dir(home)
    # 1 주소
    if copy is None and not os.path.lexists(str(cd)):
        return (1, MSG_NO_ADDR)
    # 2 링크
    if os.path.islink(str(b)) or os.path.islink(str(cd)):
        return (1, MSG_LINK)
    # 3 쓰기 시험
    try:
        if not os.path.lexists(str(b)):
            os.mkdir(str(b), 0o700)
        probe = os.path.join(str(b), "tmp-probe-" + os.urandom(6).hex())
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        os.unlink(probe)
    except OSError:
        return (1, MSG_PROBE)
    root = devkit_root()
    cfg_ok = None
    # 4 주소 받기
    if copy is not None:
        err = check_address(copy, root, e)
        if err is not None:
            return (1, err)
        if os.path.lexists(str(cd)):
            cfg_ok = config_ok(home, e, root)
            if cfg_ok:
                cur = _copy_url(home, e)
                if cur is not None and norm(cur) != norm(copy):
                    return (1, MSG_OTHER_ADDR)
        else:
            pc = private_check(copy, home, e)
            if pc == "읽힘":
                return (1, MSG_READABLE)
            if pc != "자격" and not unverified:
                return (2, MSG_UNVERIFIED)
            rc, _o, w = _run(["ls-remote", "--", copy], e, net=True)
            if rc != 0:
                return (1, MSG_UNREACH % (w or "그 밖"))
            err = make_copy(copy, home, e)
            if err is not None:
                return (1, err)
            _mkdir_private(b / "results")
            cfg_ok = None
    # 5 설정 검사
    if cfg_ok is None:
        cfg_ok = config_ok(home, e, root)
    if not cfg_ok:
        return (1, MSG_CONFIG)
    url = _copy_url(home, e)
    # 6 받기
    st, val = _fetch(home, e, root)
    if st == "err":
        return val
    old, new = val
    # 7 기록이 바뀜
    rewritten = False
    if old is not None:
        if new is None:
            rewritten = True
        else:
            rc, _o, w = _run(G(home) + ["merge-base", "--is-ancestor", old, new], e)
            if rc == 1:
                rewritten = True
            elif rc != 0:
                return (1, MSG_COMPARE % (w or "그 밖"))
    if not rewritten and new is not None and new != old:
        rc, _o, w = _run(G(home) + ["update-ref", "refs/remotes/origin/main", new], e)
        if rc != 0:
            return (1, MSG_COMPARE % (w or "그 밖"))
    # 8 사본 글
    copy_raw, cerr = _read_copy(home, e, new)
    if cerr is not None:
        return cerr
    copy_text = copy_raw.decode("utf-8", errors="replace")
    # 9 PC 글
    pc_raw, perr = _read_pc(home)
    if perr is not None:
        return (1, perr)
    pc_lines = results.split_lines(pc_raw.decode("utf-8", errors="replace"))
    # 10 견주기
    names, had = scan_names(home, project if project else os.getcwd(), cfg)
    c = compare(pc_lines, copy_text, names)
    up_all = c["up"]
    ups = up_all[:MAX_UP]
    extra = len(up_all) - len(ups)
    held = c["held"]
    down = c["down"]
    no_proj = (bool(up_all) or bool(held)) and not had
    commit0 = new if new is not None else ZERO
    cshown = shown(url) if url else ""
    prefix = []
    if rewritten:
        body = _body(cshown, ups, extra, held, len(down), c["copy_bad"], no_proj)
        body.append(MSG_REWRITTEN)
        return (2, "\n".join(body))
    # 승인
    if m_tok is not None:
        n = int(m_tok.group(2))
        ok = False
        c_n = None
        if n <= len(pc_lines):
            c_n = compare(pc_lines[:n], copy_text, names)
            ups_n = c_n["up"][:MAX_UP]
            ok = bool(ups_n) and token(commit0, n, ups_n) == approved
        if ok:
            if private_check(url, home, e) == "읽힘":
                return (1, MSG_READABLE_NOW)
            word = _upload(home, e, commit0, copy_raw, ups_n)
            if word is not None:
                return (1, (MSG_PUSH % word) + "\n" + MSG_PUSH_HOW)
            out = ["올렸습니다: %d줄" % len(ups_n)]
            rest = len(c_n["up"]) - len(ups_n)
            if down:
                aerr = results.append_lines(home, down)
                if aerr is not None:
                    out.append(MSG_DOWN_FAIL % aerr[0])
                    if aerr[1]:
                        out.append(aerr[1])
                    return (1, "\n".join(out))
                out.append("내려받았습니다: %d줄" % len(down))
            if held:
                out.extend(_held_block(held, "걸린 줄 %d개(올리지 않음):" % len(held)))
            if rest > 0:
                out.append("나머지 %d줄은 다음에" % rest)
            return (0, "\n".join(out))
        prefix = [MSG_CHANGED]
    # 11 갈래
    if ups:
        body = prefix + _body(cshown, ups, extra, held, len(down), c["copy_bad"], no_proj)
        body.append("승인되면: doctor.py grow --approved " + token(commit0, len(pc_lines), ups))
        return (2, "\n".join(body))
    out = list(prefix)
    if down:
        aerr = results.append_lines(home, down)
        if aerr is not None:
            out.append(MSG_DOWN_FAIL % aerr[0])
            if aerr[1]:
                out.append(aerr[1])
            return (1, "\n".join(out))
        out.append("내려받았습니다: %d줄" % len(down))
        if held:
            out.extend(_held_block(held, "걸린 줄 %d개(올리지 않음):" % len(held)))
    elif held:
        out.extend(_held_block(held, "맞출 것 없음 — 걸린 줄 %d개(올리지 않음)" % len(held)))
    else:
        out.append("맞출 것 없음")
    if c["copy_bad"] > 0:
        out.append("사본 쪽의 꼴이 다른 줄 %d개는 내려받지 않음" % c["copy_bad"])
    if held and no_proj:
        out.append(MSG_NO_PROJ)
    return (0, "\n".join(out))


# ---------- 진단용 상태 ----------

def state(home, env=None):
    """읽기만 한다 — 아무것도 만들지 않고 망에 나가지 않는다. home이 None이면 None."""
    if home is None:
        return None
    _conduct, results = _mods()
    e = dict(os.environ if env is None else env)
    b = base(home)
    link = os.path.islink(str(b))
    place = os.path.isdir(str(b)) and not link
    count = lines = bad = 0
    if place:
        try:
            cells_list, bad, _cut = results.read_lines(home)
            lines = len(cells_list)
            count = len(results.fold(cells_list))
        except OSError:
            count = lines = bad = 0
    copy = None
    cfg = copy_dir(home) / "config"
    if place and not os.path.islink(str(copy_dir(home))) and os.path.isfile(str(cfg)):
        url = _copy_url(home, e)
        if url is None or _form_error(url) is not None:
            copy = "설정이 다름"
        else:
            copy = shown(url)
    return {"place": place, "count": count, "lines": lines, "bad": bad, "copy": copy}
