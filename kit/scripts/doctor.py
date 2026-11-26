"""devkit doctor: 도구 목록(kit/tools.json)을 읽고 그 모양을 검사하고(`shape`), 이 PC의 상태를 읽기만 하며 진단한다(`diag`).

들여올 때는 아무것도 돌리지 않고 아무것도 찍지 않는다. `diag`는 아무것도 쓰지 않는다
(`--no-fetch`가 없으면 devkit 저장소의 원격에서만 받아 본다). 파이썬 3.8 · 기본 모듈만.
"""
import sys

sys.dont_write_bytecode = True

import datetime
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
RE_ADD = re.compile(r"claude plugin marketplace add [A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+ --scope local")
RE_PROBE = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
RE_SHA = re.compile(r"[0-9a-f]{64}")
RE_VERSION = re.compile(r"[A-Za-z0-9._+-]{0,40}")
RE_COMMIT = re.compile(r"[0-9a-f]{7,40}")
RE_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

SCOPES = ("local", "project", "user")
LIMIT_LINES = 30          # 상황표 줄 수 한도
LIMIT_CHARS = 10000       # 상황표 글자 수 한도
LIMIT_HOOK_MS = 1000      # 훅 하나의 시간 한도
STALE_DAYS = 90           # 확인한 날이 이보다 오래면 낡음


def load_tools(path):
    """읽어 json.loads. 못 읽거나 깨지면 None. 1 MB 넘으면 None."""
    try:
        with open(str(path), "rb") as f:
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
            for line in install:
                if not (RE_ADD.fullmatch(line) or line == tail):
                    out.append("%s: install 줄 꼴이 틀림(--scope local 꼬리 필요): %s" % (tag, line[:80]))
            if install[-1] != tail:
                out.append("%s: install 마지막 줄이 %s 가 아님" % (tag, tail))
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


def repo_of(cfg, here, env=None):
    """devkit 저장소의 맨 위 폴더. 마켓 줄(directory)의 길 → here 차례로 git 맨 위를 찾고,
    그 맨 위의 kit/.claude-plugin/plugin.json의 name이 devkit일 때만 돌려준다. 아니면 None."""
    cands = []
    mp = _market_path(_market_line(cfg))
    if mp is not None:
        cands.append(mp)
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
            if scope != "user":
                gone = not (isinstance(pp, str) and os.path.isabs(pp) and os.path.isdir(pp))
                if isinstance(pp, str) and os.path.isabs(pp):
                    shown = _shown(pp, home)
            ver = rec.get("version")
            records.append({"scope": scope, "project": shown, "version": ver if isinstance(ver, str) else "", "where": where,
                            "reaches": c.reaches(rec, project), "gone": gone})
    for r in records:
        if r["scope"] == "user":
            notices.append("devkit이 PC 전체(user 범위)로 켜져 있음 — 훅이 두 번 돌 수 있음")
        elif r["scope"] == "project":
            notices.append("devkit이 project 범위 기록으로 있음(%s) — 알림만, 명령은 권하지 않음" % (r["project"] or "자리를 보일 수 없음"))
        if r["gone"]:
            notices.append("devkit 기록(%s 범위)의 프로젝트 폴더가 없어짐 — 알림만" % r["scope"])
    return {"market": market, "repo": str(repo) if repo is not None else None, "kit": str(kit),
            "market_shown": None if market is None else _shown(market, home),
            "records": records, "notices": notices, "repo_version": _plugin_version(kit), "running": running}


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
    for t in tools:
        if re.search(r"(?<![A-Za-z0-9-])%s(?![A-Za-z0-9-])" % re.escape(t["id"]), md) is None:
            dead.append("표에 없는 도구: %s" % t["id"])
    have = set(t["id"] for t in tools)
    for tid in _table_ids(md):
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
               "conduct": _median_ms(kit / "scripts" / "conduct.py", project, e)}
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
            todo.append({"ask": True, "what": "devkit이 PC 전체(user 범위)로 켜져 있음 — 훅이 두 번 돌 수 있어 범위를 좁힌다",
                         "cmd": "claude plugin uninstall devkit@devkit --scope user"})
        elif r["scope"] == "local" and not r["gone"] and repo_ver != "" and r["version"] != repo_ver:
            todo.append({"ask": True, "what": "그 프로젝트 폴더에서(%s) devkit %s → %s 로 올린다" % (r["project"] or "자리를 보일 수 없음", r["version"] or "?", repo_ver),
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
                todo.append({"ask": True, "what": "%s: 없음 — 깐다. 이 프로젝트 `.claude/settings.local.json`에 `enabledPlugins`·`extraKnownMarketplaces` 줄이 생긴다" % t["id"],
                             "cmd": " → ".join(t["install"])})
        elif kind == "drift":
            todo.append({"ask": True, "what": "%s: 읽는 절차 파일이 확인한 판과 다름 — 달라진 곳을 보인다" % t["id"], "cmd": "doctor.py read-diff %s" % t["id"]})
        if kind == "ok" and t["call"] == "skill" and rec is not None:
            differs = (row["version"] != "" and t["checked_version"] != "" and row["version"] != t["checked_version"]) or \
                      (row["commit"] != "" and t["checked_commit"] != "" and not row["commit"].startswith(t["checked_commit"]))
            if differs:
                record_ids.append(t["id"])
        if rec is not None and kind != "off" and row["scope"] in SCOPES:
            ip = rec.get("installPath")
            hooks = isinstance(ip, str) and os.path.isabs(ip) and os.path.isfile(os.path.join(ip, "hooks", "hooks.json"))
            items.append({"id": t["id"], "version": row["version"], "scope": row["scope"], "hooks": bool(hooks),
                          "cmds": ["claude plugin marketplace update %s" % t["plugin"].split("@", 1)[1],
                                   "claude plugin update %s --scope %s" % (t["plugin"], row["scope"])]})
    if record_ids:
        todo.append({"ask": False, "what": "깔린 판·커밋을 확인한 판으로 적는다(%s)" % ", ".join(record_ids), "cmd": "doctor.py record"})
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
    return {"self": me, "git": git, "tools": tools, "measure": m, "todo": todo, "fetched": fetched}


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
    for r in me["records"]:
        out.append("- 깔린 기록: %s 범위 · 판 %s · %s · %s%s" % (
            r["scope"], r["version"] or "?", r["where"], "이 프로젝트에 닿음" if r["reaches"] else "이 프로젝트에 안 닿음",
            "" if r["scope"] == "user" else " · 프로젝트 " + (r["project"] or "자리를 보일 수 없음")))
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
    out.append("- 훅 시간(세 번 중간값): 한 장 %s · 상황표 %s (한도 %d ms)" % tuple(
        ["못 쟀음" if hm[k] is None else "%s ms" % hm[k] for k in ("session_start", "conduct")] + [LIMIT_HOOK_MS]))
    out.append("- 죽은 줄: %s" % ("없음" if not m["dead"] else " / ".join(m["dead"])))
    out.append("- %d일 넘게 확인 안 한 도구: %s" % (STALE_DAYS, "없음" if not m["stale"] else ", ".join(m["stale"])))
    out.append("- 꾸러미 판 글(plugin.json · marketplace.json)이 %s" % ("서로 다름" if m["version_mismatch"] else "서로 같음"))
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


def main(argv):
    if argv and argv[0] == "diag":
        return _diag_main(argv[1:])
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
    print("쓰는 법: doctor.py shape [<경로>] | diag [--project DIR] [--no-fetch]")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
