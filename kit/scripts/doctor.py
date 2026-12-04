"""devkit doctor: 도구 목록(kit/tools.json)을 읽고 그 모양을 검사하고(`shape`), 이 PC의 상태를 읽기만 하며 진단한다(`diag`).

들여올 때는 아무것도 돌리지 않고 아무것도 찍지 않는다. `diag`는 아무것도 쓰지 않는다
(`--no-fetch`가 없으면 devkit 저장소의 원격에서만 받아 본다).
저장소를 바꾸는 갈래는 `pull` · `record` · `accept-read`(쓰기)와 `read-diff` · `self`(읽기)다.
파이썬 3.8 · 기본 모듈만.
"""
import sys

sys.dont_write_bytecode = True

import datetime
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

TOOL_KEYS = ("id", "repo", "license", "plugin", "install", "call", "probe", "read", "read_sha256", "use",
             "checked_version", "checked_commit", "checked_on")
CHECKED = ("checked_version", "checked_commit", "checked_on")
CALLS = ("skill", "read", "agent")

MAX_BYTES = 1000000
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "tools.json"

RE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
RE_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
RE_LICENSE = re.compile(r"[A-Za-z0-9.+-]{1,40}")
RE_PLUGIN = re.compile(r"[a-z0-9][a-z0-9-]*@[a-z0-9][a-z0-9-]*")
RE_PROBE = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
RE_SHA = re.compile(r"[0-9a-f]{64}")
RE_VERSION = re.compile(r"[A-Za-z0-9._+-]{0,40}")
RE_COMMIT = re.compile(r"[0-9a-f]{7,40}")
RE_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

ADD_ORIGINS = {"claude-plugins-official": "anthropics/claude-plugins-official", "cursor-plugins": "cursor/plugins"}   # 마켓 이름 → 허용하는 add 원본

SCOPES = ("local", "project", "user")
LIMIT_LINES = 30          # 상황표 줄 수 한도
LIMIT_CHARS = 10000       # 상황표 글자 수 한도
LIMIT_HOOK_MS = 1000      # 훅 하나의 시간 한도
STALE_DAYS = 90           # 확인한 날이 이보다 오래면 낡음


def load_tools(path):
    """읽어 json.loads. 못 읽거나 깨지면 None. 1 MB 넘으면 None."""
    try:
        with _conduct().open_regular(path) as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def _is_str(x):
    return isinstance(x, str)


def _str_list(x):
    return isinstance(x, list) and all(_is_str(i) for i in x)


def _ok(rx, x):
    return _is_str(x) and rx.fullmatch(x) is not None


def _check_tool(t, n):
    out = []
    tag = "도구 %d" % n
    if not isinstance(t, dict):
        return ["%s: 객체가 아님" % tag]
    keys = set(t)
    if not all(_is_str(k) for k in keys):
        return ["%s: 열쇠가 글이 아님" % tag]
    if keys != set(TOOL_KEYS):
        extra = sorted(keys - set(TOOL_KEYS)); lack = sorted(set(TOOL_KEYS) - keys)
        return ["%s: 열쇠가 다름(덤 %s · 빠짐 %s)" % (tag, extra, lack)]
    tag = "도구 %d(%s)" % (n, t["id"] if _is_str(t["id"]) else "?")
    if not _ok(RE_ID, t["id"]):
        out.append("%s: id 꼴이 틀림" % tag)
    if not _ok(RE_REPO, t["repo"]):
        out.append("%s: repo 꼴이 틀림" % tag)
    if not _ok(RE_LICENSE, t["license"]):
        out.append("%s: license 꼴이 틀림" % tag)
    plugin = t["plugin"]
    plugin_ok = plugin == "" or _ok(RE_PLUGIN, plugin)
    if not plugin_ok:
        out.append("%s: plugin 꼴이 틀림" % tag)
    install = t["install"]
    if not _str_list(install) or not install:
        out.append("%s: install이 비었거나 글 목록이 아님" % tag)
    elif plugin_ok:
        if plugin == "":
            if not _is_str(t["repo"]) or install != ["hand", "https://github.com/" + t["repo"]]:
                out.append("%s: 손 도구의 install은 [\"hand\", 저장소 주소]여야 함" % tag)
        else:
            tail = "claude plugin install " + plugin + " --scope local"
            origin = ADD_ORIGINS.get(plugin.split("@", 1)[1])
            add = None if origin is None else "claude plugin marketplace add " + origin + " --scope local"
            for line in install:
                if not (line == add or line == tail):
                    out.append("%s: install 줄 꼴이 틀림(--scope local 꼬리 필요 · add는 그 마켓의 허용 원본만): %s" % (tag, line[:80]))
            if install[-1] != tail:
                out.append("%s: install 마지막 줄이 %s 가 아님" % (tag, tail))
            elif install != [tail] and install != [add, tail]:
                out.append("%s: install이 [꼬리] 또는 [그 마켓의 add 한 줄, 꼬리]가 아님" % tag)
    call = t["call"]
    if not _is_str(call) or call not in CALLS:
        out.append("%s: call이 %s 가운데 하나가 아님" % (tag, "/".join(CALLS)))
    elif call == "agent" and plugin != "":
        out.append("%s: agent 도구는 손 도구(plugin 빈 글)여야 함" % tag)
    probe = t["probe"]
    probe_ok = _str_list(probe) and bool(probe)
    if not probe_ok:
        out.append("%s: probe가 비었거나 글 목록이 아님" % tag)
    else:
        if len(set(probe)) != len(probe):
            out.append("%s: probe에 겹침" % tag)
        for p in probe:
            if not RE_PROBE.fullmatch(p) or any(seg in (".", "..") for seg in p.split("/")):
                out.append("%s: probe 길 꼴이 틀림: %s" % (tag, p[:80]))
    read = t["read"]
    read_ok = _str_list(read)
    if not read_ok:
        out.append("%s: read가 글 목록이 아님" % tag)
    else:
        if probe_ok and not set(read) <= set(probe):
            out.append("%s: read가 probe에 없는 길을 가짐" % tag)
        if call == "read" and not read:
            out.append("%s: read 도구인데 read가 빔" % tag)
        if call != "read" and read:
            out.append("%s: read 도구가 아닌데 read가 안 빔" % tag)
    sha = t["read_sha256"]
    if not isinstance(sha, dict):
        out.append("%s: read_sha256이 객체가 아님" % tag)
    else:
        if read_ok and set(sha) != set(read):
            out.append("%s: read_sha256 열쇠가 read와 다름" % tag)
        for k, v in sha.items():
            if not _ok(RE_SHA, v):
                out.append("%s: read_sha256 값 꼴이 틀림" % tag)
    if not isinstance(t["use"], bool):
        out.append("%s: use가 참/거짓이 아님" % tag)
    if not _ok(RE_VERSION, t["checked_version"]):
        out.append("%s: checked_version 꼴이 틀림" % tag)
    if not (t["checked_commit"] == "" or _ok(RE_COMMIT, t["checked_commit"])):
        out.append("%s: checked_commit 꼴이 틀림" % tag)
    on = t["checked_on"]
    if not _ok(RE_DATE, on):
        out.append("%s: checked_on 꼴이 틀림" % tag)
    else:
        try:
            datetime.date.fromisoformat(on)
        except Exception:
            out.append("%s: checked_on이 없는 날짜" % tag)
    return out


def check_shape(data):
    """틀린 곳마다 한 줄. 빈 목록 = 맞음. 어떤 입력에도 예외 없음."""
    try:
        if not isinstance(data, dict):
            return ["맨 위가 객체가 아님"]
        out = []
        if not all(_is_str(k) for k in data) or set(data) != {"version", "tools"}:
            return ["맨 위 열쇠가 version·tools 둘이 아님"]
        if type(data["version"]) is not int or data["version"] != 1:
            out.append("version이 1이 아님")
        tools = data["tools"]
        if not isinstance(tools, list) or not tools:
            out.append("tools가 비었거나 목록이 아님")
            return out
        ids = []
        for n, t in enumerate(tools):
            out.extend(_check_tool(t, n))
            if isinstance(t, dict) and _is_str(t.get("id")):
                ids.append(t["id"])
        if len(set(ids)) != len(ids):
            out.append("id가 겹침")
        return out
    except Exception as e:
        return ["검사 중 예기치 못한 오류: %s" % type(e).__name__]


def facts_only(old, new):
    """둘 다 모양이 맞고, id·차례가 같고, skill·agent 도구는 CHECKED 밖이, read 도구는 모든 칸이 같다."""
    try:
        if check_shape(old) or check_shape(new):
            return False
        if len(old["tools"]) != len(new["tools"]):
            return False
        for a, b in zip(old["tools"], new["tools"]):
            if a["id"] != b["id"]:
                return False
            if a["call"] == "read":
                if a != b:
                    return False
            else:
                skip = set(CHECKED)
                if {k: v for k, v in a.items() if k not in skip} != {k: v for k, v in b.items() if k not in skip}:
                    return False
        return True
    except Exception:
        return False


# ---------- diag: 읽기만 하는 진단 ----------

def _conduct():
    """conduct는 맨 위에서 doctor를 들여오므로 여기서(함수 안에서) 들여온다. 제 폴더를 sys.path 맨 앞에 둔 뒤."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path[:1]:
        sys.path.insert(0, here)
    import conduct
    return conduct


def _bounce():
    """bounce(허락 기록 읽기 · 가르기)도 같은 꼴 — 제 폴더를 sys.path 맨 앞에 둔 뒤 들여온다."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path[:1]:
        sys.path.insert(0, here)
    import bounce
    return bounce


def _git(repo, *args, env_extra=None):
    """(rc, stdout). 묻지 않고(터미널·자격 증명·ssh) 60초 안에 끝낸다. OSError·시간 초과는 (-1, "")."""
    env = dict(os.environ)
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(k, None)
    if env_extra:
        env.update(env_extra)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    env["GIT_OPTIONAL_LOCKS"] = "0"      # 읽기만 하는 git이 색인 곁파일을 쓰지 않게
    try:
        r = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                           encoding="utf-8", errors="replace", env=env)
        return (r.returncode, r.stdout or "")
    except (OSError, subprocess.TimeoutExpired):
        return (-1, "")


def _market_line(cfg):
    """known_marketplaces.json의 devkit 줄(dict) 또는 None."""
    if cfg is None:
        return None
    state, data = _conduct().read_json(Path(cfg) / "plugins" / "known_marketplaces.json")
    if state == "ok" and isinstance(data, dict) and isinstance(data.get("devkit"), dict):
        return data["devkit"]
    return None


def _market_path(line):
    """devkit 마켓 줄의 source가 directory이고 절대 길이 있으면 그 길(글), 아니면 None."""
    src = line.get("source") if isinstance(line, dict) else None
    if isinstance(src, dict) and src.get("source") == "directory":
        p = src.get("path")
        if isinstance(p, str) and p != "" and os.path.isabs(p):
            return p
    return None


def _is_devkit(top):
    state, data = _conduct().read_json(Path(top) / "kit" / ".claude-plugin" / "plugin.json")
    return state == "ok" and isinstance(data, dict) and data.get("name") == "devkit"


def repo_of(cfg, here, env=None, fallback=True):
    """devkit 저장소의 맨 위 폴더. 마켓 줄(directory)의 길 → (fallback이면) here 차례로 git 맨 위를 찾고,
    그 맨 위의 kit/.claude-plugin/plugin.json의 name이 devkit일 때만 돌려준다. 아니면 None."""
    cands = []
    mp = _market_path(_market_line(cfg))
    if mp is not None:
        cands.append(mp)
    if fallback:
        cands.append(str(here))
    for d in cands:
        rc, out = _git(d, "rev-parse", "--show-toplevel", env_extra=env)
        top = out.strip()
        if rc == 0 and top != "" and _is_devkit(top):
            return Path(top)
    return None


def _plugin_version(kit):
    state, data = _conduct().read_json(Path(kit) / ".claude-plugin" / "plugin.json")
    if state == "ok" and isinstance(data, dict) and isinstance(data.get("version"), str):
        return data["version"]
    return ""


def _shown(p, home):
    """홈 아래면 `~/…`로 줄인 자리 글. 보일 수 없으면 None."""
    return _conduct().show_path(Path(p), None if home is None else Path(home))


def _codex_block_state(data, body):
    """Codex AGENTS.md 바이트에서 규칙 한 장 덩이를 본다 — `install._find_block`과 같은 판정(첫 값만).
    돌려주는 값: none 표시가 없음 · ok 표시 사이가 body 그대로 · broken 손댄 흔적. doctor는 install을 들여올 수 없어 같은 판정을 두고, 같음은 시험이 붙든다."""
    lines = data.splitlines(keepends=True)
    begins = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == NOTE_BEGIN.encode("ascii")]
    ends = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == NOTE_END.encode("ascii")]
    if not begins and not ends:
        return "none"
    if len(begins) == 1 and len(ends) == 1 and ends[0] > begins[0]:
        inside = [line.rstrip(b"\r\n") for line in lines[begins[0] + 1:ends[0]]]
        if inside == list(body):
            return "ok"
    return "broken"


def _codex_line(kit, home, env):
    """`install.py --codex-note`가 넣은 규칙 한 장을 읽기만 한다. {"state": 있음|없음|손댄 흔적|읽지 못함, "shown": 자리 글 또는 None}.
    Codex 폴더는 env(없으면 os.environ)의 CODEX_HOME이 비지 않으면 그것, 아니면 홈의 .codex다."""
    value = (env if env is not None else os.environ).get("CODEX_HOME")
    if value:
        base = Path(value)
    elif home is not None:
        base = Path(home) / ".codex"
    else:
        return {"state": "읽지 못함", "shown": None}
    agents = base / "AGENTS.md"
    # 「켜진 곳」 줄의 place와 같은 차례 — 홈 아래면 ~/…, 홈 밖이면 끝 두 칸, 그것도 안 되면 자리 글 없음
    c = _conduct()
    shown = c.short_path(agents, None if home is None else Path(home)) or c.tail_path(agents)
    try:
        body = (Path(kit) / "rules.md").read_bytes().splitlines()
    except OSError:
        return {"state": "읽지 못함", "shown": shown}
    try:
        with _conduct().open_regular(agents) as f:
            data = f.read()
    except FileNotFoundError:
        return {"state": "없음", "shown": shown}
    except OSError:
        return {"state": "읽지 못함", "shown": shown}
    state = _codex_block_state(data, body)
    return {"state": {"none": "없음", "ok": "있음", "broken": "손댄 흔적"}[state], "shown": shown}


def _user_overlaps(records):
    """user 기록과 함께, 이 프로젝트에 닿는(없어지지 않은) local·project 기록이 있는가 — 그때만 훅이 두 번 돈다."""
    return any(r["scope"] in ("local", "project") and r["reaches"] and not r["gone"] for r in records)


def self_state(cfg, project, here, home=None, env=None):
    """devkit 자신의 상태(읽기만). records[].where는 마켓 줄의 source가 directory이면 in-place, 아니면 copy."""
    c = _conduct()
    line = _market_line(cfg)
    market = _market_path(line)
    where = "in-place" if market is not None else "copy"
    repo = repo_of(cfg, here, env)
    kit = repo / "kit" if repo is not None else (Path(market) if market is not None else Path(here))
    running = "copy"
    try:
        if market is not None and os.path.realpath(str(here)) == os.path.realpath(market):
            running = "in-place"
    except OSError:
        pass
    records = []
    notices = []
    if cfg is not None:
        state, data = c.read_json(Path(cfg) / "plugins" / "installed_plugins.json")
        recs = data["plugins"].get("devkit@devkit") if state == "ok" and isinstance(data, dict) and isinstance(data.get("plugins"), dict) else None
        for rec in recs if isinstance(recs, list) else []:
            if not isinstance(rec, dict) or rec.get("scope") not in SCOPES:
                continue
            scope = rec["scope"]
            pp = rec.get("projectPath")
            gone = False
            shown = None
            here_rec = False
            place = "이 PC 전체"
            if scope != "user":
                gone = not (isinstance(pp, str) and os.path.isabs(pp) and os.path.isdir(pp))
                if isinstance(pp, str) and os.path.isabs(pp):
                    shown = _shown(pp, home)
                    try:
                        here_rec = os.path.realpath(pp) == os.path.realpath(str(project))
                    except (OSError, ValueError):
                        here_rec = False
                    place = "이 프로젝트" if here_rec else (c.short_path(Path(pp), home) or c.tail_path(Path(pp)) or "자리를 보일 수 없음")
                else:
                    place = "자리를 보일 수 없음"
            ver = rec.get("version")
            records.append({"scope": scope, "project": shown, "version": ver if isinstance(ver, str) else "", "where": where,
                            "reaches": c.reaches(rec, project), "gone": gone,
                            "here": here_rec, "place": place, "cut": place.startswith(".../") or place == "자리를 보일 수 없음"})
    for r in records:
        if r["scope"] == "user":
            if _user_overlaps(records):
                notices.append("devkit이 PC 전체(user 범위)로 켜져 있음 — 훅이 두 번 돌 수 있음")
            else:
                notices.append("devkit이 PC 전체(user 범위)로 켜져 있음 — 알림만")
        elif r["scope"] == "project":
            notices.append("devkit이 project 범위 기록으로 있음(%s) — 알림만, 명령은 권하지 않음" % r["place"])
        if r["gone"]:
            notices.append("devkit 기록(%s 범위)의 프로젝트 폴더가 없어짐 — 알림만" % r["scope"])
    return {"market": market, "repo": str(repo) if repo is not None else None, "kit": str(kit),
            "market_shown": None if market is None else _shown(market, home),
            "records": records, "notices": notices, "repo_version": _plugin_version(kit), "running": running,
            "codex": _codex_line(kit, home, env), "cfg_shown": None if cfg is None else _shown(cfg, home)}


def git_state(repo, fetch, env=None):
    """{"git": ok|no-repo|no-remote|fetch-failed, branch, upstream, behind, ahead, clean}. fetch면 따라가는 원격에서만 받는다."""
    out = {"git": "no-repo", "branch": None, "upstream": None, "behind": None, "ahead": None, "clean": None}
    if repo is None:
        return out
    rc, top = _git(repo, "rev-parse", "--is-inside-work-tree", env_extra=env)
    if rc != 0 or top.strip() != "true":
        return out
    rc, br = _git(repo, "symbolic-ref", "--short", "-q", "HEAD", env_extra=env)
    out["branch"] = br.strip() if rc == 0 and br.strip() else "(분리됨)"
    rc, up = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", env_extra=env)
    up = up.strip()
    if rc != 0 or up == "":
        out["git"] = "no-remote"
        return out
    out["upstream"] = up
    rc, st = _git(repo, "status", "--porcelain", env_extra=env)
    out["clean"] = (st.strip() == "") if rc == 0 else None
    if fetch:
        rc, rem = _git(repo, "config", "--get", "branch.%s.remote" % out["branch"], env_extra=env)
        remote = rem.strip() if rc == 0 and rem.strip() else up.split("/", 1)[0]
        rc, _o = _git(repo, "fetch", "--quiet", remote, env_extra=env)
        if rc != 0:
            out["git"] = "fetch-failed"
            return out
    rc, cnt = _git(repo, "rev-list", "--left-right", "--count", "HEAD...@{u}", env_extra=env)
    parts = cnt.split()
    if rc == 0 and len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        out["ahead"] = int(parts[0]); out["behind"] = int(parts[1])
    out["git"] = "ok"
    return out


def _median_ms(script, project, env):
    """훅 스크립트를 세 번 돌린 시간(ms)의 중간값. 못 돌리면 None."""
    stdin = json.dumps({"cwd": str(project)}).encode("utf-8")
    vals = []
    for _ in range(3):
        t0 = time.perf_counter()
        try:
            subprocess.run([sys.executable, str(script)], input=stdin, capture_output=True, timeout=10, cwd=str(project), env=env)
        except (OSError, subprocess.TimeoutExpired):
            return None
        vals.append((time.perf_counter() - t0) * 1000.0)
    vals.sort()
    return round(vals[1], 1)


def _table_ids(text):
    """상황표 줄의 「도구」 칸에 적힌 id들."""
    ids = []
    for ln in text.splitlines():
        if not re.match(r"\|\s*[0-9]+\s*\|", ln):
            continue
        cells = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(cells) >= 6:
            tid = cells[4].strip("`").strip()
            if RE_ID.fullmatch(tid) and tid not in ids:
                ids.append(tid)
    return ids


def measure(kit, cfg, project, home, today, env=None):
    """상황표 크기 · 훅 시간 · 죽은 줄 · 낡은 확인 · 판 어긋남. 읽기와 훅 실행만 한다(가짜 홈이 새지 않게 env를 덮는다)."""
    c = _conduct()
    kit = Path(kit)
    try:
        md = (kit / "conduct.md").read_bytes().decode("utf-8", errors="replace")
    except OSError:
        md = ""
    data = load_tools(kit / "tools.json")
    tools = data["tools"] if data is not None and not check_shape(data) else []
    dead = []
    ids = _table_ids(md)
    for t in tools:
        if t["use"] is False:
            if t["id"] in ids:
                dead.append("내려 둔 도구가 표에 있음: %s" % t["id"])
            continue
        if t["id"] not in ids:
            dead.append("표에 없는 도구: %s" % t["id"])
    have = set(t["id"] for t in tools)
    for tid in ids:
        if tid not in have:
            dead.append("목록에 없는 표 id: %s" % tid)
    for t in tools:
        kind, text = c.tool_status(t, None if cfg is None else Path(cfg), Path(project), None if home is None else Path(home))
        if kind == "broken" and "파일이 빠짐" in text:
            dead.append("깨진 도구(파일이 빠짐): %s" % t["id"])
    stale = []
    try:
        today_d = datetime.date.fromisoformat(today) if today else datetime.date.today()
    except ValueError:
        today_d = None
    if today_d is not None:
        for t in tools:
            if t["use"] is False:
                continue  # 내려 둔 도구는 확인한 판을 올리지 않는다 — 낡았다고 세지 않는다
            try:
                if (today_d - datetime.date.fromisoformat(t["checked_on"])).days > STALE_DAYS:
                    stale.append(t["id"])
            except ValueError:
                pass
    e = dict(env if env is not None else os.environ)
    if cfg is not None:
        e["CLAUDE_CONFIG_DIR"] = str(cfg)
    if home is not None:
        e["HOME"] = str(home)
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    hook_ms = {"session_start": _median_ms(kit / "scripts" / "session_start.py", project, e),
               "conduct": _median_ms(kit / "scripts" / "conduct.py", project, e),
               "grown": _median_ms(kit / "scripts" / "grown.py", project, e)}
    pj = _plugin_version(kit)
    mismatch = False
    state, mk = c.read_json(kit / ".claude-plugin" / "marketplace.json")
    if state == "ok" and isinstance(mk, dict) and isinstance(mk.get("plugins"), list):
        for pl in mk["plugins"]:
            if isinstance(pl, dict) and pl.get("name") == "devkit" and isinstance(pl.get("version"), str) and pj != "" and pl["version"] != pj:
                mismatch = True
    return {"table_lines": len(md.splitlines()), "table_chars": len(md), "hook_ms": hook_ms,
            "dead": dead, "stale": stale, "version_mismatch": mismatch}


def _installed_records(c, cfg, plugin):
    if cfg is None or plugin == "":
        return []
    state, data = c.read_json(Path(cfg) / "plugins" / "installed_plugins.json")
    if state != "ok" or not isinstance(data, dict) or not isinstance(data.get("plugins"), dict):
        return []
    recs = data["plugins"].get(plugin)
    return recs if isinstance(recs, list) else []


def _str(x):
    return x if isinstance(x, str) else ""


def _note_todo(records, tools, project, home, env):
    """(할 일 dict 또는 None, 알림 글 또는 None). 이 프로젝트에 닿는 devkit 기록이 있고 effort-router 줄이 ok일 때만 두 줄을 다룬다.
    note_state의 값으로 위에서부터 처음 맞는 하나만 싣는다 — above는 없음 · ok는 제외 안 됨 알림만 · 거절 글 · 넓게 읽힘 · 길을 못 보임 · 그 밖은 할 일."""
    if not any(r["reaches"] for r in records):
        return (None, None)
    router = next((t for t in tools if t["id"] == "effort-router"), None)
    if router is None or router["kind"] != "ok":
        return (None, None)
    st = note_state(project, home, env)
    if st["state"] == "above":
        return (None, None)
    if st["state"] == "ok":
        return (None, "두 줄 파일을 git이 제외하지 않음 — 저장소에 올라갈 수 있음" if st["leak"] else None)
    if st["why"]:
        return (None, "두 줄을 넣지 않음 — " + st["why"])
    if st["wide"]:
        return (None, "두 줄 넣기를 묻지 않음 — %s라 아래 프로젝트에도 읽힘 · 넣으려면 doctor.py note show 로 본 뒤 직접 정함" % st["wide"])
    where = _shown(project, home)
    if where is None:
        return (None, "두 줄 넣기를 묻지 않음 — 프로젝트 길을 화면에 실을 수 없음 · 그 폴더에서 doctor.py note add 를 직접 침")
    what = "이 프로젝트의 CLAUDE.local.md에 두 줄 넣기 — effort-router의 늘 발동을 이 프로젝트에서 멈춥니다"
    if st["state"] == "old":
        what = what.replace("넣기", "지금 본문으로 바꾸기", 1)
    return ({"ask": True, "what": what, "cmd": "doctor.py note add --project " + where}, None)


def diag_data(cfg, project, home, here, fetch=False, today=None, env=None):
    """읽기만 하는 진단. 할 일은 보이기만 하고 하나도 하지 않는다."""
    c = _conduct()
    cfg = None if cfg is None else Path(cfg)
    project = Path(project)
    home = None if home is None else Path(home)
    me = self_state(cfg, project, here, home, env)
    kit = Path(me["kit"])
    repo = Path(me["repo"]) if me["repo"] else None
    git = git_state(repo, fetch, env)
    todo = []
    repo_ver = me["repo_version"]
    # devkit 자신의 기록
    seen_user = False
    for r in me["records"]:
        if r["scope"] == "user" and not seen_user:
            seen_user = True
            if not _user_overlaps(me["records"]):
                continue
            todo.append({"ask": True, "what": "devkit이 PC 전체(user 범위)로 켜져 있음 — 훅이 두 번 돌 수 있어 범위를 좁힌다",
                         "cmd": "claude plugin uninstall devkit@devkit --scope user"})
        elif r["scope"] == "local" and not r["gone"] and repo_ver != "" and r["version"] != repo_ver:
            todo.append({"ask": True, "what": "그 프로젝트 폴더에서(%s) devkit %s → %s 로 올린다" % (r["place"], r["version"] or "?", repo_ver),
                         "cmd": "claude plugin update devkit@devkit --scope local"})
    if git["git"] == "ok" and isinstance(git["behind"], int) and git["behind"] > 0:
        todo.append({"ask": False, "what": "devkit 저장소가 원격보다 %d 커밋 뒤처짐 — 받는다" % git["behind"], "cmd": "doctor.py pull"})
    # 도구
    tdata = load_tools(kit / "tools.json")
    tool_defs = tdata["tools"] if tdata is not None and not check_shape(tdata) else []
    if tdata is None or check_shape(tdata):
        me["notices"].append("도구 목록(tools.json)을 읽지 못하거나 꼴이 틀림 — 도구 칸을 건너뜀")
    tools = []
    items = []
    record_ids = []
    top = c.git_top(project)
    sub = top is not None and str(top) != os.path.realpath(str(project))
    for t in tool_defs:
        kind, line = c.tool_status(t, cfg, project, home)
        rec = c.pick(_installed_records(c, cfg, t["plugin"]), project) if t["plugin"] != "" else None
        row = {"id": t["id"], "kind": kind, "line": line, "scope": "", "version": "", "commit": "",
               "checked_version": t["checked_version"], "checked_commit": t["checked_commit"]}
        if rec is not None:
            row["scope"] = _str(rec.get("scope")); row["version"] = _str(rec.get("version")); row["commit"] = _str(rec.get("gitCommitSha"))
        tools.append(row)
        if kind == "missing":
            if t["plugin"] == "":
                todo.append({"ask": True, "what": "%s: 없음 — 그쪽 설치 글대로 손으로 깐다" % t["id"], "cmd": t["install"][1]})
            else:
                if sub:
                    what = ("%s: 없음 — 깐다. 이 저장소 맨 위(%s)의 `.claude/settings.local.json`에 `enabledPlugins`·`extraKnownMarketplaces` 줄이 생기고, "
                            "그 저장소 아래 다른 폴더에서 연 대화에도 켜진다" % (t["id"], _shown(top, home) or c.tail_path(Path(top)) or "자리를 보일 수 없음"))
                else:
                    what = "%s: 없음 — 깐다. 이 프로젝트 `.claude/settings.local.json`에 `enabledPlugins`·`extraKnownMarketplaces` 줄이 생긴다" % t["id"]
                todo.append({"ask": True, "what": what, "cmd": " → ".join(t["install"])})
        elif kind == "drift":
            todo.append({"ask": True, "what": "%s: 읽는 절차 파일이 확인한 판과 다름 — 달라진 곳을 보인다" % t["id"], "cmd": "doctor.py read-diff %s" % t["id"]})
        if kind == "ok" and t["call"] == "skill" and rec is not None:
            differs = (row["version"] != "" and t["checked_version"] != "" and row["version"] != t["checked_version"]) or \
                      (row["commit"] != "" and t["checked_commit"] != "" and not row["commit"].startswith(t["checked_commit"]))
            if differs and _lower_version(row["version"], t["checked_version"]):
                me["notices"].append(SKIP_LOWER % (t["id"], row["version"], t["checked_version"]))
            elif differs:
                record_ids.append(t["id"])
        if rec is not None and kind != "off" and row["scope"] in SCOPES:
            ip = rec.get("installPath")
            hooks = isinstance(ip, str) and os.path.isabs(ip) and os.path.isfile(os.path.join(ip, "hooks", "hooks.json"))
            items.append({"id": t["id"], "version": row["version"], "scope": row["scope"], "hooks": bool(hooks),
                          "cmds": ["claude plugin marketplace update %s" % t["plugin"].split("@", 1)[1],
                                   "claude plugin update %s --scope %s" % (t["plugin"], row["scope"])]})
    note_item, note_notice = _note_todo(me["records"], tools, project, home, env)
    if note_item is not None:
        todo.append(note_item)
    if note_notice is not None:
        me["notices"].append(note_notice)
    if record_ids:
        todo.append({"ask": False, "what": "깔린 판·커밋을 확인한 판으로 적는다(%s)" % ", ".join(record_ids), "cmd": "doctor.py record"})
    # 자라는 목록 — 읽기만 한다(grow.state는 만들지도 망에 나가지도 않는다)
    try:
        _conduct()
        import grow
        gs = grow.state(home, env)
    except Exception as e:
        gs = {"error": type(e).__name__}
    if gs is not None and "error" not in gs:
        if gs["copy"] is not None:
            todo.append({"ask": False, "what": "자라는 목록을 사본과 맞춘다(올릴 줄이 있으면 보이고 묻는다)", "cmd": "doctor.py grow"})
        elif gs["lines"] >= 1:
            todo.append({"ask": True, "what": "자라는 목록의 비공개 사본 주소를 사용자에게 묻는다(이 PC의 남긴 결과 %d줄)" % gs["lines"],
                         "cmd": "doctor.py grow --copy <주소>"})
    # 자란 도구 — 읽기만 한다. 어떤 예외도 이 칸 안에 가둔다.
    try:
        _conduct()
        import grown
        gr = grown.doctor_state(home, cfg, project, None, kit)
    except Exception as e:
        gr = {"error": type(e).__name__}
    if "error" not in gr and gr["asks"] >= 1:
        todo.append({"ask": True, "what": "자란 도구 절의 물을 것 %d개 — 절에 보인 줄을 하나씩 묻는다" % gr["asks"], "cmd": None})
    if items:
        todo.append({"ask": True, "what": "깔린 도구 올려 보기(%d개)" % len(items), "cmd": None, "items": items})
    # 잰 것
    m = measure(kit, cfg, project, home, today, env)
    over = m["table_lines"] > LIMIT_LINES or m["table_chars"] > LIMIT_CHARS or m["dead"] or \
        any(isinstance(v, (int, float)) and v > LIMIT_HOOK_MS for v in m["hook_ms"].values())
    if over:
        todo.append({"ask": True, "what": "잰 것이 한도(표 %d줄 · %d자 · 훅 %d ms)를 넘었거나 죽은 줄이 있음 — 고칠 안을 보이고 멈춘다" % (LIMIT_LINES, LIMIT_CHARS, LIMIT_HOOK_MS),
                     "cmd": None})
    fetched = bool(fetch) and git["git"] in ("ok", "fetch-failed")
    return {"self": me, "git": git, "tools": tools, "measure": m, "todo": todo, "fetched": fetched, "grow": gs, "grown": gr}


def _short(s):
    return s[:7]


def diag_text(data):
    me = data["self"]; g = data["git"]; m = data["measure"]
    out = ["## devkit 자신"]
    out.append("- 저장소 판: %s · 마켓 자리: %s · 지금 도는 것: %s" % (me["repo_version"] or "읽지 못함", me["market_shown"] or "없음", me["running"]))
    if g["git"] == "no-repo":
        out.append("- git 걸음을 건너뜀(devkit 저장소를 찾지 못함)")
    elif g["git"] == "no-remote":
        out.append("- git: 가지 %s · 따라가는 원격이 없음 — 뒤처짐을 보지 않음" % g["branch"])
    elif g["git"] == "fetch-failed":
        out.append("- git: 가지 %s · 따라가는 곳 %s · 원격에서 받지 못함 — 뒤처짐을 모름" % (g["branch"], g["upstream"]))
    else:
        out.append("- git: 가지 %s · 따라가는 곳 %s · 뒤 %s · 앞 %s · %s" % (
            g["branch"], g["upstream"], g["behind"], g["ahead"], {True: "깨끗함", False: "고친 파일 있음", None: "?"}[g["clean"]]))
    recs = me["records"]
    if recs:
        out.append("- devkit이 켜진 곳: %d곳(깔린 기록 기준 · 설정에서 꺼 둔 곳 · 폴더가 없어진 곳도 센다)" % len(recs))
    else:
        out.append("- devkit이 켜진 곳: 없음(깔린 기록이 없음)")
    for r in recs:
        out.append("- 켜진 곳: %s · %s 범위 · 판 %s · %s · %s%s" % (
            r["place"], r["scope"], r["version"] or "?", r["where"], "이 프로젝트에 닿음" if r["reaches"] else "이 프로젝트에 안 닿음",
            " · 폴더가 없어짐" if r["gone"] else ""))
    if any(r["cut"] for r in recs):
        out.append("- (알림) 줄인 자리의 길 전체는 %s/plugins/installed_plugins.json 의 projectPath 칸에 있습니다" % (me["cfg_shown"] or "설정 폴더"))
    cx = me["codex"]
    out.append("- Codex의 AGENTS.md에 넣은 규칙 한 장: %s%s" % (cx["state"], "" if cx["shown"] is None else "(%s)" % cx["shown"]))
    for n in me["notices"]:
        out.append("- 알림: %s" % n)
    out.append("")
    out.append("## 도구")
    for t in data["tools"]:
        bits = []
        if t["scope"]:
            bits.append("범위 " + t["scope"])
        if t["version"]:
            bits.append("판 " + t["version"])
        if t["commit"]:
            bits.append("커밋 " + _short(t["commit"]))
        if t["checked_version"]:
            bits.append("확인한 판 " + t["checked_version"])
        if t["checked_commit"]:
            bits.append("확인한 커밋 " + _short(t["checked_commit"]))
        out.append("- %s: [%s] %s%s" % (t["id"], t["kind"], t["line"], "".join(" · " + b for b in bits)))
    out.append("")
    out.append("## 잰 것")
    hm = m["hook_ms"]
    out.append("- 상황표 %d줄 · %d자(한도 %d줄 · %d자)" % (m["table_lines"], m["table_chars"], LIMIT_LINES, LIMIT_CHARS))
    out.append("- 훅 시간(세 번 중간값): 한 장 %s · 상황표 %s · 자란 줄 %s (한도 %d ms)" % tuple(
        ["못 쟀음" if hm[k] is None else "%s ms" % hm[k] for k in ("session_start", "conduct", "grown")] + [LIMIT_HOOK_MS]))
    out.append("- 죽은 줄: %s" % ("없음" if not m["dead"] else " / ".join(m["dead"])))
    out.append("- %d일 넘게 확인 안 한 도구: %s" % (STALE_DAYS, "없음" if not m["stale"] else ", ".join(m["stale"])))
    out.append("- 꾸러미 판 글(plugin.json · marketplace.json)이 %s" % ("서로 다름" if m["version_mismatch"] else "서로 같음"))
    out.append("")
    out.append("## 자라는 목록")
    gs = data["grow"]
    if gs is None:
        out.append("- 자리: 홈 폴더를 찾지 못함")
    elif "error" in gs:
        out.append("- 읽지 못함(%s)" % gs["error"])
    else:
        out.append("- 자리: ~/.devkit-grow (%s)" % ("있음" if gs["place"] else "없음"))
        out.append("- 남긴 결과: %d건(꼴이 다른 줄 %d)" % (gs["count"], gs["bad"]))
        out.append("- 사본: %s" % ("없음" if gs["copy"] is None else "있음(%s)" % gs["copy"]))
        if gs["copy"] is None:
            out.append("- 알림: 사본 주소가 없습니다 — 이 PC의 남긴 결과는 이 PC에만 있습니다")
    out.append("")
    out.append("## 자란 도구")
    gr = data["grown"]
    if "error" in gr:
        out.append("- 읽지 못함(%s)" % gr["error"])
    else:
        body = []
        for t in gr["tools"]:
            body.append("- %s(%s): %s%s%s" % (t["name"], t["sort"], t["state"], " · 확인한 지 %d일 넘음" % STALE_DAYS if t["stale"] else "",
                                             "" if t["cmd"] is None else " → " + t["cmd"]))
        body += ["- 줄 없이 켜져 있음: %s → %s" % (u["name"], u["cmd"]) for u in gr["unlisted"]]
        if gr.get("odd", 0) > 0:
            body.append("- 줄 없이 켜져 있음: 이름의 꼴이 맞지 않는 열쇠 %d개 — 이 프로젝트의 로컬 설정(.claude/settings.local.json)을 사람이 본다" % gr["odd"])
        body += ["- 켜져 있는데 깔린 기록이 없음: %s → %s" % (u["name"], u["cmd"]) for u in gr["norecord"]]
        if gr["bad"]:
            body.append("- 꼴이 깨진 줄: " + ", ".join(gr["bad"]))
        body += ["- 다시 볼 때: %s" % x for x in gr["signals"]]
        out += body if body else ["- 없음"]
    out.append("")
    out.append("## 할 일")
    if not data["todo"]:
        out.append("- 없음")
    for t in data["todo"]:
        tag = "[승인]" if t["ask"] else "[묻지 않음]"
        out.append("- %s %s%s" % (tag, t["what"], "" if t["cmd"] is None else " → " + t["cmd"]))
        for it in t.get("items", []):
            out.append("    - %s %s(%s 범위) · 훅 파일 %s" % (it["id"], it["version"] or "?", it["scope"], "있음" if it["hooks"] else "없음"))
            for cmd in it["cmds"]:
                out.append("        %s" % cmd)
    out.append("")
    out.append("망에는 devkit 원격만 나갔습니다." if data["fetched"] else "망에 나가지 않았습니다.")
    return "\n".join(out)


def _diag_main(argv):
    project = None
    fetch = True
    i = 0
    while i < len(argv):
        if argv[i] == "--no-fetch":
            fetch = False
        elif argv[i] == "--project" and i + 1 < len(argv) and project is None:
            project = argv[i + 1]
            i += 1
        else:
            print("쓰는 법: doctor.py diag [--project DIR] [--no-fetch]")
            return 1
        i += 1
    try:
        c = _conduct()
        cfg = c.config_dir(os.environ)
        if cfg is None:
            print("설정 폴더를 찾지 못함(CLAUDE_CONFIG_DIR 또는 HOME)")
            return 1
        proj = Path(os.path.abspath(project if project is not None else os.getcwd()))
        here = Path(__file__).resolve().parent.parent
        text = diag_text(diag_data(cfg, proj, c.home_dir(os.environ), here, fetch=fetch))
    except Exception as e:
        print("진단 중 예기치 못한 오류: %s" % type(e).__name__)
        return 1
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


# ---------- 쓰는 갈래: pull · record · read-diff · accept-read · self ----------

# directory 마켓의 플러그인은 마켓 폴더에서 바로 돈다(Claude Code 2.1.333에서 확인 — 깔린 기록의 cache 사본은 쓰이지 않는다).
# 사본에서 도는 판이 나오면 False로 — 그때는 늘 올리는 명령을 보인다(다시 쳐도 해가 없다).
IN_PLACE_LIVE = True

RE_HEX40 = re.compile(r"[0-9a-f]{40}")
RE_APPROVED_PULL = re.compile(r"([0-9a-f]{40}):([0-9a-f]{40})")
RE_REMOTE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")
RE_SHOWN_NAME = re.compile(r"[A-Za-z0-9._/@+-]{1,200}")
HOOK_PREFIXES = ("kit/hooks/", "kit/scripts/")
HOOK_FILES = ("kit/install.py",)
MAX_SHOWN = 60
TOOLS_REL = "kit/tools.json"
COMMIT_MSG = "도구 목록 — 확인한 판 적기(doctor)"
MSG_NO_REPO = "devkit 저장소를 찾지 못했습니다 — `--repo DIR`로 알려 주세요"
USAGE = ("쓰는 법: doctor.py shape [<경로>] | diag [--project DIR] [--no-fetch] | pull [--approved <원격 커밋>:<내 자리 커밋>] | record [--today D] | "
         "read-diff <id> | accept-read <id> --commit <커밋> [--today D] | self [--after --scope S [--project DIR]] "
         "| note add|remove|show [--project DIR] | grow [--copy <주소> [--unverified]] [--approved <표>] [--project DIR] "
         "| block add --group <1–5> --weight <막음|묻기> --form <꼴> --why <까닭> --seen <YYYY-MM-DD> | block check|show "
         "| fence [--probe] [--approved <표> [--only <번호,…>] [--seen-blocked]] [--project DIR] "
         "| allowed --project DIR | allow test --project DIR --cmd '<명령>' [--secs <10–600>] "
         "| allow no-test|run --project DIR | allow drop test|no-test|run --project DIR "
         "(pull·record·read-diff·accept-read·self는 --repo DIR도 받음)")


def _find_repo(cfg, here, arg, fallback, env=None):
    """--repo가 있으면 그 폴더(git 맨 위이고 devkit이어야 함), 없으면 마켓 줄의 길(fallback이면 here도). 못 찾으면 None."""
    if arg is not None:
        p = os.path.abspath(arg)
        rc, top = _git(p, "rev-parse", "--show-toplevel", env_extra=env)
        top = top.strip()
        if rc == 0 and top != "" and os.path.realpath(top) == os.path.realpath(p) and _is_devkit(top):
            return Path(top)
        return None
    return repo_of(cfg, here, env, fallback=fallback)


def _track(repo, env):
    """(원격 이름, 윗줄 가지 이름, 막는 까닭). 까닭이 None이면 main 가지에서 윗줄 가지를 따라가는 중."""
    rc, br = _git(repo, "symbolic-ref", "-q", "--short", "HEAD", env_extra=env)
    if rc != 0 or br.strip() != "main":
        return (None, None, "main 가지가 아니거나 가지에서 떨어져 있음")
    rc, up = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", env_extra=env)
    up = up.strip()
    if rc != 0 or up == "":
        return (None, None, "윗줄 가지(따라가는 원격 가지)가 없음")
    rc, rem = _git(repo, "config", "--get", "branch.main.remote", env_extra=env)
    rem = rem.strip()
    if rc != 0 or RE_REMOTE.fullmatch(rem) is None:
        return (None, None, "원격 이름을 알 수 없음")
    return (rem, up, None)


def _count(repo, env, rng):
    rc, out = _git(repo, "rev-list", "--count", rng, env_extra=env)
    out = out.strip()
    return int(out) if rc == 0 and out.isdigit() else None


def _rev(repo, env, name):
    rc, out = _git(repo, "rev-parse", name, env_extra=env)
    return out.strip() if rc == 0 else None


def _switch_on(repo, env):
    rc, out = _git(repo, "config", "--local", "--type=bool", "--get", "devkit.autopush", env_extra=env)
    return rc == 0 and out.strip() == "true"


def _is_hook_code(name):
    return name.startswith(HOOK_PREFIXES) or name in HOOK_FILES


def _file_lines(names):
    """원격에서 온 파일 이름 가운데 안전한 꼴만 그대로 보인다. 나머지는 개수로만 묶는다."""
    ok = sorted((n for n in names if RE_SHOWN_NAME.fullmatch(n)), key=lambda n: (not _is_hook_code(n), n))
    bad = [n for n in names if not RE_SHOWN_NAME.fullmatch(n)]
    lines = [("[훅 코드] " if _is_hook_code(n) else "- ") + n for n in ok[:MAX_SHOWN]]
    if len(ok) > MAX_SHOWN:
        lines.append("(그 밖 파일 %d개는 줄여서 보이지 않음)" % (len(ok) - MAX_SHOWN))
    if bad:
        lines.append(("[훅 코드] " if any(_is_hook_code(n) for n in bad) else "") + "(이름을 보일 수 없는 파일 %d개)" % len(bad))
    return lines


def _json_at(repo, env, spec):
    rc, raw = _git(repo, "show", spec, env_extra=env)
    if rc != 0:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def pull(repo, approved=None, env=None):
    """(rc, 글). 원격이 앞선 만큼을 fast-forward로만 당긴다. 보인 것과 합친 것은 같은 U다."""
    approved_pair = None
    if approved is not None:
        m = RE_APPROVED_PULL.fullmatch(approved)
        if m is None:
            return (1, "--approved는 <원격 커밋>:<내 자리 커밋> 꼴이어야 합니다 — doctor.py pull이 보이는 줄을 그대로 쓴다")
        approved_pair = (m.group(1), m.group(2))
    remote, up, problem = _track(repo, env)
    if problem is not None:
        return (1, "당기지 않습니다: " + problem)
    rc, st = _git(repo, "status", "--porcelain", env_extra=env)
    if rc != 0:
        return (1, "당기지 않습니다: 작업 폴더 상태를 읽지 못했습니다")
    if st.strip() != "":
        return (1, "당기지 않습니다: 작업 폴더에 고친 파일이나 새 파일이 있습니다")
    rc, _o = _git(repo, "fetch", "--quiet", remote, env_extra=env)
    if rc != 0:
        return (1, "원격에서 받지 못했습니다")
    u = _rev(repo, env, "@{u}")
    if u is None or RE_HEX40.fullmatch(u) is None:
        return (1, "당기지 않습니다: 윗줄 가지의 커밋을 읽지 못했습니다")
    ahead = _count(repo, env, u + "..HEAD")
    if ahead != 0:
        return (1, "당기지 않습니다: 로컬에 원격에 없는 커밋이 있거나 세지 못했습니다")
    behind = _count(repo, env, "HEAD.." + u)
    if behind is None:
        return (1, "당기지 않습니다: 뒤처진 수를 세지 못했습니다")
    if behind == 0:
        return (0, "뒤진 것 없음")
    h = _rev(repo, env, "HEAD")
    if h is None or RE_HEX40.fullmatch(h) is None:
        return (1, "당기지 않습니다: 내 자리의 커밋을 읽지 못했습니다")
    if approved_pair is not None and approved_pair != (u, h):
        return (1, "보인 뒤에 원격이나 내 자리가 바뀌었습니다")
    rc, raw = _git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD.." + u, "--", env_extra=env)
    if rc != 0:
        return (1, "당기지 않습니다: 바뀐 파일을 읽지 못했습니다")
    names = [n for n in raw.split("\0") if n != ""]
    go = False
    if names == [TOOLS_REL]:
        go = facts_only(_json_at(repo, env, "HEAD:" + TOOLS_REL), _json_at(repo, env, u + ":" + TOOLS_REL))
    if not go and approved is None:
        lines = ["원격이 %d 커밋 앞서 있고 아래 파일이 바뀝니다(승인이 필요함)" % behind]
        lines.extend(_file_lines(names) or ["(바뀐 파일 없음)"])
        lines.append("승인되면: doctor.py pull --approved " + u + ":" + h)
        return (2, "\n".join(lines))
    rc, _o = _git(repo, "merge", "--ff-only", u, env_extra=env)
    if rc != 0 or _rev(repo, env, "HEAD") != u:
        return (1, "합치지 못했습니다(fast-forward가 아님)")
    return (0, "당겼습니다: %s까지 %d 커밋" % (_short(u), behind))


# ----- record -----

RE_PLAIN_VERSION = re.compile(r"[0-9]+(\.[0-9]+)+")
SKIP_LOWER = "적지 않음: %s — 이 PC의 깔린 판 %s가 적힌 판 %s보다 낮습니다"


def _lower_version(installed, written):
    """깔린 판이 적힌 판보다 낮으면 참. 둘 다 ASCII 숫자 덩이를 점으로 이은 꼴일 때만 견주고(짧은 쪽은 0으로 채움), 아니면 거짓(견줄 수 없음)."""
    if RE_PLAIN_VERSION.fullmatch(installed) is None or RE_PLAIN_VERSION.fullmatch(written) is None:
        return False
    a = [int(x) for x in installed.split(".")]
    b = [int(x) for x in written.split(".")]
    n = max(len(a), len(b))
    a += [0] * (n - len(a))
    b += [0] * (n - len(b))
    return tuple(a) < tuple(b)


def plan_record(data, cfg, project, home, today, skipped=None):
    """새 목록(dict) 또는 None(바꿀 것 없음). skill 도구만: 깔린 기록이 있고 상태가 ok이며
    (판, 커밋)이 확인한 것과 다르면 (checked_version, checked_commit, checked_on)을 (판, 커밋, today)로. read·agent 도구는 건드리지 않는다.
    깔린 판이 적힌 판보다 낮으면 적지 않고 skipped(목록이면)에 (도구, 깔린 판, 적힌 판)을 더한다."""
    c = _conduct()
    new = json.loads(json.dumps(data))
    changed = False
    for t in new["tools"]:
        if t["call"] != "skill" or t["plugin"] == "":
            continue
        kind, _line = c.tool_status(t, None if cfg is None else Path(cfg), Path(project), None if home is None else Path(home))
        if kind != "ok":
            continue
        rec = c.pick(_installed_records(c, cfg, t["plugin"]), Path(project))
        if rec is None:
            continue
        ver = _str(rec.get("version"))
        sha = _str(rec.get("gitCommitSha"))
        if ver == "" or RE_VERSION.fullmatch(ver) is None or not (sha == "" or RE_COMMIT.fullmatch(sha)):
            continue
        if _lower_version(ver, t["checked_version"]):
            if skipped is not None:
                skipped.append((t["id"], ver, t["checked_version"]))
            continue
        if sha == "" and ver == t["checked_version"]:
            continue
        same_commit = sha == t["checked_commit"] or (t["checked_commit"] != "" and sha.startswith(t["checked_commit"]))
        if ver == t["checked_version"] and same_commit:
            continue
        t["checked_version"], t["checked_commit"], t["checked_on"] = ver, sha, today
        changed = True
    return new if changed else None


def _change_lines(old, new):
    out = []
    for a, b in zip(old["tools"], new["tools"]):
        if a != b:
            out.append("- %s: 판 %s → %s · 커밋 %s → %s · 확인한 날 %s → %s" % (
                a["id"], a["checked_version"] or "-", b["checked_version"] or "-", _short(a["checked_commit"]) or "-",
                _short(b["checked_commit"]) or "-", a["checked_on"], b["checked_on"]))
    return out


def _write_whole(path, data):
    """같은 폴더의 임시 파일에 쓰고 os.replace로 바꾼다. 실패하면 그 임시 파일만 지우고 OSError를 다시 올린다."""
    path = Path(path)
    tmp = path.with_name("%s.tmp-%d" % (path.name, os.getpid()))
    try:
        tmp.write_bytes(data)
        os.replace(str(tmp), str(path))
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _restore(path, old_bytes):
    try:
        _write_whole(path, old_bytes)
        return True
    except OSError:
        return False


def _swap_tools(path, old_bytes, new_data, verify):
    """새 목록을 쓰고 다시 읽어 verify(읽은 것)가 참이어야 둔다. 아니면 고치기 전 바이트로 되돌리고 False."""
    new_bytes = (json.dumps(new_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        _write_whole(path, new_bytes)
    except OSError:
        _restore(path, old_bytes)
        return False
    again = load_tools(path)
    if again is not None and again == new_data and check_shape(again) == [] and verify(again):
        return True
    _restore(path, old_bytes)
    return False


def write_record(repo, new_data, env=None):
    """(rc, 글). 사실 칸만 바뀐 새 목록을 kit/tools.json에 쓰고 그 파일만 커밋한다. 푸시는 조건이 다 참일 때만."""
    repo = Path(repo)
    path = repo / "kit" / "tools.json"
    problems = check_shape(new_data)
    if problems:
        return (1, "새 목록의 모양이 틀려 쓰지 않습니다: %s" % problems[0])
    try:
        old_bytes = path.read_bytes()
    except OSError:
        return (1, "kit/tools.json을 읽지 못했습니다")
    old = load_tools(path)
    base = _json_at(repo, env, "HEAD:" + TOOLS_REL)
    if old is None or base is None or not facts_only(base, new_data):
        return (1, "확인한 판 칸 밖이 바뀌거나 목록을 읽지 못해 쓰지 않습니다")
    new_bytes = (json.dumps(new_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if new_bytes == old_bytes:
        return (0, "적을 것 없음")
    shown = ["바뀔 칸(쓰지 않았음):"] + _change_lines(old, new_data)

    def stop(why):
        return (1, "\n".join(["적지 않습니다: " + why] + shown))

    rc, _o = _git(repo, "diff", "--quiet", "HEAD", "--", TOOLS_REL, env_extra=env)
    rc2, _o = _git(repo, "diff", "--cached", "--quiet", "--", TOOLS_REL, env_extra=env)
    if rc != 0 or rc2 != 0:
        return stop("kit/tools.json에 커밋하지 않은 손질이 있습니다")
    remote, up, problem = _track(repo, env)
    if problem is not None:
        return stop(problem)
    if not _switch_on(repo, env):
        return stop("자동 올리기 스위치(devkit.autopush)가 꺼져 있습니다")
    rc, _o = _git(repo, "fetch", "--quiet", remote, env_extra=env)
    if rc != 0:
        return stop("원격에서 받지 못했습니다")
    if _count(repo, env, "HEAD..@{u}") != 0:
        return stop("원격이 앞서 있거나 갈라졌습니다")
    before = _rev(repo, env, "HEAD")
    if not _swap_tools(path, old_bytes, new_data, lambda again: facts_only(base, again)):
        return (1, "쓴 뒤의 확인이 맞지 않아 되돌렸습니다")
    rc, _o = _git(repo, "commit", "--only", "-m", COMMIT_MSG, "--", TOOLS_REL, env_extra=env)
    if rc != 0:
        if _rev(repo, env, "HEAD") == before:
            _restore(path, old_bytes)
            return (1, "커밋하지 못했습니다 — 파일을 되돌렸습니다")
        return (1, "커밋 결과를 알 수 없습니다 — 손으로 보세요")
    rc, files = _git(repo, "show", "--name-only", "--format=", "HEAD", env_extra=env)
    if rc != 0 or [x for x in files.splitlines() if x] != [TOOLS_REL]:
        return (1, "커밋에 다른 파일이 들었습니다 — 손으로 보세요")
    lines = ["커밋했습니다: %s" % _short(_rev(repo, env, "HEAD") or "")] + _change_lines(old, new_data)
    if not facts_only(_json_at(repo, env, "HEAD~1:" + TOOLS_REL), _json_at(repo, env, "HEAD:" + TOOLS_REL)):
        lines.append("푸시하지 않았습니다: 커밋에 사실 칸 밖이 바뀜")
        return (1, "\n".join(lines))
    why = None
    if not _switch_on(repo, env):
        why = "스위치가 꺼져 있음"
    elif _count(repo, env, "HEAD..@{u}") != 0:
        why = "원격이 앞서 있음"
    elif _count(repo, env, "@{u}..HEAD") != 1:
        why = "로컬에 밀지 않은 커밋이 이미 있어 사용자 커밋을 같이 밀지 않음"
    elif _rev(repo, env, "HEAD~1") is None or _rev(repo, env, "HEAD~1") != _rev(repo, env, "@{u}"):
        why = "바로 앞 커밋이 윗줄 가지와 다름"
    elif up != remote + "/main":
        why = "윗줄 가지 이름이 %s/main이 아님" % remote
    if why is not None:
        lines.append("푸시하지 않았습니다: " + why)
        return (0, "\n".join(lines))
    rc, _o = _git(repo, "push", remote, "HEAD:main", env_extra=env)
    if rc != 0:
        lines.append("푸시하지 못했습니다 — 커밋은 로컬에 남았습니다")
        return (1, "\n".join(lines))
    lines.append("푸시했습니다: %s/main" % remote)
    return (0, "\n".join(lines))


# ----- 따라 읽는 도구 -----

def _read_tool(data, tool_id):
    for t in data["tools"]:
        if t["id"] == tool_id and t["call"] == "read":
            return t
    return None


MARKET_LIST = ".claude-plugin/marketplace.json"


def _pack_root(loc, commit, plugin_name, env):
    """그 커밋의 마켓 목록 파일에서 plugin_name 항목의 `./<폴더>`를 읽어 <폴더>를 돌려준다. 읽지 못하거나 상대 길이 아니거나 저장소 뿌리거나 길에 빈 조각 · `.` · `..` · `\\`가 있으면 None."""
    rc, raw = _git(loc, "show", commit + ":" + MARKET_LIST, env_extra=env)
    if rc != 0:
        return None
    try:
        data = json.loads(raw)
        item = next(x for x in data["plugins"] if isinstance(x, dict) and x.get("name") == plugin_name)
        source = item["source"]
    except (ValueError, KeyError, TypeError, StopIteration):
        return None
    if not isinstance(source, str) or not source.startswith("./") or "\\" in source:
        return None
    pieces = source[2:].rstrip("/").split("/")
    if any(x in ("", ".", "..") for x in pieces):      # 빈 조각 · `.` · `..`이 하나라도 있으면 읽지 못한 것으로 친다 — 더 보이는 쪽(저장소 전체)으로 물러선다
        return None
    return "/".join(pieces)


def _read_numbers(cfg, tool, rec, env):
    """(바뀐 파일 수, 절차 파일의 바뀐 줄 수, hooks/ 아래 바뀜, 덧붙일 글) — 앞 셋은 숫자·글 또는 None(셀 수 없음).
    마켓 목록 파일에서 이 꾸러미의 폴더를 읽으면 그 폴더 아래만 센다(저장소 하나에 꾸러미가 여럿일 때 남의 꾸러미 몫을 세지 않는다)."""
    c = _conduct()
    none3 = (None, None, None, None)
    new = rec.get("gitCommitSha")
    old = tool["checked_commit"]
    if not isinstance(new, str) or RE_HEX40.fullmatch(new) is None or RE_COMMIT.fullmatch(old) is None:
        return none3
    state, data = c.read_json(Path(cfg) / "plugins" / "known_marketplaces.json")
    name = tool["plugin"].split("@", 1)[1] if "@" in tool["plugin"] else ""
    line = data.get(name) if state == "ok" and isinstance(data, dict) else None
    loc = line.get("installLocation") if isinstance(line, dict) else None
    if not isinstance(loc, str) or not os.path.isabs(loc) or not os.path.isdir(loc):
        return none3
    rc, top = _git(loc, "rev-parse", "--show-toplevel", env_extra=env)
    if rc != 0 or os.path.realpath(top.strip()) != os.path.realpath(loc):
        return none3
    rc, raw = _git(loc, "diff", "--numstat", "-z", "--no-renames", old + ".." + new, "--", env_extra=env)
    if rc != 0:
        return none3
    entries = []
    for e in raw.split("\0"):
        parts = e.split("\t", 2)
        if len(parts) == 3:
            entries.append(parts)
    # 그 꾸러미의 폴더를 마켓 목록 파일에서 읽어 거기 아래만 센다(읽지 못하면 저장소 전체를 세고 그렇게 셌다고 적는다)
    root = _pack_root(loc, new, tool["plugin"].split("@", 1)[0], env)
    if root is None:
        note = "- 저장소 전체를 셌다(마켓 목록 파일에서 이 꾸러미의 폴더를 읽지 못함)"
    else:
        listed = any(p == MARKET_LIST for _a, _d, p in entries)
        entries = [x for x in entries if x[2] == root or x[2].startswith(root + "/")]
        note = "- 마켓 목록 파일(%s) 바뀜: %s" % (MARKET_LIST, "있음" if listed else "없음")
    lines = 0
    for rel in tool["read"]:
        for a, d, p in entries:
            if p == rel or p.endswith("/" + rel):
                if lines is not None and a.isdigit() and d.isdigit():
                    lines += int(a) + int(d)
                else:
                    lines = None
    if root is None:
        hooks = any(p.startswith("hooks/") or "/hooks/" in p for _a, _d, p in entries)
    else:
        hooks = any(p.startswith(root + "/hooks/") for _a, _d, p in entries)
    return (len(entries), lines, "있음" if hooks else "없음", note)


def _read_state(cfg, project, home, tool):
    """(kind, 깔린 기록 또는 None, 현재 지문 dict 또는 None)."""
    c = _conduct()
    kind, _line = c.tool_status(tool, Path(cfg), Path(project), None if home is None else Path(home))
    rec = c.pick(_installed_records(c, cfg, tool["plugin"]), Path(project))
    prints = None
    if rec is not None and isinstance(rec.get("installPath"), str):
        real = os.path.realpath(rec["installPath"])
        prints = {}
        for rel in tool["read"]:
            try:
                prints[rel] = c.sha256_file(os.path.join(real, rel))
            except OSError:
                prints[rel] = None
    return (kind, rec, prints)


def _installed_hooks(install_path):
    """(hooks/hooks.json, 훅 선언) — 깔린 판을 그대로 본 값, 각각 있음|없음|읽지 못함. 읽기만 한다.
    install_path가 글이 아니거나 절대 길이 아니거나 폴더가 아니면 둘 다 읽지 못함. 받은 길 그대로(realpath 안 함)."""
    bad = ("읽지 못함", "읽지 못함")
    try:
        if not isinstance(install_path, str) or not os.path.isabs(install_path) or not os.path.isdir(install_path):
            return bad
        hj = os.path.join(install_path, "hooks", "hooks.json")
        if os.path.isfile(hj):
            hooks_json = "있음"
        elif not os.path.exists(hj):
            hooks_json = "없음"
        else:
            hooks_json = "읽지 못함"
    except (OSError, ValueError):
        return bad
    state, data = _conduct().read_json(Path(install_path) / ".claude-plugin" / "plugin.json")
    if state == "none":
        decl = "없음"
    elif state == "bad" or not isinstance(data, dict):
        decl = "읽지 못함"
    else:
        decl = "있음" if "hooks" in data else "없음"
    return (hooks_json, decl)


def read_diff(cfg, project, home, repo, tool_id, env=None):
    """(rc, 글). read 도구가 drift일 때 승인 화면의 재료. 아무것도 쓰지 않는다."""
    data = load_tools(Path(repo) / "kit" / "tools.json")
    if data is None or check_shape(data):
        return (1, "도구 목록을 읽지 못하거나 꼴이 틀립니다")
    tool = _read_tool(data, tool_id)
    if tool is None:
        return (1, "따라 읽는(read) 도구가 아니거나 없는 id입니다: %s" % tool_id)
    kind, rec, prints = _read_state(cfg, project, home, tool)
    if kind == "ok":
        return (0, "%s: 확인한 판과 같음 — 따라 읽을 것이 없습니다" % tool_id)
    if kind != "drift" or rec is None:
        return (1, "%s: 상태가 %s라 보일 것이 없습니다" % (tool_id, kind))
    files, lines, hooks, note = _read_numbers(cfg, tool, rec, env)

    def n(x, unit=""):
        return "셀 수 없음" if x is None else "%s%s" % (x, unit)

    new = rec.get("gitCommitSha")
    lines_out = ["%s: 읽는 절차 파일이 확인한 판과 다름" % tool_id,
                 "- 확인한 커밋 %s → 깔린 커밋 %s" % (_short(tool["checked_commit"]) or "-", _short(new) if isinstance(new, str) and new else "-"),
                 "- 바뀐 파일 수: " + n(files),
                 "- 절차 파일에서 바뀐 줄 수: " + n(lines),
                 "- hooks/ 아래 바뀐 것: " + n(hooks)]
    if note is not None:
        lines_out.append(note)
    if files is None and lines is None and hooks is None:
        hooks_json, decl = _installed_hooks(rec.get("installPath"))
        lines_out += ["- 앞 판과 견줄 수 없어 깔린 판을 그대로 봄:",
                      "- 깔린 판의 hooks/hooks.json: " + hooks_json,
                      "- 깔린 판의 훅 선언(.claude-plugin/plugin.json의 hooks 칸): " + decl,
                      "- (알림) 훅은 마켓 항목에서도 선언될 수 있습니다 — 여기서는 보지 않았습니다"]
    for rel in tool["read"]:
        got = (prints or {}).get(rel)
        lines_out.append("- 지문 %s: %s" % (rel, "읽을 수 없음" if got is None else ("맞음" if got == tool["read_sha256"].get(rel) else "다름")))
    if not isinstance(new, str) or RE_HEX40.fullmatch(new) is None:
        lines_out.append("깔린 기록에 40자 커밋이 없어 적을 수 없습니다")
        return (1, "\n".join(lines_out))
    lines_out.append("승인되면: doctor.py accept-read %s --commit %s" % (tool_id, new))
    return (2, "\n".join(lines_out))


def accept_read(repo, cfg, project, home, tool_id, commit, today, env=None):
    """(rc, 글). 승인 뒤: 깔린 기록의 커밋이 commit일 때만 그 도구의 확인한 판·커밋·날과 지문을 적는다. 커밋하지 않는다."""
    if RE_HEX40.fullmatch(commit) is None:
        return (1, "--commit은 40자 커밋이어야 합니다")
    path = Path(repo) / "kit" / "tools.json"
    try:
        old_bytes = path.read_bytes()
    except OSError:
        return (1, "kit/tools.json을 읽지 못했습니다")
    data = load_tools(path)
    if data is None or check_shape(data):
        return (1, "도구 목록을 읽지 못하거나 꼴이 틀립니다")
    tool = _read_tool(data, tool_id)
    if tool is None:
        return (1, "따라 읽는(read) 도구가 아니거나 없는 id입니다: %s" % tool_id)
    kind, rec, prints = _read_state(cfg, project, home, tool)
    if kind == "ok":
        return (0, "적을 것 없음 — %s는 확인한 판과 같습니다" % tool_id)
    if kind != "drift" or rec is None or prints is None:
        return (1, "%s: 상태가 %s라 적지 않습니다" % (tool_id, kind))
    if rec.get("gitCommitSha") != commit:
        return (1, "깔린 기록의 커밋이 승인한 커밋과 다릅니다 — 적지 않습니다")
    ver = _str(rec.get("version"))
    if ver == "" or RE_VERSION.fullmatch(ver) is None or any(v is None for v in prints.values()):
        return (1, "깔린 판이나 파일을 읽지 못해 적지 않습니다")
    new = json.loads(json.dumps(data))
    nt = _read_tool(new, tool_id)
    nt["checked_version"], nt["checked_commit"], nt["checked_on"] = ver, commit, today
    nt["read_sha256"] = {k: prints[k] for k in tool["read_sha256"]}
    if check_shape(new):
        return (1, "새 목록의 모양이 틀려 적지 않습니다")
    mine = set(CHECKED) | {"read_sha256"}

    def only_mine(x):
        if len(x["tools"]) != len(data["tools"]):
            return False
        for a, b in zip(data["tools"], x["tools"]):
            if a["id"] != b["id"]:
                return False
            if a["id"] == tool_id:
                if {k: v for k, v in a.items() if k not in mine} != {k: v for k, v in b.items() if k not in mine}:
                    return False
            elif a != b:
                return False
        return True

    if not only_mine(new):
        return (1, "그 도구의 그 칸들 밖이 바뀌어 적지 않습니다")
    if not _swap_tools(path, old_bytes, new, only_mine):
        return (1, "쓴 뒤의 확인이 맞지 않아 되돌렸습니다")
    return (0, "%s: 확인한 판 %s · 커밋 %s · %s 와 지문을 적었습니다(커밋하지 않았습니다)" % (tool_id, ver, _short(commit), today))


# ----- self -----

def _update_cmd(r):
    cmd = "claude plugin update devkit@devkit --scope %s" % r["scope"]
    if r["scope"] in ("local", "project"):
        cmd += "   (%s에서)" % (r["project"] or "그 프로젝트 폴더")
    return cmd


def self_check(cfg, project, here, home=None, env=None, repo=None):
    """(rc, 글). 깔린 devkit 기록마다: in-place는 IN_PLACE_LIVE가 참이고 판이 같을 때만 새 대화부터 적용(rc 0),
    그 밖(IN_PLACE_LIVE가 거짓이거나 판이 다름)은 update 명령을 찍는다(rc 2). 저장소 판을 못 읽으면 명령 없이 멈춘다(rc 1).
    copy는 kit/에 커밋하지 않은 것이 없을 때만 update 명령(rc 2), 있으면 rc 1. 범위를 넓히는 명령은 찍지 않는다."""
    me = self_state(cfg, project, here, home, env)
    if repo is None and me["repo"] is not None:
        repo = Path(me["repo"])
    ver = _plugin_version(Path(repo) / "kit") if repo is not None else me["repo_version"]
    if not me["records"]:
        return (0, "깔린 devkit 기록이 없습니다")
    lines = []
    rcs = []
    dirty = None
    for r in me["records"]:
        tag = "devkit %s 범위(판 %s · %s)" % (r["scope"], r["version"] or "?", r["where"])
        if r["gone"]:
            lines.append("%s: 프로젝트 폴더가 없어져 건드리지 않습니다" % tag)
            continue
        if r["where"] == "in-place":
            if ver == "":
                lines.append("%s: 저장소의 판을 읽지 못했습니다 — 깔린 것이 도는지 말할 수 없습니다"
                             "(`kit/.claude-plugin/plugin.json`을 보세요)" % tag)
                rcs.append(1)
                continue
            same = r["version"] == ver
            if IN_PLACE_LIVE and same:
                lines.append("%s: 새 대화부터 적용됩니다" % tag)
                rcs.append(0)
                continue
            if IN_PLACE_LIVE:
                lines.append("%s: 새 대화부터 적용됩니다(저장소 판 %s와 달라 올리기도 권합니다)" % (tag, ver))
            else:
                lines.append("%s: 적용 여부를 확인하지 못했습니다 — 마켓 폴더에서 바로 도는 Claude Code면 새 대화부터 적용되고, "
                             "사본에서 도는 판이면 판 번호를 올린 뒤 아래 명령을 쳐야 반영됩니다" % tag)
            lines.append(_update_cmd(r))
            rcs.append(2)
            continue
        if dirty is None:
            if repo is None:
                dirty = True
            else:
                rc, st = _git(repo, "status", "--porcelain", "--", "kit", env_extra=env)
                dirty = rc != 0 or st.strip() != ""
        if dirty:
            lines.append("%s: `kit/`에 커밋하지 않은 것이 있어 올리지 않습니다" % tag)
            rcs.append(1)
        else:
            lines.append("%s: 사본이라 올려야 적용됩니다" % tag)
            lines.append(_update_cmd(r))
            rcs.append(2)
    rc = 1 if 1 in rcs else (2 if 2 in rcs else 0)
    if repo is not None and any(r["where"] == "in-place" and not r["gone"] for r in me["records"]):
        st_rc, st = _git(repo, "status", "--porcelain", "--", "kit", env_extra=env)
        if st_rc == 0 and st.strip() != "":
            lines.append("(알림) kit/에 커밋하지 않은 것이 있습니다 — 그 자리에서 읽는 설치라 그 고침도 새 대화부터 돕니다")
    return (rc, "\n".join(lines))


def self_after(cfg, scope, project, home, repo):
    """(rc, 글). 올린 뒤: 그 범위(와 local·project면 그 프로젝트)에 닿는 devkit 기록이 있는지 본다."""
    c = _conduct()
    for rec in _installed_records(c, cfg, "devkit@devkit"):
        if isinstance(rec, dict) and rec.get("scope") == scope and c.reaches(rec, Path(project)):
            return (0, "devkit이 그대로 있습니다")
    shown = _shown(repo, home) if repo is not None else None
    lines = ["devkit이 빠졌습니다 — 비밀값 거르기와 끝내기 전 점검이 꺼져 있습니다",
             "python3 %s/kit/install.py --scope %s" % (shown or "<devkit 저장소>", scope)]
    if scope in ("local", "project"):
        lines.append("(그 프로젝트 폴더 %s 에서 돌립니다)" % (_shown(project, home) or c.tail_path(Path(project)) or "자리를 보일 수 없음"))
    return (1, "\n".join(lines))


# ----- note: 프로젝트 폴더 CLAUDE.local.md의 두 줄(승인받은 때만 · 쓰는 곳은 이 파일과 git의 이 PC용 제외 목록뿐) -----

NOTE_BEGIN = "<!-- devkit:begin -->"
NOTE_END = "<!-- devkit:end -->"
NOTE_LINES = ("이 프로젝트에서 어느 도구를 부를지는 devkit 상황표가 정한다.",
              "effort-router는 devkit 상황표가 부를 때만 돈다.")
NOTE_WARN = "effort-router의 늘 발동을 이 프로젝트에서 멈춥니다"
NOTE_FILE = "CLAUDE.local.md"
# 지난 판들이 넣던 본문의 지문 · 문구를 바꾸면 옛 값을 지우지 않고 앞에 더한다
PAST_BODIES_SHA256 = ("095ee758da5459232d48cce00ba15ea7f50c87b58eb131f2fe8d040c5f63cc03",)
DISABLE_HINT = "claude plugin disable superpowers@claude-plugins-official --scope local"
RE_NOTE_LINE = re.compile(r"[^\r\n]*(?:\r\n|\n|\r)|[^\r\n]+")


def note_root(project):
    return Path(project)


MSG_HOME = "홈 폴더에는 넣지 않습니다 — 모든 프로젝트에 읽힙니다"


def _note_home():
    try:
        h = _conduct().home_dir(os.environ)
    except Exception:
        h = None
    return h if h is not None else Path(os.path.expanduser("~"))


def note_body_sha(lines):
    """표시 줄 사이의 줄들(줄 끝 없는 글 목록)을 BOM·CRLF·CR을 고른 뒤 "\\n"으로 잇고 끝에 "\\n"을 붙여 잰 sha256."""
    norm = []
    for l in lines:
        l = l.lstrip("\ufeff").rstrip("\r\n")
        norm.append(l.replace("\r\n", "\n").replace("\r", "\n"))
    return hashlib.sha256(("\n".join(norm) + "\n").encode("utf-8", "surrogateescape")).hexdigest()


def _note_pieces(text):
    """[(줄 글, 줄 끝)] — \\r\\n · \\n · \\r만 줄 끝으로 본다(이어 붙이면 text 그대로)."""
    out = []
    for m in RE_NOTE_LINE.finditer(text):
        s = m.group(0)
        t = "\r\n" if s.endswith("\r\n") else ("\n" if s.endswith("\n") else ("\r" if s.endswith("\r") else ""))
        out.append((s[:len(s) - len(t)], t))
    return out


def find_note(text):
    """(시작 줄 번호, 끝 줄 번호) · 표시가 없으면 None · 짝이 안 맞거나 둘 이상이거나 표시 줄이 다른 글과 섞였으면 "broken"."""
    begins = []
    ends = []
    for i, (c, _t) in enumerate(_note_pieces(text)):
        if i == 0:
            c = c.lstrip("\ufeff")
        for mark, acc in ((NOTE_BEGIN, begins), (NOTE_END, ends)):
            if mark in c:
                if c.strip() != mark:
                    return "broken"
                acc.append(i)
    if not begins and not ends:
        return None
    if len(begins) == 1 and len(ends) == 1 and begins[0] < ends[0]:
        return (begins[0], ends[0])
    return "broken"


def _note_block(eol):
    return eol.join([NOTE_BEGIN] + list(NOTE_LINES) + [NOTE_END]) + eol


def _note_sha_of(pieces, span):
    return note_body_sha([c for c, _t in pieces[span[0] + 1:span[1]]])


def _note_exclude(path, line):
    """git의 이 PC용 제외 목록(path)에 줄(글) 하나가 있게 한다(work.py `_exclude`의 몸통 · 줄만 다름).

    값(dict): ok 있게 됐는가 · path · added 이번에 붙였나 · before 붙이기 전 바이트(파일이 없었으면 None) ·
    appended 이번에 붙인 바이트(앞에 붙인 줄바꿈까지) · made_info 위 폴더를 이번에 만들었나. path가 None이면 ok 거짓.
    쓰다 OSError면 ok 거짓이고 이번에 만든 빈 폴더는 지운다."""
    ex = {"ok": False, "path": path, "added": False, "before": None, "appended": b"", "made_info": False}
    if path is None:
        return ex
    path = Path(path)
    want = line.encode("utf-8")
    made = False
    try:
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            data = None
        ex["before"] = data
        cur = data or b""
        if want in [x.rstrip(b"\r") for x in cur.split(b"\n")]:
            ex["ok"] = True
            return ex
        if not path.parent.is_dir():
            path.parent.mkdir(parents=True, exist_ok=True)
            made = True
        add = (b"" if not cur or cur.endswith(b"\n") else b"\n") + want + b"\n"
        with open(str(path), "ab") as f:
            f.write(add)
        ex.update({"ok": True, "added": True, "appended": add, "made_info": made})
        return ex
    except OSError:
        if made:
            try:
                os.rmdir(str(path.parent))
            except OSError:
                pass
        return ex


def _note_undo(ex, note_path, note_before):
    """_note_exclude가 이번에 붙인 줄을 도로 뺀다 — 제외 목록의 지금 바이트가 (붙이기 전 + 붙인 것)이고
    note_path의 지금 바이트(없으면 None)가 note_before와 같을 때만. 모든 OSError를 삼킨다."""
    try:
        if not ex.get("added"):
            return
        path = Path(ex["path"])
        want = (ex["before"] or b"") + ex["appended"]
        try:
            if path.read_bytes() != want:
                return
        except OSError:
            return
        try:
            now = Path(note_path).read_bytes()
        except FileNotFoundError:
            now = None
        if now != note_before:
            return
        if ex["before"] is None:
            path.unlink()
        else:
            path.write_bytes(ex["before"])
        if ex["made_info"]:
            try:
                os.rmdir(str(path.parent))
            except OSError:
                pass
    except OSError:
        pass


def _note_agents_only(root):
    return (root / "AGENTS.md").exists() and not (root / "CLAUDE.md").exists() and not (root / NOTE_FILE).exists()


MSG_AGENTS = ("이 프로젝트에는 `AGENTS.md`만 있고 `CLAUDE.md`가 없습니다 — `CLAUDE.local.md`가 생기면 "
              "Claude Code가 `AGENTS.md`를 대신 읽어 주지 않아 넣지 않습니다")


MSG_GIT_UNREADABLE = "git이 이 저장소를 읽지 못해 넣지 않습니다"
MSG_OVERLAP = "바깥 저장소가 이 폴더의 파일을 올려 두고 있어 넣지 않습니다 — 저장소가 겹쳐 있습니다"
MSG_PATTERN = "프로젝트 폴더까지의 길에 git 제외 무늬로 읽히는 글자가 있어 넣지 않습니다"
MSG_TRACKED = "이 파일은 저장소에 올라가 있어 넣지 않습니다"
MSG_EXCLUDE_LINK = "이 PC의 제외 목록이 심볼릭 링크라 넣지 않습니다"


def _note_pattern_char(prefix):
    return any(ch in "*?[\\" or ord(ch) < 0x20 or ord(ch) == 0x7f or ch == "\ufffd" for ch in prefix)


def _note_facts(project, home, env=None):
    """읽기만. 사실을 모은다(설계 5.1 표 1–7 · 첫 거절에서 멈춤).

    열쇠: why 첫 거절 글 또는 None · git git_top(project)가 있는가 · top git 맨 위(Path) 또는 None ·
    prefix 맨 위에서 프로젝트 폴더까지의 길 글(맨 위면 "") · exclude 이 PC용 제외 목록(Path) 또는 None · line 제외 목록에 넣을 줄."""
    c = _conduct()
    project = Path(project)
    f = {"why": None, "git": False, "top": None, "prefix": "", "exclude": None, "line": "/" + NOTE_FILE}
    if not project.is_dir():
        f["why"] = "프로젝트 폴더가 아닙니다"
        return f
    if c.home_or_above(project, home):
        f["why"] = MSG_HOME
        return f
    if c.git_top(project) is None:
        if _note_agents_only(project):
            f["why"] = MSG_AGENTS
        return f
    f["git"] = True
    rc1, out1 = _git(project, "rev-parse", "--show-toplevel", env_extra=env)
    rc2, out2 = _git(project, "rev-parse", "--show-prefix", env_extra=env)
    top = out1.rstrip("\n")
    if rc1 != 0 or rc2 != 0 or not top:
        f["why"] = MSG_GIT_UNREADABLE
        return f
    f["top"] = Path(top)
    prefix = out2.rstrip("\n")
    f["prefix"] = prefix
    f["line"] = "/" + prefix + NOTE_FILE
    outer = c.git_top(Path(top).parent)
    if outer is not None:
        rel = os.path.relpath(os.path.realpath(top), str(outer)).replace(os.sep, "/")
        rc, out = _git(outer, "ls-files", "-s", "-z", "--", rel + "/", env_extra=dict(env or {}, GIT_LITERAL_PATHSPECS="1"))
        if rc != 0:
            f["why"] = MSG_GIT_UNREADABLE
            return f
        # 서브모듈처럼 안쪽 저장소 맨 위 자신의 gitlink 한 줄(mode 160000 · 경로가 rel과 같음)만 세지 않는다 — 그 밖의 항목은 겹침
        # (-z: core.quotePath가 한글 경로를 따옴표로 싸지 않게)
        if any(e and not (e.startswith("160000 ") and e.partition("\t")[2] == rel) for e in out.split("\0")):
            f["why"] = MSG_OVERLAP
            return f
    if _note_pattern_char(prefix):
        f["why"] = MSG_PATTERN
        return f
    if _git(project, "ls-files", "--error-unmatch", NOTE_FILE, env_extra=env)[0] == 0:
        f["why"] = MSG_TRACKED
        return f
    d = os.path.realpath(str(project))
    t = os.path.realpath(top)
    while True:
        if _note_agents_only(Path(d)):
            f["why"] = MSG_AGENTS
            return f
        up = os.path.dirname(d)
        if d == t or up == d:
            break
        d = up
    rc, out = _git(project, "rev-parse", "--git-path", "info/exclude", env_extra=env)
    if rc == 0 and out.strip():
        g = out.rstrip("\n")
        f["exclude"] = Path(g if os.path.isabs(g) else os.path.normpath(os.path.join(os.path.realpath(str(project)), g)))
    return f


def _note_above(project, top):
    """realpath(project)의 윗폴더부터 realpath(top)까지(포함) 올라가며 CLAUDE.local.md에 지금 본문 덩이가 있는 첫 파일의 길(Path) 또는 None. top이 None이면 None."""
    if top is None:
        return None
    try:
        d = os.path.realpath(str(project))
        t = os.path.realpath(str(top))
        want = note_body_sha(list(NOTE_LINES))
        while d != t:
            up = os.path.dirname(d)
            if up == d:
                return None
            d = up
            fp = Path(d) / NOTE_FILE
            data, why = _note_read(fp)
            if data is not None and not why:
                text = data.decode("utf-8", "surrogateescape")
                found = find_note(text)
                if found is not None and found != "broken" and _note_sha_of(_note_pieces(text), found) == want:
                    return fp
        return None
    except Exception:
        return None


def _note_read(path):
    """(바이트, None) · 파일이 없으면 (None, None) · 읽을 수 없거나 보통 파일이 아니면 (None, 까닭)."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        return (None, "%s가 보통 파일이 아니어서 건드리지 않습니다" % NOTE_FILE)
    try:
        return (path.read_bytes(), None)
    except FileNotFoundError:
        return (None, None)
    except OSError:
        return (None, "%s를 읽지 못해 건드리지 않습니다" % NOTE_FILE)


def note_add(project):
    """(rc, 글). 읽기만 하는 거절을 먼저 모두 거친 뒤에만 쓴다: 제외 줄 → 제외가 맞는지 확인 → 파일."""
    project = Path(project)
    home = _note_home()
    f = _note_facts(project, home)
    if f["why"]:
        return (1, f["why"])
    path = project / NOTE_FILE
    data, why = _note_read(path)
    if why:
        return (1, why)
    action = "create"
    pieces = []
    span = None
    if data is not None:
        text = data.decode("utf-8", "surrogateescape")
        found = find_note(text)
        if found == "broken":
            return (1, "%s의 표시(%s · %s)가 짝이 안 맞아 건드리지 않습니다" % (NOTE_FILE, NOTE_BEGIN, NOTE_END))
        pieces = _note_pieces(text)
        if found is None:
            action = "append"
        else:
            span = found
            sha = _note_sha_of(pieces, span)
            if sha == note_body_sha(list(NOTE_LINES)):
                action = "already"
            elif sha in PAST_BODIES_SHA256:
                action = "replace"
            else:
                return (1, "넣어 둔 덩이에 손댄 흔적이 있어 건드리지 않습니다")
    if action != "already":
        a = _note_above(project, f["top"])
        if a is not None:
            return (0, "윗폴더에 이미 있습니다(%s)" % (_shown(a, home) or _conduct().tail_path(a) or "자리를 보일 수 없음"))
    ex = None
    if f["git"]:
        if f["exclude"] is not None and os.path.islink(str(f["exclude"])):
            return (1, MSG_EXCLUDE_LINK)
        ex = _note_exclude(f["exclude"], f["line"])
        if not ex["ok"]:
            return (1, "이 PC의 제외 목록에 적지 못해 넣지 않습니다")
        if action == "already":
            return (0, "이미 있습니다")
        if _git(project, "check-ignore", "-q", NOTE_FILE)[0] != 0:
            _note_undo(ex, path, data)
            return (1, "git이 이 파일을 제외하지 않아 넣지 않습니다")
    elif action == "already":
        return (0, "이미 있습니다")
    try:
        if action == "create":
            path.write_bytes(_note_block("\n").encode("utf-8"))
            return (0, "넣었습니다")
        if action == "append":
            eol = "\r\n" if pieces and pieces[0][1] == "\r\n" else "\n"
            sep = b"" if not data or data.endswith((b"\n", b"\r")) else eol.encode("utf-8")
            with open(str(path), "ab") as fh:
                fh.write(sep + _note_block(eol).encode("utf-8"))
            return (0, "넣었습니다")
        b, e = span
        eol = pieces[b][1]
        bom = "\ufeff" if b == 0 and pieces[b][0].startswith("\ufeff") else ""
        new = "".join(c + t for c, t in pieces[:b]) + bom + _note_block(eol)[:-len(eol)] + pieces[e][1] \
            + "".join(c + t for c, t in pieces[e + 1:])
        path.write_bytes(new.encode("utf-8", "surrogateescape"))
        return (0, "옛 본문을 지금 본문으로 바꿨습니다")
    except OSError:
        if ex is not None:
            _note_undo(ex, path, data)
        return (1, "%s를 쓰지 못했습니다" % NOTE_FILE)


def note_remove(project, past=None):
    """(rc, 글). 넣은 그대로(지금 본문이거나 past의 옛 본문)일 때만 표시 두 줄을 포함한 덩이 줄을 지운다. 파일이 비어도 지우지 않는다."""
    project = Path(project)
    if not project.is_dir():
        return (1, "프로젝트 폴더가 아닙니다")
    if _conduct().home_or_above(project, _note_home()):
        return (1, MSG_HOME)
    past = PAST_BODIES_SHA256 if past is None else past
    path = project / NOTE_FILE
    data, why = _note_read(path)
    if why:
        return (1, why)
    if data is None:
        return (0, "뺄 것이 없습니다")
    text = data.decode("utf-8", "surrogateescape")
    found = find_note(text)
    if found is None:
        return (0, "뺄 것이 없습니다")
    if found == "broken":
        return (1, "%s의 표시(%s · %s)가 짝이 안 맞아 건드리지 않습니다" % (NOTE_FILE, NOTE_BEGIN, NOTE_END))
    pieces = _note_pieces(text)
    sha = _note_sha_of(pieces, found)
    if sha != note_body_sha(list(NOTE_LINES)) and sha not in past:
        return (1, "덩이에 손댄 흔적이 있어 건드리지 않습니다 — 넣은 그대로가 아니면 빼지 않습니다")
    b, e = found
    bom = "\ufeff" if b == 0 and pieces[b][0].startswith("\ufeff") else ""
    new = "".join(c + t for c, t in pieces[:b]) + bom + "".join(c + t for c, t in pieces[e + 1:])
    try:
        path.write_bytes(new.encode("utf-8", "surrogateescape"))
    except OSError:
        return (1, "%s를 쓰지 못했습니다" % NOTE_FILE)
    return (0, "뺐습니다")


MSG_WIDE_NOGIT = "git 저장소가 아닌 폴더"
MSG_WIDE_CHILD = "바로 아래에 다른 git 저장소가 있는 폴더"


def _note_wide(project, git):
    """넓게 읽히는 폴더면 그 까닭 글, 아니면 None. 바로 아래 한 칸만 본다(더 깊이 훑지 않는다). OSError는 None."""
    try:
        if not Path(project).is_dir():
            return None
        if not git:
            return MSG_WIDE_NOGIT
        c = _conduct()
        for name in os.listdir(str(project)):
            if name != ".git" and c.has_git(os.path.join(str(project), name)):
                return MSG_WIDE_CHILD
    except OSError:
        return None
    return None


def note_state(project, home=None, env=None):
    """두 줄의 지금 상태를 값(dict)으로. 읽기만 한다 — 아무것도 쓰지 않는다.

    열쇠: state none·empty·ok·old·touched·blocked·above · why 첫 거절 글 또는 None · shown 넣을(넣은) 자리 글 ·
    git 저장소 안인가 · exclude (제외 목록 자리 글 또는 None, 넣을 줄) 또는 None · wide 넓게 읽히는 까닭 글 또는 None ·
    leak 파일이 있는데 git이 제외하지 않는가 · above_at state가 above일 때 윗폴더 파일 자리 글, 아니면 None."""
    project = Path(project)
    if home is None:
        home = _note_home()
    f = _note_facts(project, home, env)
    path = project / NOTE_FILE
    st = {"state": "none", "why": None, "shown": _shown(path, home), "git": f["git"], "exclude": None,
          "wide": _note_wide(project, f["git"]), "leak": False, "above_at": None}
    if f["git"]:
        st["exclude"] = (_shown(f["exclude"], home) if f["exclude"] else None, f["line"])
    is_file = os.path.isfile(str(path)) and not os.path.islink(str(path))
    if is_file and f["git"] and _git(project, "check-ignore", "-q", NOTE_FILE, env_extra=env)[0] == 1:     # 1만 「제외 안 함」 — 128 · -1은 git이 답하지 못한 것
        st["leak"] = True
    if f["why"]:
        st.update(state="blocked", why=f["why"])
        return st
    data, why = _note_read(path)
    if why:
        st.update(state="blocked", why=why)
        return st
    kind = "none"
    if data is not None:
        text = data.decode("utf-8", "surrogateescape")
        found = find_note(text)
        if found == "broken":
            st.update(state="touched", why="%s의 표시(%s · %s)가 짝이 안 맞아 건드리지 않습니다" % (NOTE_FILE, NOTE_BEGIN, NOTE_END))
            return st
        if found is None:
            kind = "empty"
        else:
            sha = _note_sha_of(_note_pieces(text), found)
            if sha == note_body_sha(list(NOTE_LINES)):
                kind = "ok"
            elif sha in PAST_BODIES_SHA256:
                kind = "old"
            else:
                st.update(state="touched", why="넣어 둔 덩이에 손댄 흔적이 있어 건드리지 않습니다")
                return st
    if kind in ("none", "empty", "old"):             # note_add와 같은 차례: 8 → 윗폴더에 이미 있음 → 9
        a = _note_above(project, f["top"])
        if a is not None:
            st.update(state="above", above_at=_shown(a, home) or _conduct().tail_path(a) or "자리를 보일 수 없음")
            return st
    if f["exclude"] is not None and os.path.islink(str(f["exclude"])):
        st.update(state="blocked", why=MSG_EXCLUDE_LINK)
        return st
    st["state"] = kind
    return st


def note_show(project):
    """넣을 것 · 자리 · 지금 상태를 글로. 아무것도 쓰지 않는다."""
    project = Path(project)
    path = project / NOTE_FILE
    shown = None
    try:
        shown = _shown(path, _conduct().home_dir(os.environ))
    except Exception:
        shown = None
    data, why = _note_read(path)
    reason = None
    if why:
        state = "건드릴 수 없음 — " + why
    elif data is None:
        state = "없음"
    else:
        text = data.decode("utf-8", "surrogateescape")
        found = find_note(text)
        if found is None:
            state = "없음(파일은 있으나 덩이 없음)"
        elif found == "broken":
            state = "손댐(표시가 짝이 안 맞음)"
        else:
            sha = _note_sha_of(_note_pieces(text), found)
            if sha == note_body_sha(list(NOTE_LINES)):
                state = "있음"
            elif sha in PAST_BODIES_SHA256:
                state = "있음(옛 본문 — note add가 지금 본문으로 바꿉니다)"
            else:
                state = "손댐"
    st = note_state(project, _note_home())
    reason = st["why"] if st["state"] == "blocked" else None
    if st["state"] == "above":
        state = "윗폴더에 있음(%s)" % st["above_at"]
    out = ["넣을 두 줄:"] + ["  " + l for l in NOTE_LINES]
    out.append("넣으면: " + NOTE_WARN)
    out.append("넣을 자리: " + (shown or NOTE_FILE))
    if st["exclude"] and st["state"] in ("none", "empty", "ok", "old"):     # 넣지 않는 꼴(blocked · touched · above)에서는 찍지 않는다
        out.append("제외 목록: %s에 %s 한 줄(빼기 때도 남김)" % (st["exclude"][0] or "이 저장소의 info/exclude", st["exclude"][1]))
    out.append("지금: " + state)
    if reason:
        out.append("넣지 않는 까닭: " + reason)
    if st["wide"]:
        out.append("알림: %s입니다 — 이 폴더 아래의 다른 프로젝트에서 연 대화에도 읽힙니다" % st["wide"])
    if st["leak"]:
        out.append("알림: 이 파일을 git이 제외하지 않습니다 — 저장소에 올라갈 수 있습니다")
    out.append("그래도 superpowers가 끼어들면 이 프로젝트에서만 끄는 명령(알려 드리기만 합니다): " + DISABLE_HINT)
    return "\n".join(out)


def _note_main(argv):
    if not argv or argv[0] not in ("add", "remove", "show"):
        return _emit(1, USAGE)
    got = _parse(argv[1:], {"--project"})
    if got is None:
        return _emit(1, USAGE)
    opts = got[0]
    try:
        project = Path(os.path.abspath(opts["--project"] if "--project" in opts else os.getcwd()))
        if argv[0] == "show":
            return _emit(0, note_show(project))
        return _emit(*(note_add(project) if argv[0] == "add" else note_remove(project)))
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


# ----- 명령줄 -----

def _parse(argv, valued, flags=(), npos=0):
    """({옵션: 값}, [위치 인수]) 또는 None(모르는 인수 · 겹침 · 값 없음 · 위치 인수 수 어긋남)."""
    opts = {}
    pos = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in valued and a not in opts and i + 1 < len(argv):
            opts[a] = argv[i + 1]
            i += 1
        elif a in flags and a not in opts:
            opts[a] = True
        elif not a.startswith("-") and len(pos) < npos:
            pos.append(a)
        else:
            return None
        i += 1
    if len(pos) != npos:
        return None
    return (opts, pos)


def _emit(rc, text):
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
    return rc


def _today(opts):
    """--today 값(YYYY-MM-DD) 또는 오늘. 틀린 꼴이면 None."""
    v = opts.get("--today")
    if v is None:
        return datetime.date.today().isoformat()
    if RE_DATE.fullmatch(v) is None:
        return None
    try:
        datetime.date.fromisoformat(v)
    except ValueError:
        return None
    return v


def _write_cmd_main(cmd, argv):
    """pull · record · accept-read — 저장소를 바꾼다. 저장소는 --repo나 마켓 줄의 길에서만 찾는다."""
    spec = {"pull": ({"--approved", "--repo"}, 0), "record": ({"--today", "--repo", "--project"}, 0),
            "accept-read": ({"--commit", "--today", "--repo", "--project"}, 1)}[cmd]
    got = _parse(argv, spec[0], npos=spec[1])
    if got is None or (cmd == "accept-read" and "--commit" not in got[0]):
        return _emit(1, USAGE)
    opts, pos = got
    try:
        c = _conduct()
        cfg = c.config_dir(os.environ)
        today = _today(opts)
        if today is None:
            return _emit(1, "--today는 YYYY-MM-DD 꼴이어야 합니다")
        here = Path(__file__).resolve().parent.parent
        repo = _find_repo(cfg, here, opts.get("--repo"), False)
        if repo is None:
            return _emit(1, MSG_NO_REPO)
        if cmd == "pull":
            return _emit(*pull(repo, opts.get("--approved")))
        if cfg is None:
            return _emit(1, "설정 폴더를 찾지 못함(CLAUDE_CONFIG_DIR 또는 HOME)")
        project = Path(os.path.abspath(opts.get("--project") if "--project" in opts else os.getcwd()))
        home = c.home_dir(os.environ)
        if cmd == "accept-read":
            return _emit(*accept_read(repo, cfg, project, home, pos[0], opts["--commit"], today))
        data = load_tools(repo / "kit" / "tools.json")
        if data is None or check_shape(data):
            return _emit(1, "도구 목록을 읽지 못하거나 꼴이 틀립니다")
        skipped = []
        new = plan_record(data, cfg, project, home, today, skipped)
        head_lines = [SKIP_LOWER % s for s in skipped]
        if new is None:
            return _emit(0, "\n".join(head_lines + ["적을 것 없음"]))
        rc, text = write_record(repo, new)
        return _emit(rc, "\n".join(head_lines + [text]))
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


def _read_cmd_main(cmd, argv):
    """read-diff · self — 아무것도 쓰지 않는다. 저장소를 못 찾으면 스크립트가 놓인 자리로 대신한다."""
    if cmd == "read-diff":
        got = _parse(argv, {"--repo", "--project"}, npos=1)
    else:
        got = _parse(argv, {"--repo", "--project", "--scope"}, flags=("--after",))
    if got is None:
        return _emit(1, USAGE)
    opts, pos = got
    if cmd == "self" and (("--after" in opts) != ("--scope" in opts)):
        return _emit(1, USAGE)
    try:
        c = _conduct()
        cfg = c.config_dir(os.environ)
        if cfg is None:
            return _emit(1, "설정 폴더를 찾지 못함(CLAUDE_CONFIG_DIR 또는 HOME)")
        here = Path(__file__).resolve().parent.parent
        repo = _find_repo(cfg, here, opts.get("--repo"), True)
        if repo is None:
            return _emit(1, MSG_NO_REPO)
        project = Path(os.path.abspath(opts.get("--project") if "--project" in opts else os.getcwd()))
        home = c.home_dir(os.environ)
        if cmd == "read-diff":
            return _emit(*read_diff(cfg, project, home, repo, pos[0]))
        if "--after" in opts:
            if opts["--scope"] not in SCOPES:
                return _emit(1, USAGE)
            return _emit(*self_after(cfg, opts["--scope"], project, home, repo))
        if "--project" in opts:
            return _emit(1, USAGE)
        return _emit(*self_check(cfg, project, here, home, None, repo if "--repo" in opts else None))
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


def _grow_main(argv):
    """grow — 자라는 목록을 사본과 맞춘다. grow 모듈은 여기서만 늦게 들여온다."""
    got = _parse(argv, {"--copy", "--approved", "--project"}, flags=("--unverified",))
    if got is None:
        return _emit(1, USAGE)
    opts, _pos = got
    if "--unverified" in opts and "--copy" not in opts:
        return _emit(1, USAGE)
    if "--copy" in opts and "--approved" in opts:
        return _emit(1, USAGE)
    try:
        c = _conduct()
        import grow
        home = c.home_dir(os.environ)
        if home is None:
            return _emit(1, "홈 폴더를 찾지 못했습니다")
        cfg = c.config_dir(os.environ)
        project = Path(os.path.abspath(opts.get("--project") if "--project" in opts else os.getcwd()))
        return _emit(*grow.run(home, cfg, project, copy=opts.get("--copy"), unverified="--unverified" in opts,
                               approved=opts.get("--approved"), env=os.environ))
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


def _block_main(argv):
    """block add|check|show — 막을 목록 다루기. fence 모듈은 여기서만 늦게 들여온다."""
    if not argv or argv[0] not in ("add", "check", "show"):
        return _emit(1, USAGE)
    keys = {"--group", "--weight", "--form", "--why", "--seen"}
    got = _parse(argv[1:], keys if argv[0] == "add" else set())
    if got is None:
        return _emit(1, USAGE)
    opts = got[0]
    if argv[0] == "add" and any(k not in opts for k in keys):
        return _emit(1, USAGE)
    try:
        c = _conduct()
        import fence
        home = c.home_dir(os.environ)
        if home is None:
            return _emit(1, "홈 폴더를 찾지 못했습니다")
        if argv[0] == "add":
            return _emit(*fence.block_add(home, opts["--group"], opts["--weight"], opts["--form"], opts["--why"], opts["--seen"]))
        return _emit(*(fence.block_check(home) if argv[0] == "check" else fence.block_show(home)))
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


def _fence_main(argv):
    """fence — 겹 점검 · 탐침 · 승인된 값 적기. fence 모듈은 여기서만 늦게 들여온다."""
    got = _parse(argv, {"--approved", "--only", "--project"}, flags=("--probe", "--seen-blocked"))
    if got is None:
        return _emit(1, USAGE)
    opts, _pos = got
    if ("--only" in opts or "--seen-blocked" in opts) and "--approved" not in opts:
        return _emit(1, USAGE)
    if "--probe" in opts and "--approved" in opts:
        return _emit(1, USAGE)
    try:
        c = _conduct()
        import fence
        home = c.home_dir(os.environ)
        if home is None:
            return _emit(1, "홈 폴더를 찾지 못했습니다")
        cfg = c.config_dir(os.environ)
        project = Path(os.path.abspath(opts.get("--project") if "--project" in opts else os.getcwd()))
        rc, text = fence.run(home, cfg, project, approved=opts.get("--approved"), only=opts.get("--only"), probe_on="--probe" in opts,
                             seen_blocked="--seen-blocked" in opts, env=os.environ)
        return _emit(rc, USAGE if text is None else text)
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


ALLOW_SWITCHES = ("DEVKIT_BOUNCE", "DEVKIT_CHANGE_SCAN")


def _allow_check(bn, p, opts, kind):
    """--secs · --cmd 검사(test만). (secs, cmd, 거절 글 또는 None)."""
    if kind != "test":
        return (None, "", None)
    secs = bn.check_secs(opts["--secs"] if "--secs" in opts else str(bn.SECS_DEFAULT))
    if secs is None:
        return (None, "", "상한은 10에서 600 사이의 초입니다")
    cmd = opts["--cmd"]
    why = bn.check_cmd(cmd)
    if why is None and cmd != cmd.strip():
        why = "명령의 앞뒤에 빈칸이 있습니다"
    return (secs, cmd, why)


def _allowed_main(argv):
    """allowed --project DIR — 허락 기록에서 이 뿌리의 줄을 읽기만 한다."""
    got = _parse(argv, {"--project"})
    if got is None or "--project" not in got[0]:
        return _emit(1, USAGE)
    try:
        c = _conduct()
        bn = _bounce()
        import fence
        home = c.home_dir(os.environ)
        if home is None:
            return _emit(1, "홈 폴더를 찾지 못했습니다")
        home = os.fspath(home)

        def out(rc, text):
            return _emit(rc, fence._tilde(text, home))
        given = got[0]["--project"]
        p = os.path.realpath(given)
        if not os.path.isdir(p):
            return out(1, "폴더가 아닙니다: %s" % given)
        why = bn.check_root(p)
        if why is not None:
            return out(1, why)
        shown = fence._tilde(bn.allow_path(home), home)
        state, rows, bad = bn.read_allow(home)
        tail = ["견준 뿌리: %s" % p]
        switch = "끄는 스위치(이 명령의 환경에서): " + " · ".join(
            "%s=%s" % (k, os.environ[k] if k in os.environ else "없음") for k in ALLOW_SWITCHES)
        if state == "bad":
            return out(1, "\n".join(["허락 기록: 읽지 못함 — %s (%s)" % (shown, bad)] + tail + [switch]))
        if state == "none":
            head, rows, bad = "허락 기록: 없음 — %s" % shown, [], []
        else:
            head = "허락 기록: %s — 줄 %d · 깨진 줄 %d · %d/%d바이트" % (shown, len(rows), len(bad), os.path.getsize(bn.allow_path(home)), bn.ALLOW_MAX_BYTES)
        mine = bn.rows_for(rows, p)
        t = mine.get("test")
        tail.append("- test: `%s` · 상한 %d초 · 적은 날 %s" % (t.cmd, t.secs, t.day) if t else "- test: 없음")
        for k in ("no-test", "run"):
            tail.append("- %s: 있음 · 적은 날 %s" % (k, mine[k].day) if k in mine else "- %s: 없음" % k)
        tail.append("깨진 줄: " + (" · ".join(str(n) for n in bad) if bad else "없음"))
        return out(1 if bad else 0, "\n".join([head] + tail + [switch]))
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


def _allow_main(argv):
    """allow test|no-test|run|drop — 허락 기록에 이 뿌리의 줄을 적거나 지운다. 원래 바이트는 지울 줄만 빼고 그대로 둔다."""
    kind = argv[0] if argv else None
    if kind == "test":
        got = _parse(argv[1:], {"--project", "--cmd", "--secs"})
    elif kind in ("no-test", "run"):
        got = _parse(argv[1:], {"--project"})
    elif kind == "drop":
        got = _parse(argv[1:], {"--project"}, npos=1)
    else:
        got = None
    if got is None or "--project" not in got[0] or (kind == "test" and "--cmd" not in got[0]):
        return _emit(1, USAGE)
    opts, pos = got
    try:
        import shlex
        c = _conduct()
        bn = _bounce()
        import fence
        if kind == "drop":
            if pos[0] not in bn.KINDS:
                return _emit(1, USAGE)
            target = pos[0]
        else:
            target = kind
        home = c.home_dir(os.environ)
        if home is None:
            return _emit(1, "홈 폴더를 찾지 못했습니다")
        home = os.fspath(home)

        def out(rc, text):
            return _emit(rc, fence._tilde(text, home))
        given = opts["--project"]
        p = os.path.realpath(given)
        if kind != "drop" and not os.path.isdir(p):
            return out(1, "폴더가 아닙니다: %s" % given)
        why = bn.check_root(p)
        if why is not None:
            return out(1, why)
        secs, cmd, why = _allow_check(bn, p, opts, kind)
        if why is not None:
            return out(1, why)
        if os.path.islink(bn.allow_path(home)):
            return out(1, "허락 기록이 심볼릭 링크라 쓰지 않았습니다")
        state, rows, bad, data = bn.load_allow(home)
        if state == "bad":
            return out(1, "허락 기록을 읽지 못해 쓰지 않았습니다: " + bad)
        replaces = {"test": ("test", "no-test"), "no-test": ("test", "no-test"), "run": ("run",), "drop": (target,)}[kind]
        gone = [r for r in (rows if state == "ok" else []) if r.root == p and r.kind in replaces]

        def text_of(r):
            return bn.format_row(r.kind, r.root, r.day, r.secs, r.cmd)
        if kind == "drop":
            if not gone:
                return out(0, "지울 줄이 없습니다: %s · %s" % (target, p))
            new = None
        else:
            if len(gone) == 1 and gone[0].kind == kind and (kind != "test" or (gone[0].secs, gone[0].cmd) == (secs, cmd)):
                return out(0, "이미 있습니다: " + text_of(gone[0]))
            new = bn.format_row(kind, p, datetime.date.today().isoformat(), secs, cmd)
        path = bn.allow_path(home)
        drop_n = {r.n for r in gone}
        kept = b"\n".join(piece for i, piece in enumerate(data.split(b"\n"), 1) if i not in drop_n)
        if new is not None:
            if kept and not kept.endswith(b"\n"):
                kept += b"\n"
            kept += new.encode("utf-8") + b"\n"
        if len(kept) > bn.ALLOW_MAX_BYTES:
            return out(1, "허락 기록이 %d바이트를 넘게 되어 쓰지 않았습니다" % bn.ALLOW_MAX_BYTES)
        tmp = path + ".tmp-%d" % os.getpid()
        try:
            for d in (os.path.join(home, ".devkit-grow"), os.path.dirname(path)):
                if not os.path.isdir(d):
                    os.mkdir(d, 0o700)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, kept)
                os.fsync(fd)
            finally:
                os.close(fd)
            again = bn.load_allow(home)
            if (again[0], again[3]) != (state, data):
                os.unlink(tmp)
                return out(1, "그사이 허락 기록이 바뀌어 쓰지 않았습니다 — 다시 돌립니다")
            os.replace(tmp, path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            word = "drop " + target if kind == "drop" else kind
            tail = " --secs %d --cmd %s" % (secs, shlex.quote(cmd)) if kind == "test" else ""
            return _emit(1, fence.MSG_WRITE + "\n" + "python3 %s/scripts/doctor.py allow %s --project %s%s" % (
                fence.sh_path(fence._package(), home), word, fence.sh_path(p, home), tail))
        if kind == "drop":
            return out(0, "\n".join("지웠습니다: " + text_of(r) for r in gone))
        return out(0, "적었습니다: " + new + "".join("\n지운 줄: " + text_of(r) for r in gone))
    except Exception as e:
        return _emit(1, "예기치 못한 오류: %s" % type(e).__name__)


def main(argv):
    if argv and argv[0] == "diag":
        return _diag_main(argv[1:])
    if argv and argv[0] in ("pull", "record", "accept-read"):
        return _write_cmd_main(argv[0], argv[1:])
    if argv and argv[0] in ("read-diff", "self"):
        return _read_cmd_main(argv[0], argv[1:])
    if argv and argv[0] == "note":
        return _note_main(argv[1:])
    if argv and argv[0] == "grow":
        return _grow_main(argv[1:])
    if argv and argv[0] == "block":
        return _block_main(argv[1:])
    if argv and argv[0] == "allowed":
        return _allowed_main(argv[1:])
    if argv and argv[0] == "allow":
        return _allow_main(argv[1:])
    if argv and argv[0] == "fence":
        return _fence_main(argv[1:])
    if argv and argv[0] == "shape" and len(argv) <= 2:
        path = argv[1] if len(argv) == 2 else DEFAULT_PATH
        data = load_tools(path)
        if data is None:
            print("도구 목록을 읽지 못함: %s" % path)
            return 1
        problems = check_shape(data)
        if problems:
            for line in problems:
                print(line)
            return 1
        print("모양 맞음")
        return 0
    print(USAGE)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
