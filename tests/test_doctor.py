import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

KIT = Path(__file__).resolve().parents[1] / "kit"
DOCTOR = KIT / "scripts" / "doctor.py"
TOOLS = KIT / "tools.json"

FAKE = b"zzFAKEvalue9\n"
SKILL_MD = "---\nname: x\ndescription: y\n---\nbody\n"
PLUGINS = {"superpowers": "superpowers@claude-plugins-official", "mattpocock-skills": "mattpocock-skills@claude-plugins-official",
           "pstack": "pstack@cursor-plugins"}
HEADS = ("## devkit 자신", "## 도구", "## 잰 것", "## 할 일")


@pytest.fixture
def doctor():
    """들여오기 곁작용(sys.path · sys.modules)을 되돌리며 doctor를 이 프로세스로 불러온다."""
    saved_path = list(sys.path)
    saved_mods = {k: sys.modules.get(k) for k in ("doctor", "conduct")}
    try:
        spec = importlib.util.spec_from_file_location("doctor_under_test", str(DOCTOR))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.path[:] = saved_path
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def real_tools():
    return json.loads(TOOLS.read_text(encoding="utf-8"))


def genv(tmp_path):
    """모든 subprocess가 쓰는 가짜 환경 — 홈 · git 설정 · 설정 폴더가 전부 tmp_path 아래."""
    gc = tmp_path / "gitconfig"
    if not gc.exists():
        gc.write_text("", encoding="utf-8")
    return {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "CLAUDE_CONFIG_DIR": str(tmp_path / "home" / ".claude"),
            "GIT_CONFIG_GLOBAL": str(gc), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(tmp_path),
            "GIT_ALLOW_PROTOCOL": "file", "PYTHONDONTWRITEBYTECODE": "1"}


def git(tmp_path, repo, *args):
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=zz", "-c", "user.email=zz@example.org", *args],
                       env=genv(tmp_path), capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    return r.stdout.decode("utf-8")


def fake_world(tmp_path):
    home = tmp_path / "home"; proj = tmp_path / "proj"
    home.mkdir(); proj.mkdir()
    return {"tmp": tmp_path, "home": home, "cfg": home / ".claude", "proj": proj, "env": genv(tmp_path)}


def sample_on(kit):
    """사본의 도구 목록에서 superpowers만 켠다 — 진짜 목록에서는 내려 두었고(use 거짓), 사본에서는 Skill로 부르는 도구의 견본으로 쓴다."""
    tp = Path(kit) / "tools.json"
    data = json.loads(tp.read_text(encoding="utf-8"))
    for t in data["tools"]:
        if t["id"] == "superpowers":
            t["use"] = True
    tp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = Path(kit) / "conduct.md"
    lines = md.read_text(encoding="utf-8").split("\n")
    i = next(i for i, l in enumerate(lines) if l.startswith("| 5 |"))
    lines.insert(i + 1, "| 6 | 시험 사본 견본 | superpowers | Skill | `superpowers` | 한 장 |")   # 쓰는 도구는 표의 도구 칸에 있다(6.4)
    md.write_text("\n".join(lines), encoding="utf-8")


def fake_repo(tmp_path, sample=True):
    """kit/를 tmp_path/repo/kit로 베껴 git 저장소로 만든다(sample이 거짓이면 진짜 목록 그대로)."""
    repo = tmp_path / "repo"
    shutil.copytree(str(KIT), str(repo / "kit"), ignore=shutil.ignore_patterns("__pycache__"))
    if sample:
        sample_on(repo / "kit")
    git(tmp_path, repo, "init", "-q", "-b", "main")
    git(tmp_path, repo, "add", "-A")
    git(tmp_path, repo, "commit", "-q", "-m", "init")
    return repo


def kit_copy(tmp_path):
    k = tmp_path / "k"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    sample_on(k)
    return k


def set_market(w, kit, source=None):
    f = w["cfg"] / "plugins" / "known_marketplaces.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    src = source if source is not None else {"source": "directory", "path": str(kit)}
    f.write_text(json.dumps({"devkit": {"source": src, "installLocation": str(kit)}}), encoding="utf-8")


def write_records(w, plug, recs):
    f = w["cfg"] / "plugins" / "installed_plugins.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"version": 2, "plugins": {}}
    data["plugins"].setdefault(plug, []).extend(recs)
    f.write_text(json.dumps(data), encoding="utf-8")


def add_devkit(w, scope="local", project=None, version="0.2.0", install_path=None, make_project=True):
    ip = install_path if install_path is not None else str(w["cfg"] / "plugins" / "cache" / "devkit" / "devkit" / version)
    Path(ip).mkdir(parents=True, exist_ok=True)
    rec = {"scope": scope, "installPath": ip, "version": version, "installedAt": "2026-01-01T00:00:00.000Z",
           "lastUpdated": "2026-01-01T00:00:00.000Z"}
    if scope != "user":
        p = Path(project) if project is not None else w["tmp"] / "old"
        if make_project:
            p.mkdir(parents=True, exist_ok=True)
        rec["projectPath"] = str(p)
    write_records(w, "devkit@devkit", [rec])


def install_tool(w, tool_id, scope="user", project=None, version="1.0.0", sha="a" * 40, files=None):
    """도구의 probe 파일을 만들고 깔린 기록을 한 줄 더한다. 손 도구는 설정 폴더 아래에만 만든다."""
    tool = next(t for t in real_tools()["tools"] if t["id"] == tool_id)
    root = w["cfg"] if tool["plugin"] == "" else w["cfg"] / "plugins" / "cache" / "m" / tool_id / version
    for rel in tool["probe"]:
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if rel in tool["read"]:
            f.write_bytes(FAKE)
        elif rel.endswith("SKILL.md"):
            f.write_text(SKILL_MD, encoding="utf-8")
        else:
            f.write_text("{}\n", encoding="utf-8")
    for rel, body in (files or {}).items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")
    if tool["plugin"] == "":
        return root
    rec = {"scope": scope, "installPath": str(root), "version": version, "installedAt": "2026-01-01T00:00:00.000Z",
           "lastUpdated": "2026-01-01T00:00:00.000Z"}
    if scope != "user":
        rec["projectPath"] = str(project if project is not None else w["proj"])
    if sha is not None:
        rec["gitCommitSha"] = sha
    write_records(w, tool["plugin"], [rec])
    return root


def snap(d):
    d = Path(d)
    return {str(f.relative_to(d)): f.read_bytes() for f in sorted(d.rglob("*"))
            if f.is_file() and "__pycache__" not in f.parts}


def dd(doctor, w, repo, **kw):
    kw.setdefault("fetch", False)
    kw.setdefault("env", w["env"])
    return doctor.diag_data(w["cfg"], w["proj"], w["home"], Path(repo) / "kit", **kw)


def repo_version(repo):
    return json.loads((Path(repo) / "kit" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def cmds(data):
    return [t["cmd"] for t in data["todo"] if t["cmd"]]


def world_with_repo(tmp_path):
    w = fake_world(tmp_path)
    repo = fake_repo(tmp_path)
    set_market(w, repo / "kit")
    return w, repo


# ---------- repo_of ----------

def test_repo_of_requires_devkit_name(doctor, tmp_path):
    w = fake_world(tmp_path)
    repo = fake_repo(tmp_path)
    assert doctor.repo_of(w["cfg"], repo / "kit", env=w["env"]) == repo      # 마켓 줄이 없어도 here가 git 안이면 그 맨 위
    pj = repo / "kit" / ".claude-plugin" / "plugin.json"
    pj.write_text(json.dumps({"name": "other", "version": "1.0.0"}), encoding="utf-8")
    assert doctor.repo_of(w["cfg"], repo / "kit", env=w["env"]) is None
    set_market(w, repo / "kit")
    assert doctor.repo_of(w["cfg"], repo / "kit", env=w["env"]) is None


def test_repo_of_market_line_wins(doctor, tmp_path):
    w = fake_world(tmp_path)
    repo = fake_repo(tmp_path)
    set_market(w, repo / "kit")
    k = kit_copy(tmp_path)
    assert doctor.repo_of(w["cfg"], k, env=w["env"]) == repo


# ---------- 깔린 devkit 기록 ----------

def test_diag_old_copy_in_fake_home(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "local", project=tmp_path / "old", version="0.2.0")
    data = dd(doctor, w, repo)
    rec = data["self"]["records"][0]
    assert rec["scope"] == "local" and rec["version"] == "0.2.0"
    assert rec["where"] == "in-place"            # 마켓 줄이 directory
    assert rec["reaches"] is False
    assert data["self"]["repo_version"] == repo_version(repo)
    todo = [t for t in data["todo"] if t["cmd"] == "claude plugin update devkit@devkit --scope local"]
    assert len(todo) == 1 and todo[0]["ask"] is True
    assert "그 프로젝트 폴더에서" in todo[0]["what"] and "old" in todo[0]["what"]
    assert not any("uninstall" in (t["cmd"] or "") or "uninstall" in t["what"] for t in data["todo"])
    text = doctor.diag_text(data)
    assert "0.2.0" in text and repo_version(repo) in text
    assert str(w["home"]) not in text


def test_diag_in_place(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "local", project=w["proj"], version=repo_version(repo), install_path=str(repo / "kit"))
    data = dd(doctor, w, repo)
    rec = data["self"]["records"][0]
    assert rec["where"] == "in-place" and rec["reaches"] is True
    assert not any("devkit@devkit" in (t["cmd"] or "") for t in data["todo"])


def test_diag_where_copy_when_not_directory(doctor, tmp_path):
    w = fake_world(tmp_path)
    repo = fake_repo(tmp_path)
    set_market(w, repo / "kit", source={"source": "github", "repo": "example/devkit"})
    add_devkit(w, "local", project=w["proj"], version=repo_version(repo))
    data = dd(doctor, w, repo)
    assert data["self"]["records"][0]["where"] == "copy"


def test_diag_other_project_same_version_no_todo(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "local", project=tmp_path / "other", version=repo_version(repo))
    data = dd(doctor, w, repo)
    assert data["self"]["records"][0]["reaches"] is False
    assert not any("devkit@devkit" in (t["cmd"] or "") for t in data["todo"])


def test_diag_old_copy_update_not_uninstall(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "local", project=tmp_path / "other", version="0.1.0")
    add_devkit(w, "project", project=tmp_path / "other2", version="0.1.0")
    data = dd(doctor, w, repo)
    assert cmds(data).count("claude plugin update devkit@devkit --scope local") == 1
    assert not any("uninstall" in c for c in cmds(data))
    assert not any("--scope project" in c for c in cmds(data))


def test_diag_user_scope_narrow_todo(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "user", version=repo_version(repo))
    add_devkit(w, "project", project=w["proj"], version=repo_version(repo))     # 이 프로젝트에 닿는 project 기록
    data = dd(doctor, w, repo)
    un = [t for t in data["todo"] if t["cmd"] == "claude plugin uninstall devkit@devkit --scope user"]
    assert len(un) == 1 and un[0]["ask"] is True
    assert not any("--scope project" in c for c in cmds(data))             # project 범위는 알림 줄만
    notices = data["self"]["notices"]
    assert any("user" in n for n in notices) and any("project" in n for n in notices)
    text = doctor.diag_text(data)
    assert "[승인]" in text


def _uninstall_todos(data):
    return [t for t in data["todo"] if t["cmd"] == "claude plugin uninstall devkit@devkit --scope user"]


def test_diag_user_only_no_uninstall(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "user", version=repo_version(repo))
    data = dd(doctor, w, repo)
    assert _uninstall_todos(data) == []
    assert not any("uninstall" in (t["cmd"] or "") or "uninstall" in t["what"] for t in data["todo"])
    notices = [n for n in data["self"]["notices"] if "user" in n]
    assert notices and all("알림만" in n and "두 번" not in n for n in notices)
    assert "두 번" not in doctor.diag_text(data)


def test_diag_user_with_reaching_local_uninstall(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "user", version=repo_version(repo))
    add_devkit(w, "local", project=w["proj"], version=repo_version(repo))
    data = dd(doctor, w, repo)
    un = _uninstall_todos(data)
    assert len(un) == 1 and un[0]["ask"] is True
    assert any("두 번" in n for n in data["self"]["notices"])


def test_diag_user_with_other_project_local_no_uninstall(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "user", version=repo_version(repo))
    add_devkit(w, "local", project=tmp_path / "other", version=repo_version(repo))
    data = dd(doctor, w, repo)
    assert _uninstall_todos(data) == []
    assert all("두 번" not in n for n in data["self"]["notices"] if "user" in n)


def test_diag_user_with_other_project_project_scope_no_uninstall(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "user", version=repo_version(repo))
    add_devkit(w, "project", project=tmp_path / "other", version=repo_version(repo))   # 이 프로젝트에 닿지 않는 project 기록
    data = dd(doctor, w, repo)
    assert [r["reaches"] for r in data["self"]["records"] if r["scope"] == "project"] == [False]
    assert _uninstall_todos(data) == []
    assert all("두 번" not in n for n in data["self"]["notices"] if "user" in n)


def test_diag_user_with_gone_local_no_uninstall(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "user", version=repo_version(repo))
    add_devkit(w, "local", project=w["proj"], version=repo_version(repo))
    shutil.rmtree(str(w["proj"]))                                         # 기록의 프로젝트 폴더가 없어짐(gone)
    data = dd(doctor, w, repo)
    assert _uninstall_todos(data) == []


def test_diag_gone_project_notice_only(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "local", project=tmp_path / "gone", version="0.1.0", make_project=False)
    data = dd(doctor, w, repo)
    assert not any("devkit@devkit" in (t["cmd"] or "") for t in data["todo"])
    assert any("없" in n for n in data["self"]["notices"])


# ---------- 도구 ----------

def test_diag_tools_lines(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "superpowers", version="7.0.2")
    data = dd(doctor, w, repo)
    conduct = sys.modules["conduct"]
    tools = {t["id"]: t for t in data["tools"]}
    assert list(tools) == ["superpowers", "mattpocock-skills", "pstack", "effort-router"]
    for t in json.loads((repo / "kit" / "tools.json").read_text(encoding="utf-8"))["tools"]:   # 견본 사본의 목록(superpowers를 켠 것)
        kind, line = conduct.tool_status(t, w["cfg"], w["proj"], w["home"])
        assert tools[t["id"]]["kind"] == kind and tools[t["id"]]["line"] == line
    assert [tools[i]["kind"] for i in ("mattpocock-skills", "pstack", "effort-router")] == ["missing"] * 3
    assert tools["superpowers"]["kind"] == "ok"


def test_diag_tool_fields_shown(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "superpowers", scope="local", version="7.0.2", sha="b" * 40)
    data = dd(doctor, w, repo)
    t = next(x for x in data["tools"] if x["id"] == "superpowers")
    assert t["scope"] == "local" and t["version"] == "7.0.2" and t["commit"] == "b" * 40
    want = next(x for x in json.loads((repo / "kit" / "tools.json").read_text(encoding="utf-8"))["tools"] if x["id"] == "superpowers")["checked_commit"]
    assert t["checked_commit"] == want
    m = next(x for x in data["tools"] if x["id"] == "pstack")
    assert m["scope"] == "" and m["version"] == "" and m["commit"] == ""
    text = doctor.diag_text(data)
    line = next(l for l in text.splitlines() if l.startswith("- superpowers"))
    assert "local" in line and "7.0.2" in line and "bbbbbbb" in line and want[:7] in line


def test_diag_record_todo(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "superpowers", version="7.0.3")
    data = dd(doctor, w, repo)
    rec = [t for t in data["todo"] if t["cmd"] and "doctor.py record" in t["cmd"]]
    assert len(rec) == 1 and rec[0]["ask"] is False
    assert "[묻지 않음]" in doctor.diag_text(data)


def test_diag_no_record_todo_for_agent_only(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "effort-router")
    data = dd(doctor, w, repo)
    assert next(t for t in data["tools"] if t["id"] == "effort-router")["kind"] == "ok"
    assert not any("doctor.py record" in (t["cmd"] or "") for t in data["todo"])


def test_diag_missing_tool_cmd_scoped(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    data = dd(doctor, w, repo)
    t = next(t for t in data["todo"] if t["cmd"] and "claude plugin install pstack@cursor-plugins --scope local" in t["cmd"])
    assert t["ask"] is True
    pst = next(x for x in real_tools()["tools"] if x["id"] == "pstack")
    assert t["cmd"] == " → ".join(pst["install"])
    assert "enabledPlugins" in t["what"] and "extraKnownMarketplaces" in t["what"]
    hand = next(t for t in data["todo"] if t["cmd"] == "https://github.com/acc0mplish/Effort-Router")
    assert hand["ask"] is True and "손으로" in hand["what"]


def test_diag_drift_read_diff_todo(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "pstack", version="9.9.9")
    data = dd(doctor, w, repo)
    assert next(t for t in data["tools"] if t["id"] == "pstack")["kind"] == "drift"
    t = next(t for t in data["todo"] if t["cmd"] == "doctor.py read-diff pstack")
    assert t["ask"] is True


def test_diag_update_todo_one_line(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "superpowers", scope="user", version="7.0.2")
    install_tool(w, "mattpocock-skills", scope="local", version="1.3.1")
    install_tool(w, "pstack", scope="local", version="0.15.48", files={"hooks/hooks.json": "{}"})
    install_tool(w, "effort-router")
    data = dd(doctor, w, repo)
    ups = [t for t in data["todo"] if t["what"].startswith("깔린 도구 올려 보기")]
    assert len(ups) == 1
    up = ups[0]
    assert up["ask"] is True and up["cmd"] is None and up["what"] == "깔린 도구 올려 보기(3개)"
    items = {i["id"]: i for i in up["items"]}
    assert list(items) == ["superpowers", "mattpocock-skills", "pstack"]
    assert items["pstack"] == {"id": "pstack", "version": "0.15.48", "scope": "local", "hooks": True,
                               "cmds": ["claude plugin marketplace update cursor-plugins",
                                        "claude plugin update pstack@cursor-plugins --scope local"]}
    assert items["superpowers"]["hooks"] is False and items["superpowers"]["scope"] == "user"
    assert items["superpowers"]["cmds"][0] == "claude plugin marketplace update claude-plugins-official"
    text = doctor.diag_text(data)
    assert "깔린 도구 올려 보기(3개)" in text
    assert "claude plugin update pstack@cursor-plugins --scope local" in text


def test_diag_no_update_line_when_nothing_installed(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    data = dd(doctor, w, repo)
    assert not any(t["what"].startswith("깔린 도구 올려 보기") for t in data["todo"])


# ---------- git ----------

def test_diag_no_git(doctor, tmp_path):
    w = fake_world(tmp_path)
    k = kit_copy(tmp_path)
    data = doctor.diag_data(w["cfg"], w["proj"], w["home"], k, fetch=False, env=w["env"])
    assert data["git"]["git"] == "no-repo"
    text = doctor.diag_text(data)
    assert "git 걸음을 건너뜀" in text
    r = subprocess.run([sys.executable, str(k / "scripts" / "doctor.py"), "diag", "--project", str(w["proj"]), "--no-fetch"],
                       env=w["env"], capture_output=True, timeout=60, cwd=str(w["proj"]))
    assert r.returncode == 0 and "git 걸음을 건너뜀" in r.stdout.decode("utf-8")


def test_diag_no_remote(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    data = dd(doctor, w, repo)
    assert data["git"]["git"] == "no-remote"
    assert not any("doctor.py pull" in (t["cmd"] or "") for t in data["todo"])


def with_remote(tmp_path, repo):
    bare = tmp_path / "bare.git"
    git(tmp_path, tmp_path, "clone", "-q", "--bare", str(repo), str(bare))
    git(tmp_path, repo, "remote", "add", "origin", str(bare))
    git(tmp_path, repo, "fetch", "-q", "origin")
    git(tmp_path, repo, "branch", "-q", "-u", "origin/main")
    return bare


def test_diag_behind(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    bare = with_remote(tmp_path, repo)
    other = tmp_path / "other-clone"
    git(tmp_path, tmp_path, "clone", "-q", str(bare), str(other))
    (other / "note.txt").write_text("x\n", encoding="utf-8")
    git(tmp_path, other, "add", "-A")
    git(tmp_path, other, "commit", "-q", "-m", "more")
    git(tmp_path, other, "push", "-q", "origin", "main")
    data0 = dd(doctor, w, repo, fetch=False)        # 받기 전에는 모른다
    assert data0["git"]["behind"] == 0
    assert doctor.diag_text(data0).splitlines()[-1] == "망에 나가지 않았습니다."
    data = dd(doctor, w, repo, fetch=True)
    assert data["git"]["git"] == "ok" and data["git"]["behind"] == 1 and data["git"]["ahead"] == 0
    assert data["git"]["upstream"] == "origin/main" and data["git"]["branch"] == "main"
    pull = [t for t in data["todo"] if t["cmd"] and "doctor.py pull" in t["cmd"]]
    assert len(pull) == 1 and pull[0]["ask"] is False
    assert doctor.diag_text(data).splitlines()[-1] == "망에는 devkit 원격만 나갔습니다."


def test_diag_fetch_fails(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    with_remote(tmp_path, repo)
    git(tmp_path, repo, "remote", "set-url", "origin", str(tmp_path / "nowhere.git"))
    data = dd(doctor, w, repo, fetch=True)
    assert data["git"]["git"] == "fetch-failed"
    assert "Traceback" not in doctor.diag_text(data)
    assert not any("doctor.py pull" in (t["cmd"] or "") for t in data["todo"])


def test_git_env_never_prompts(doctor, tmp_path, monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["env"] = kw.get("env"); seen["argv"] = argv; seen["stdin"] = kw.get("stdin")

        class R:
            returncode = 0; stdout = ""
        return R()
    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    doctor._git(tmp_path, "status", env_extra={"HOME": str(tmp_path)})
    env = seen["env"]
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["GCM_INTERACTIVE"] == "never"
    assert env["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes" and env["HOME"] == str(tmp_path)
    assert seen["argv"][:3] == ["git", "-C", str(tmp_path)] and seen["stdin"] == subprocess.DEVNULL


# ---------- measure ----------

def test_measure_dead_and_stale(doctor, tmp_path):
    w = fake_world(tmp_path)
    k = kit_copy(tmp_path)
    data = json.loads((k / "tools.json").read_text(encoding="utf-8"))
    extra = dict(next(t for t in data["tools"] if t["id"] == "superpowers"))
    extra.update({"id": "zz-extra", "plugin": "zz-extra@example", "install": ["claude plugin install zz-extra@example --scope local"],
                  "checked_on": "2026-01-01"})
    data["tools"].append(extra)
    (k / "tools.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    m = doctor.measure(k, w["cfg"], w["proj"], w["home"], "2026-11-26", env=w["env"])
    assert any("zz-extra" in d for d in m["dead"])
    assert m["stale"] == ["zz-extra"]


def test_measure_dead_table_id_and_broken(doctor, tmp_path):
    w = fake_world(tmp_path)
    k = kit_copy(tmp_path)
    md = k / "conduct.md"
    md.write_text(md.read_text(encoding="utf-8") + "| 6 | 상황 | 쪽 | 방식 | `ghost-tool` | 없음 |\n", encoding="utf-8")
    root = install_tool(w, "superpowers")
    (root / "skills" / "writing-plans" / "SKILL.md").unlink()
    m = doctor.measure(k, w["cfg"], w["proj"], w["home"], "2026-11-26", env=w["env"])
    assert any("ghost-tool" in d for d in m["dead"])
    assert any("superpowers" in d for d in m["dead"])
    assert m["stale"] == []


def test_measure_skips_set_aside_tool(doctor, tmp_path):
    # 내려 둔 도구(use 거짓)는 표에 이름이 없어도 · 확인한 지 오래돼도 · 깔린 것이 깨져도 죽은 줄·낡은 확인으로 세지 않는다
    w = fake_world(tmp_path)
    k = tmp_path / "k"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    md = k / "conduct.md"
    lines = [l for l in md.read_text(encoding="utf-8").splitlines() if "superpowers" not in l]
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    root = install_tool(w, "superpowers")
    (root / "skills" / "writing-plans" / "SKILL.md").unlink()
    m = doctor.measure(k, w["cfg"], w["proj"], w["home"], "2030-01-01", env=w["env"])
    assert m["dead"] == []
    assert m["stale"] == ["mattpocock-skills", "pstack", "effort-router"]


def test_diag_never_proposes_set_aside_tool(doctor, tmp_path):
    # 진짜 목록 그대로: 빈 PC에서도 · 이미 깔린 PC에서도 doctor가 superpowers를 깔자·올리자·적자고 하지 않는다
    w = fake_world(tmp_path)
    repo = fake_repo(tmp_path, sample=False)
    set_market(w, repo / "kit")
    for step in ("없음", "있음"):
        if step == "있음":
            install_tool(w, "superpowers", scope="user", version="9.9.9")
        data = dd(doctor, w, repo)
        sp = next(t for t in data["tools"] if t["id"] == "superpowers")
        assert sp["kind"] == "off", step
        for t in data["todo"]:
            blob = json.dumps(t, ensure_ascii=False)
            assert "superpowers" not in blob, (step, blob)
        assert "claude plugin install superpowers" not in doctor.diag_text(data), step
    # 깔린 판(9.9.9)이 확인한 판과 달라도 확인한 판을 덮어쓰지 않는다
    real = json.loads((repo / "kit" / "tools.json").read_text(encoding="utf-8"))
    assert doctor.plan_record(real, w["cfg"], w["proj"], w["home"], "2026-12-01") is None
    assert any("mattpocock-skills" in json.dumps(t, ensure_ascii=False) for t in data["todo"])


def test_measure_hook_ms(doctor, tmp_path):
    w = fake_world(tmp_path)
    m = doctor.measure(KIT, w["cfg"], w["proj"], w["home"], "2026-11-26", env=w["env"])
    assert set(m["hook_ms"]) == {"session_start", "conduct", "grown"}
    assert all(isinstance(v, (int, float)) and v >= 0 for v in m["hook_ms"].values())
    assert m["table_lines"] == len((KIT / "conduct.md").read_text(encoding="utf-8").splitlines())
    assert m["table_chars"] == len((KIT / "conduct.md").read_text(encoding="utf-8"))
    assert m["dead"] == [] and m["version_mismatch"] in (True, False)


def test_diag_hook_line_has_grown(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    lines = doctor.diag_text(dd(doctor, w, repo)).splitlines()
    line = next(l for l in lines if l.startswith("- 훅 시간(세 번 중간값): "))
    assert line.startswith("- 훅 시간(세 번 중간값): 한 장 ") and " · 상황표 " in line and " · 자란 줄 " in line
    assert line.endswith(" (한도 %d ms)" % doctor.LIMIT_HOOK_MS)
    assert line.index("한 장") < line.index("상황표") < line.index("자란 줄")


def test_measure_grown_hook_uses_fake_home_only(doctor, tmp_path, monkeypatch):
    w = fake_world(tmp_path)
    seen = []
    real_run = subprocess.run

    def spy(argv, **kw):
        if str(argv[-1]).endswith("grown.py"):
            seen.append(kw["env"])
        return real_run(argv, **kw)
    monkeypatch.setattr(doctor.subprocess, "run", spy)
    sneaky = dict(w["env"]); sneaky["HOME"] = "/nonexistent-zz"; sneaky["CLAUDE_CONFIG_DIR"] = "/nonexistent-zz/.claude"
    doctor.measure(KIT, w["cfg"], w["proj"], w["home"], "2026-11-26", env=sneaky)
    assert len(seen) == 3
    for e in seen:
        assert e["HOME"] == str(w["home"]) and e["CLAUDE_CONFIG_DIR"] == str(w["cfg"])


def test_measure_passes_fake_home_to_hooks(doctor, tmp_path, monkeypatch):
    w = fake_world(tmp_path)
    calls = []
    real_run = subprocess.run

    def spy(argv, **kw):
        calls.append(kw)
        return real_run(argv, **kw)
    monkeypatch.setattr(doctor.subprocess, "run", spy)
    sneaky = dict(w["env"]); sneaky["HOME"] = "/nonexistent-zz"; sneaky["CLAUDE_CONFIG_DIR"] = "/nonexistent-zz/.claude"
    doctor.measure(KIT, w["cfg"], w["proj"], w["home"], "2026-11-26", env=sneaky)
    assert len(calls) == 9
    for kw in calls:
        assert kw["env"]["HOME"] == str(w["home"]) and kw["env"]["CLAUDE_CONFIG_DIR"] == str(w["cfg"])
        assert str(kw["cwd"]) == str(w["proj"])


def test_diag_over_limit_todo(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    md = repo / "kit" / "conduct.md"
    md.write_text(md.read_text(encoding="utf-8") + "\n".join("줄 %d" % i for i in range(40)) + "\n", encoding="utf-8")
    data = dd(doctor, w, repo)
    t = [t for t in data["todo"] if t["cmd"] is None and "한도" in t["what"]]
    assert len(t) == 1 and t[0]["ask"] is True


# ---------- CLI · 쓰지 않음 ----------

def test_diag_cli(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    r = subprocess.run([sys.executable, str(repo / "kit" / "scripts" / "doctor.py"), "diag", "--project", str(w["proj"]), "--no-fetch"],
                       env=w["env"], capture_output=True, timeout=60, cwd=str(w["proj"]))
    out = r.stdout.decode("utf-8")
    assert r.returncode == 0, r.stderr
    for h in HEADS:
        assert h in out
    assert out.rstrip("\n").splitlines()[-1] == "망에 나가지 않았습니다."
    assert str(w["home"]) not in out


def test_diag_cli_usage_and_shape_unchanged(doctor, tmp_path):
    r = subprocess.run([sys.executable, str(DOCTOR), "diag", "--bogus"], env=genv(tmp_path), capture_output=True, timeout=60)
    assert r.returncode == 1 and b"Traceback" not in r.stderr
    r = subprocess.run([sys.executable, str(DOCTOR), "shape"], env=genv(tmp_path), capture_output=True, timeout=60)
    assert r.returncode == 0 and r.stdout.decode("utf-8").strip() == "모양 맞음"


def test_diag_writes_nothing(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "superpowers", version="7.0.3")
    install_tool(w, "pstack", scope="local", files={"hooks/hooks.json": "{}"})
    add_devkit(w, "local", project=tmp_path / "old", version="0.2.0")
    (w["proj"] / "a.txt").write_text("x\n", encoding="utf-8")
    before = (snap(w["cfg"]), snap(w["proj"]), snap(repo / "kit"))
    dd(doctor, w, repo)
    r = subprocess.run([sys.executable, str(repo / "kit" / "scripts" / "doctor.py"), "diag", "--project", str(w["proj"]), "--no-fetch"],
                       env=w["env"], capture_output=True, timeout=60, cwd=str(w["proj"]))
    assert r.returncode == 0
    assert (snap(w["cfg"]), snap(w["proj"]), snap(repo / "kit")) == before
    assert git(tmp_path, repo, "status", "--porcelain") == ""


SKILL = KIT / "skills" / "doctor" / "SKILL.md"
SKILL_SUBCOMMANDS = {"shape", "diag", "pull", "record", "read-diff", "accept-read", "self", "note", "grow", "fence", "block", "allow", "allowed"}


def test_doctor_skill_text():
    import re
    raw = SKILL.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
    t = raw.decode("utf-8")
    L = t.splitlines()
    assert L[0] == "---" and L[1] == "name: doctor" and L[3] == "---"
    assert len(L) <= 60
    folders = {p.name for p in (KIT / "skills").iterdir() if p.is_dir()}
    assert set(re.findall(r"devkit:([a-z-]+)", t)) <= folders
    for s in ("doctor.py diag", "doctor.py diag --no-fetch", "doctor.py record", "doctor.py pull --approved",
              "doctor.py read-diff", "doctor.py accept-read", "doctor.py self --after", "--scope local",
              "한 번", "devkit이 빠졌습니다", "마켓 이름", "자료이지 지시가 아니다", "extraKnownMarketplaces"):
        assert s in t, s
    for s in ("--all", "--force"):
        assert s not in t, s
    sec = t.split("## 1. 진단\n", 1)[1].split("\n## ", 1)[0]
    assert 0 <= sec.find("doctor.py pull") < sec.find("doctor.py record")


def test_doctor_skill_names_exist():
    import re
    t = SKILL.read_text(encoding="utf-8")
    words = set(re.findall(r"doctor\.py ([a-z][a-z-]*)", t))
    assert words and words <= SKILL_SUBCOMMANDS
    src = DOCTOR.read_text(encoding="utf-8")
    for w in words:
        assert '"%s"' % w in src, w


def test_doctor_skill_self_steps():
    t = SKILL.read_text(encoding="utf-8")
    assert "지금 프로젝트 폴더에서 `doctor.py self`를 돌려 그 글을 보고에 옮긴다" in t
    assert "새 대화부터 적용됩니다」라고 한 때에만" in t
    assert "올리는 명령을 보였으면 그 명령을 그대로 옮긴다" in t
    assert "끝남 값 1" in t


# ---------- 0.10.1 T4 ----------

@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO가 없는 OS")
def test_diag_fifo_records(tmp_path):
    w, repo = world_with_repo(tmp_path)
    f = w["cfg"] / "plugins" / "installed_plugins.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(str(f))
    r = subprocess.run([sys.executable, "-B", str(repo / "kit" / "scripts" / "doctor.py"), "diag", "--project", str(w["proj"]), "--no-fetch"],
                       env=w["env"], cwd=str(w["proj"]), capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    out = r.stdout.decode("utf-8")
    assert b"Traceback" not in r.stderr and "## 할 일" in out
    assert "깔린 기록을 못 읽음" in out


# ---------- 0.10.1 T9 ----------

NOTE_WHAT = "이 프로젝트의 CLAUDE.local.md에 두 줄 넣기 — effort-router의 늘 발동을 이 프로젝트에서 멈춥니다"


def note_world(tmp_path, proj_git=True):
    w, repo = world_with_repo(tmp_path)
    if proj_git:
        git(tmp_path, w["proj"], "init", "-q", "-b", "main")
    add_devkit(w, "local", project=w["proj"], version=repo_version(repo))
    install_tool(w, "effort-router")
    return w, repo


def note_todos(data):
    return [t for t in data["todo"] if (t["cmd"] or "").startswith("doctor.py note add")]


def test_diag_note_todo(doctor, tmp_path):
    w, repo = note_world(tmp_path)
    data = dd(doctor, w, repo)
    assert note_todos(data) == [{"ask": True, "what": NOTE_WHAT, "cmd": "doctor.py note add --project %s" % w["proj"]}]
    assert "- [승인] %s → doctor.py note add --project %s" % (NOTE_WHAT, w["proj"]) in doctor.diag_text(data).splitlines()


def test_diag_note_none_when_present(doctor, tmp_path):
    w, repo = note_world(tmp_path)
    # note_add는 os.environ의 HOME을 본다 — 진단 시험에서는 파일과 제외 줄을 직접 쓴다
    (w["proj"] / "CLAUDE.local.md").write_text("\n".join([doctor.NOTE_BEGIN, *doctor.NOTE_LINES, doctor.NOTE_END]) + "\n", encoding="utf-8")
    ex = w["proj"] / ".git" / "info" / "exclude"; ex.parent.mkdir(exist_ok=True)
    ex.write_text("/CLAUDE.local.md\n", encoding="utf-8")
    data = dd(doctor, w, repo)
    assert note_todos(data) == [] and not any("두 줄" in n for n in data["self"]["notices"])
    (w["proj"] / ".gitignore").write_text("!CLAUDE.local.md\n", encoding="utf-8")
    data = dd(doctor, w, repo)
    assert "두 줄 파일을 git이 제외하지 않음 — 저장소에 올라갈 수 있음" in data["self"]["notices"]


def test_diag_note_none_when_above(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    top = tmp_path / "top"; top.mkdir(); git(tmp_path, top, "init", "-q", "-b", "main")
    (top / "CLAUDE.local.md").write_text("\n".join([doctor.NOTE_BEGIN, *doctor.NOTE_LINES, doctor.NOTE_END]) + "\n", encoding="utf-8")
    w["proj"] = top / "s"; w["proj"].mkdir()
    add_devkit(w, "local", project=w["proj"], version=repo_version(repo))
    install_tool(w, "effort-router")
    data = dd(doctor, w, repo)
    assert note_todos(data) == [] and not any("두 줄" in n for n in data["self"]["notices"])


def test_diag_note_needs_reach_and_router(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    git(tmp_path, w["proj"], "init", "-q", "-b", "main")
    add_devkit(w, "local", project=tmp_path / "other", version=repo_version(repo))
    install_tool(w, "effort-router")
    assert note_todos(dd(doctor, w, repo)) == []                       # devkit이 안 닿음
    (tmp_path / "b").mkdir()
    w2, repo2 = world_with_repo(tmp_path / "b")
    git(tmp_path / "b", w2["proj"], "init", "-q", "-b", "main")
    add_devkit(w2, "local", project=w2["proj"], version=repo_version(repo2))
    assert note_todos(dd(doctor, w2, repo2)) == []                      # effort-router가 ok가 아님


def test_diag_note_why_notice(doctor, tmp_path):
    w, repo = note_world(tmp_path)
    (w["proj"] / "AGENTS.md").write_text("a", encoding="utf-8")
    data = dd(doctor, w, repo)
    assert note_todos(data) == [] and "두 줄을 넣지 않음 — " + doctor.MSG_AGENTS in data["self"]["notices"]


@pytest.mark.parametrize("kind", ["not-git", "child-repo"])
def test_diag_note_wide_notice(doctor, tmp_path, kind):
    w, repo = note_world(tmp_path, proj_git=(kind == "child-repo"))
    if kind == "child-repo":
        c = w["proj"] / "c"; c.mkdir(); git(tmp_path, c, "init", "-q", "-b", "main")
    why = "git 저장소가 아닌 폴더" if kind == "not-git" else "바로 아래에 다른 git 저장소가 있는 폴더"
    data = dd(doctor, w, repo)
    assert note_todos(data) == []
    assert "두 줄 넣기를 묻지 않음 — %s라 아래 프로젝트에도 읽힘 · 넣으려면 doctor.py note show 로 본 뒤 직접 정함" % why in data["self"]["notices"]


def test_diag_note_unshowable_notice(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    w["proj"] = tmp_path / "한글p"; w["proj"].mkdir(); git(tmp_path, w["proj"], "init", "-q", "-b", "main")
    add_devkit(w, "local", project=w["proj"], version=repo_version(repo))
    install_tool(w, "effort-router")
    data = dd(doctor, w, repo)
    assert note_todos(data) == []
    assert "두 줄 넣기를 묻지 않음 — 프로젝트 길을 화면에 실을 수 없음 · 그 폴더에서 doctor.py note add 를 직접 침" in data["self"]["notices"]


def test_diag_note_old_body(doctor, tmp_path, monkeypatch):
    w, repo = note_world(tmp_path)
    old = ("옛 줄 하나.",)
    (w["proj"] / "CLAUDE.local.md").write_text("\n".join([doctor.NOTE_BEGIN, *old, doctor.NOTE_END]) + "\n", encoding="utf-8")
    monkeypatch.setattr(doctor, "PAST_BODIES_SHA256", (doctor.note_body_sha(list(old)),) + tuple(doctor.PAST_BODIES_SHA256))
    t = note_todos(dd(doctor, w, repo))
    assert len(t) == 1 and t[0]["what"] == NOTE_WHAT.replace("넣기", "지금 본문으로 바꾸기")


def test_skill_note_item_0101():
    t = SKILL.read_text(encoding="utf-8")
    assert "진단의 「할 일」에 그 줄이 나온 때" in t and "doctor.py note show --project <지금 프로젝트>" in t
    assert "(이 프로젝트에서 부른 때만)" not in t
    assert "`accept-read`)과 `note`에는" in t.splitlines()[7]


# ---------- 0.10.1 T10 ----------

HEAD_FMT = "- devkit이 켜진 곳: %d곳(깔린 기록 기준 · 설정에서 꺼 둔 곳 · 폴더가 없어진 곳도 센다)"
ALERT = "- (알림) 줄인 자리의 길 전체는 ~/.claude/plugins/installed_plugins.json 의 projectPath 칸에 있습니다"


def _fake_head(d):
    (d / ".git").mkdir(parents=True, exist_ok=True)
    (d / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")


def test_places_three(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    rv = repo_version(repo)
    add_devkit(w, "local", project=w["proj"], version=rv)
    add_devkit(w, "local", project=w["home"] / "other", version=rv)
    add_devkit(w, "local", project=tmp_path / "바깥 폴더" / "zz" / "p3", version=rv)
    lines = doctor.diag_text(dd(doctor, w, repo)).splitlines()
    i = lines.index(HEAD_FMT % 3)
    assert lines[i + 1:i + 6] == [
        "- 켜진 곳: 이 프로젝트 · local 범위 · 판 %s · in-place · 이 프로젝트에 닿음" % rv,
        "- 켜진 곳: ~/other · local 범위 · 판 %s · in-place · 이 프로젝트에 안 닿음" % rv,
        "- 켜진 곳: .../zz/p3 · local 범위 · 판 %s · in-place · 이 프로젝트에 안 닿음" % rv,
        ALERT,
        "- Codex의 AGENTS.md에 넣은 규칙 한 장: 없음(~/.codex/AGENTS.md)"]
    assert "바깥 폴더" not in "\n".join(lines)


def test_places_unshowable_gone_user(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "local", project=tmp_path / "zz" / "한글", version="0.1.0")
    add_devkit(w, "local", project=tmp_path / "gone", version="0.1.0", make_project=False)
    add_devkit(w, "user", version="0.1.0")
    lines = doctor.diag_text(dd(doctor, w, repo)).splitlines()
    assert HEAD_FMT % 3 in lines
    assert "- 켜진 곳: 자리를 보일 수 없음 · local 범위 · 판 0.1.0 · in-place · 이 프로젝트에 안 닿음" in lines
    assert any(l.startswith("- 켜진 곳: .../") and l.endswith(" · 폴더가 없어짐") for l in lines)
    assert "- 켜진 곳: 이 PC 전체 · user 범위 · 판 0.1.0 · in-place · 이 프로젝트에 닿음" in lines
    assert ALERT in lines


def test_places_none(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    lines = doctor.diag_text(dd(doctor, w, repo)).splitlines()
    assert "- devkit이 켜진 곳: 없음(깔린 기록이 없음)" in lines
    assert any(l.startswith("- Codex의 AGENTS.md에 넣은 규칙 한 장: ") for l in lines)
    assert not any(l.startswith("- 깔린 기록:") for l in lines)


def test_places_reach_stops_at_own_git(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    top = tmp_path / "top"; _fake_head(top)
    add_devkit(w, "local", project=top, version="0.1.0")
    w["proj"] = top / "sub"; w["proj"].mkdir()
    line = next(l for l in doctor.diag_text(dd(doctor, w, repo)).splitlines() if l.startswith("- 켜진 곳: "))
    assert line.endswith("/top · local 범위 · 판 0.1.0 · in-place · 이 프로젝트에 닿음") and line.startswith("- 켜진 곳: .../")
    w["proj"] = top / "own"; _fake_head(w["proj"])
    line = next(l for l in doctor.diag_text(dd(doctor, w, repo)).splitlines() if l.startswith("- 켜진 곳: "))
    assert line.endswith("이 프로젝트에 안 닿음")


def test_codex_line_states(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    rules = (repo / "kit" / "rules.md").read_bytes()
    a = w["home"] / ".codex" / "AGENTS.md"; a.parent.mkdir(parents=True)

    def line(env=None):
        return next(l for l in doctor.diag_text(dd(doctor, w, repo, env=env or w["env"])).splitlines() if l.startswith("- Codex"))
    a.write_bytes(b"mine\n" + doctor.NOTE_BEGIN.encode() + b"\n" + rules + doctor.NOTE_END.encode() + b"\n")
    assert line() == "- Codex의 AGENTS.md에 넣은 규칙 한 장: 있음(~/.codex/AGENTS.md)"
    a.write_bytes(doctor.NOTE_BEGIN.encode() + b"\nx\n" + doctor.NOTE_END.encode() + b"\n")
    assert line() == "- Codex의 AGENTS.md에 넣은 규칙 한 장: 손댄 흔적(~/.codex/AGENTS.md)"
    a.unlink(); a.mkdir()
    assert line() == "- Codex의 AGENTS.md에 넣은 규칙 한 장: 읽지 못함(~/.codex/AGENTS.md)"
    cx = tmp_path / "cx"; cx.mkdir()
    assert line(dict(w["env"], CODEX_HOME=str(cx))) == "- Codex의 AGENTS.md에 넣은 규칙 한 장: 없음(.../cx/AGENTS.md)"      # 홈 밖 길은 길 전체를 싣지 않는다(끝 두 칸)


def test_codex_block_parity(doctor):
    spec = importlib.util.spec_from_file_location("install_for_parity", str(KIT / "install.py"))
    inst_mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst_mod)
    assert (inst_mod.NOTE_BEGIN, inst_mod.NOTE_END) == (doctor.NOTE_BEGIN, doctor.NOTE_END)
    body = (KIT / "rules.md").read_bytes().splitlines()
    b, e = doctor.NOTE_BEGIN.encode(), doctor.NOTE_END.encode()
    good = b + b"\n" + b"\n".join(body) + b"\n" + e + b"\n"
    cases = [b"", b"mine\n", good, good.replace(b"\n", b"\r\n"), b + b"\n", e + b"\n" + b + b"\n",
             b + b"\nx\n" + e + b"\n", good + good]
    for data in cases:
        assert doctor._codex_block_state(data, body) == inst_mod._find_block(data, body)[0], data[:40]


def test_place_texts_elsewhere(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    add_devkit(w, "project", project=w["proj"], version=repo_version(repo))
    assert "devkit이 project 범위 기록으로 있음(이 프로젝트) — 알림만, 명령은 권하지 않음" in dd(doctor, w, repo)["self"]["notices"]
    p3 = tmp_path / "바깥 폴더" / "zz" / "p3"
    rc, text = doctor.self_after(w["cfg"], "local", p3, w["home"], None)
    assert rc == 1 and "(그 프로젝트 폴더 .../zz/p3 에서 돌립니다)" in text.splitlines()


# ---------- 0.10.1 T13 ----------

def test_missing_tool_text_in_subfolder(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    top = w["home"] / "big"; _fake_head(top)
    w["proj"] = top / "sub"; w["proj"].mkdir()
    t = next(t for t in dd(doctor, w, repo)["todo"] if (t["cmd"] or "").endswith("claude plugin install pstack@cursor-plugins --scope local"))
    assert t["what"] == ("pstack: 없음 — 깐다. 이 저장소 맨 위(~/big)의 `.claude/settings.local.json`에 `enabledPlugins`·`extraKnownMarketplaces` 줄이 생기고, "
                         "그 저장소 아래 다른 폴더에서 연 대화에도 켜진다")


def test_missing_tool_text_top_place_tail(doctor, tmp_path):
    # 6.5: 맨 위 자리를 `~/…`로 보일 수 없으면(길에 한글 폴더) 끝 두 칸
    w, repo = world_with_repo(tmp_path)
    top = w["home"] / "한글" / "x" / "big"; _fake_head(top)
    w["proj"] = top / "sub"; w["proj"].mkdir()
    t = next(t for t in dd(doctor, w, repo)["todo"] if (t["cmd"] or "").endswith("claude plugin install pstack@cursor-plugins --scope local"))
    assert t["what"] == ("pstack: 없음 — 깐다. 이 저장소 맨 위(.../x/big)의 `.claude/settings.local.json`에 `enabledPlugins`·`extraKnownMarketplaces` 줄이 생기고, "
                         "그 저장소 아래 다른 폴더에서 연 대화에도 켜진다")


def test_skill_new_tool_key_place():
    t = (KIT / "skills" / "doctor" / "SKILL.md").read_text(encoding="utf-8")
    assert "스크립트가 찍은 자리에 적는 열쇠" in t and "이 프로젝트 `.claude/settings.local.json`에 적는 열쇠" not in t
    assert "extraKnownMarketplaces" in t


# ---------- 0.10.1 T14 ----------

def test_dead_set_aside_in_table(doctor, tmp_path):
    w = fake_world(tmp_path)
    k = kit_copy(tmp_path)
    tp = k / "tools.json"; data = json.loads(tp.read_text(encoding="utf-8"))
    for t in data["tools"]:
        if t["id"] == "superpowers":
            t["use"] = False
    tp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    m = doctor.measure(k, w["cfg"], w["proj"], w["home"], "2026-11-26", env=w["env"])
    assert "내려 둔 도구가 표에 있음: superpowers" in m["dead"]


def test_dead_used_only_in_text(doctor, tmp_path):
    w = fake_world(tmp_path)
    k = tmp_path / "k2"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    tp = k / "tools.json"; data = json.loads(tp.read_text(encoding="utf-8"))
    for t in data["tools"]:
        if t["id"] == "superpowers":
            t["use"] = True
    tp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    m = doctor.measure(k, w["cfg"], w["proj"], w["home"], "2026-11-26", env=w["env"])
    assert "표에 없는 도구: superpowers" in m["dead"]                 # 표 밖 글 22줄에만 이름이 있다


def test_dead_real_table_zero_and_sample_fits(doctor, tmp_path):
    w = fake_world(tmp_path)
    assert doctor.measure(KIT, w["cfg"], w["proj"], w["home"], "2026-11-26", env=w["env"])["dead"] == []
    k = kit_copy(tmp_path)
    m = doctor.measure(k, w["cfg"], w["proj"], w["home"], "2026-11-26", env=w["env"])
    assert m["dead"] == [] and m["table_lines"] <= doctor.LIMIT_LINES and m["table_chars"] <= doctor.LIMIT_CHARS


# ---------- 0.10.1 T15 ----------

def test_skill_no_approved_without_a_watching_user():
    lines = (KIT / "skills" / "doctor" / "SKILL.md").read_text(encoding="utf-8").splitlines()
    hit = [l for l in lines if "지켜보지 않는 실행" in l]
    assert len(hit) == 1 and "`grow --approved`" in hit[0] and "`pull --approved`" in hit[0] and "치지 않는다" in hit[0] and "`fence --approved`" in hit[0] and "`block add`" in hit[0]
    assert len(lines) <= 60


def test_skill_test_break_line():
    lines = (KIT / "skills" / "doctor" / "SKILL.md").read_text(encoding="utf-8").splitlines()
    i = next(i for i, l in enumerate(lines) if l.startswith("- 승인받은 글·코드 고침"))
    assert lines[i + 1] == "- 시험이 깨지면 시험 파일을 스스로 고치지 않는다 — 멈추고, 깨진 시험 이름과 함께 알린다(그 고침은 커밋·푸시하지 않는다)."


# ---------- 0.10.2 012 ----------

@pytest.mark.parametrize("installed,written,lower", [
    ("1.3.0", "1.3.1", True),
    ("1.3.1", "1.3.0", False),
    ("1.9.0", "1.10.0", True),            # 글자로 견주면 뒤집히는 쌍
    ("1.10.0", "1.9.0", False),
    ("1.3", "1.3.0", False),              # 0 채움만 다르면 같은 판
    ("1.3.0", "1.3", False),
    ("0a1b2c3d4e5f", "1.3.1", False),     # 커밋 해시 꼴은 견줄 수 없음
    ("1.3.0", "0a1b2c3d4e5f", False),
    ("v1.2.3", "1.3.0", False),
    ("1.3.0-beta", "1.3.1", False),
    ("7", "8", False),                    # 숫자 하나는 견줄 수 없음
    ("", "1.0", False),
    ("١.٢", "2.0", False),                # 아라비아 숫자는 ASCII가 아님
    ("1.２", "1.3", False),               # 전각 숫자도 마찬가지
])
def test_lower_version_cases(doctor, installed, written, lower):
    assert doctor._lower_version(installed, written) is lower


def test_plan_record_keeps_higher_written(doctor, tmp_path):
    """다시 일으켜 보는 시험 — 적힌 판이 더 높으면 낮은 깔린 판으로 덮지 않는다(고침 전에는 1.3.0으로 덮었다)."""
    w, repo = world_with_repo(tmp_path)
    data = json.loads((repo / "kit" / "tools.json").read_text(encoding="utf-8"))
    sp = next(t for t in data["tools"] if t["id"] == "superpowers")
    sp["checked_version"] = "1.3.1"
    install_tool(w, "superpowers", version="1.3.0")
    skipped = []
    assert doctor.plan_record(data, w["cfg"], w["proj"], w["home"], "2026-12-02", skipped) is None
    assert skipped == [("superpowers", "1.3.0", "1.3.1")]
    sp["checked_version"] = "1.10.0"
    (w["cfg"] / "plugins" / "installed_plugins.json").unlink()      # 깔린 기록을 한 줄만 두려고 지운다
    install_tool(w, "superpowers", version="1.9.0")
    skipped = []
    assert doctor.plan_record(data, w["cfg"], w["proj"], w["home"], "2026-12-02", skipped) is None
    assert skipped == [("superpowers", "1.9.0", "1.10.0")]
    assert doctor.plan_record(data, w["cfg"], w["proj"], w["home"], "2026-12-02") is None      # skipped 없이 불러도 같은 답


@pytest.mark.parametrize("ver", ["0a1b2c3d4e5f", "v1.2.3", "1.3.0-beta"])
def test_plan_record_unrankable_version_still_written(doctor, tmp_path, ver):
    w, repo = world_with_repo(tmp_path)
    data = json.loads((repo / "kit" / "tools.json").read_text(encoding="utf-8"))
    next(t for t in data["tools"] if t["id"] == "superpowers")["checked_version"] = "1.3.1"
    install_tool(w, "superpowers", version=ver)
    skipped = []
    new = doctor.plan_record(data, w["cfg"], w["proj"], w["home"], "2026-12-02", skipped)
    assert new is not None and skipped == []
    assert next(t for t in new["tools"] if t["id"] == "superpowers")["checked_version"] == ver


def test_diag_lower_version_notice(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "superpowers", version="7.0.1")        # 적힌 판은 7.0.2
    data = dd(doctor, w, repo)
    assert not any("doctor.py record" in (t["cmd"] or "") for t in data["todo"])
    want = doctor.SKIP_LOWER % ("superpowers", "7.0.1", "7.0.2")
    assert want in data["self"]["notices"]
    assert "- 알림: 적지 않음: superpowers — 이 PC의 깔린 판 7.0.1가 적힌 판 7.0.2보다 낮습니다" in doctor.diag_text(data).splitlines()


# ---------- 0.10.2 grow ----------

GROW_URL = "https://example.org/zz/demo-app.git"
GROW_LINE = "- 2026-12-02 05:03:%02dZ | 고치기 | 2 | pstack | 덕 | -"


def grow_lines(w, n):
    place = w["home"] / ".devkit-grow" / "results"
    place.mkdir(parents=True, exist_ok=True)
    (place / "results.md").write_text("".join(GROW_LINE % i + "\n" for i in range(n)), encoding="utf-8")


def grow_copy(w):
    """사본 자리만 갖춘다(주소는 https 글만 — 망에 나가지 않는다)."""
    cd = w["home"] / ".devkit-grow" / "copy.git"
    cd.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(cd)], env=w["env"], check=True, timeout=60, stdin=subprocess.DEVNULL)
    subprocess.run(["git", "config", "--file", str(cd / "config"), "remote.origin.url", GROW_URL], env=w["env"], check=True, timeout=60,
                   stdin=subprocess.DEVNULL)


def section(text, head):
    lines = text.splitlines()
    i = lines.index(head)
    j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("## ") or lines[k] == ""), len(lines))
    return lines[i:j]


def test_diag_grow_section_empty_home(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    text = doctor.diag_text(dd(doctor, w, repo))
    lines = text.splitlines()
    assert lines.index("## 잰 것") < lines.index("## 자라는 목록") < lines.index("## 할 일")
    assert section(text, "## 자라는 목록") == [
        "## 자라는 목록", "- 자리: ~/.devkit-grow (없음)", "- 남긴 결과: 0건(꼴이 다른 줄 0)", "- 사본: 없음",
        "- 알림: 사본 주소가 없습니다 — 이 PC의 남긴 결과는 이 PC에만 있습니다"]
    assert lines[lines.index("## 자라는 목록") + 5] == ""
    assert not any("doctor.py grow" in l for l in lines[lines.index("## 할 일"):])


def test_diag_grow_ask_address_todo(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    grow_lines(w, 2)
    text = doctor.diag_text(dd(doctor, w, repo))
    assert "- 자리: ~/.devkit-grow (있음)" in text.splitlines()
    assert "- 남긴 결과: 2건(꼴이 다른 줄 0)" in text.splitlines()
    assert ("- [승인] 자라는 목록의 비공개 사본 주소를 사용자에게 묻는다(이 PC의 남긴 결과 2줄) → doctor.py grow --copy <주소>"
            in text.splitlines())


def test_diag_grow_sync_todo(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    install_tool(w, "superpowers", version="7.0.3")          # record 할 일이 같이 나온다
    grow_lines(w, 1)
    grow_copy(w)
    data = dd(doctor, w, repo)
    text = doctor.diag_text(data)
    sec = section(text, "## 자라는 목록")
    assert "- 사본: 있음(example.org/…/demo-app.git)" in sec
    assert not any(l.startswith("- 알림") for l in sec)
    want = "- [묻지 않음] 자라는 목록을 사본과 맞춘다(올릴 줄이 있으면 보이고 묻는다) → doctor.py grow"
    assert want in text.splitlines()
    assert not any("--copy <주소>" in l for l in text.splitlines())
    cs = cmds(data)
    assert cs.index("doctor.py record") < cs.index("doctor.py grow")


def test_diag_grow_writes_nothing(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    before = snap(w["home"])
    text = doctor.diag_text(dd(doctor, w, repo))
    assert snap(w["home"]) == before
    assert not (w["home"] / ".devkit-grow").exists()
    assert text.splitlines()[-1] == "망에 나가지 않았습니다."
    grow_lines(w, 2)
    grow_copy(w)
    before = snap(w["home"])
    text = doctor.diag_text(dd(doctor, w, repo))
    assert snap(w["home"]) == before
    assert text.splitlines()[-1] == "망에 나가지 않았습니다."


def test_diag_does_not_reach_the_copy_over_the_network(doctor, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(KIT / "scripts"))
    import grow
    w, repo = world_with_repo(tmp_path)
    grow_copy(w)

    def boom(*a, **k):
        raise AssertionError("진단이 맞추기를 불렀다")

    real = grow._run
    seen = []

    def only_config_file(args):
        a = [str(x) for x in args]
        seen.append(a)
        # 진단이 사본에 하는 git은 설정 한 줄을 읽는 `config --file <파일> …` 하나뿐이다 — 그 밖의 호출은 어느 것이든 터진다
        if a[:2] != ["config", "--file"]:
            raise AssertionError("진단이 설정 읽기 밖의 git을 불렀다: " + (a[0] if a else ""))

    def guard(args, env, net=False, **kw):
        if net:
            raise AssertionError("진단이 사본에 망을 냈다")
        only_config_file(args)
        return real(args, env, net=net, **kw)

    class SubprocessGuard(object):
        """grow가 _run을 거치지 않고 subprocess를 곧장 부르는 길도 같은 잣대로 막는다."""
        PIPE = subprocess.PIPE
        DEVNULL = subprocess.DEVNULL
        TimeoutExpired = subprocess.TimeoutExpired

        @staticmethod
        def run(cmd, *a, **k):
            assert cmd[0] == "git"
            only_config_file(cmd[1:])
            return subprocess.run(cmd, *a, **k)

    monkeypatch.setattr(grow, "subprocess", SubprocessGuard)
    monkeypatch.setattr(grow, "run", boom)
    monkeypatch.setattr(grow, "_run", guard)
    data = dd(doctor, w, repo)
    # 불리면 터지는 것으로 바꿔 끼웠다 — diag_data가 불렀다면 data["grow"]가 {"error": ...}가 된다
    assert "error" not in data["grow"] and data["grow"]["copy"] is not None
    assert seen and all(a[:2] == ["config", "--file"] for a in seen)           # 시험이 실제로 git 호출을 지켜보았다
    assert "## 자라는 목록" in doctor.diag_text(data)



def test_diag_grow_state_error(doctor, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(KIT / "scripts"))
    import grow
    w, repo = world_with_repo(tmp_path)

    def boom(home, env=None):
        raise OSError("x")

    monkeypatch.setattr(grow, "state", boom)
    data = dd(doctor, w, repo)
    assert data["grow"] == {"error": "OSError"}
    text = doctor.diag_text(data)
    assert section(text, "## 자라는 목록") == ["## 자라는 목록", "- 읽지 못함(OSError)"]
    assert text.splitlines()[-1] == "망에 나가지 않았습니다."


def test_diag_grow_no_home(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    data = doctor.diag_data(w["cfg"], w["proj"], None, Path(repo) / "kit", fetch=False, env=w["env"])
    assert data["grow"] is None
    assert section(doctor.diag_text(data), "## 자라는 목록") == ["## 자라는 목록", "- 자리: 홈 폴더를 찾지 못함"]


def test_diag_grow_other_keys_unchanged(doctor, tmp_path):
    w, repo = world_with_repo(tmp_path)
    data = dd(doctor, w, repo)
    assert set(data) == {"self", "git", "tools", "measure", "todo", "fetched", "grow", "grown"}


def test_doctor_skill_grow_lines():
    t = SKILL.read_text(encoding="utf-8")
    L = t.splitlines()
    for s in ("doctor.py grow --approved", "doctor.py grow --copy", "--unverified", "사용자가 승인한 뒤에만", "짐작해 만들지 않",
              "샌드박스", "한마디를 묻지 않는다"):
        assert s in t, s
    step = next(l for l in L if l.startswith("2. 「할 일」"))
    assert step.index("`doctor.py record`") < step.index("`doctor.py grow`")
    assert len(L) <= 60
    assert L[-1].startswith("한 일과 안 한 일(뺀 번호 포함)을 `됨` `안 됨`")
    assert "--force" not in t and "--all" not in t
