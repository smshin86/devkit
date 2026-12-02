"""doctor의 쓰는 하위 명령(pull · record · read-diff · accept-read · self) 시험.

git을 바꾸는 명령은 전부 tmp_path 아래 임시 저장소에서만 돈다. 원격은 tmp_path의 bare 저장소뿐이다.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

KIT = Path(__file__).resolve().parents[1] / "kit"
DOCTOR = KIT / "scripts" / "doctor.py"

FAKE = b"zzFAKEvalue9\n"
SKILL_MD = "---\nname: x\ndescription: y\n---\nbody\n"
PLUGINS = {"superpowers": "superpowers@claude-plugins-official", "pstack": "pstack@cursor-plugins"}
GITCONFIG = "[user]\n\tname = zz\n\temail = zz@example.org\n[init]\n\tdefaultBranch = main\n[commit]\n\tgpgsign = false\n"
NO_REPO = "devkit 저장소를 찾지 못했습니다"
SW_CMD = ("config", "--local", "devkit.autopush")


@pytest.fixture
def doctor():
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


def genv(tmp_path):
    gc = tmp_path / "gitconfig"
    if not gc.exists():
        gc.write_text(GITCONFIG, encoding="utf-8")
    return {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "CLAUDE_CONFIG_DIR": str(tmp_path / "home" / ".claude"),
            "GIT_CONFIG_GLOBAL": str(gc), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(tmp_path),
            "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}


def gitrc(w, repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env=w["env"], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)


def git(w, repo, *args):
    r = gitrc(w, repo, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout.decode("utf-8")


def world(tmp_path):
    """tmp_path 아래: remote.git(bare) · repo(kit 사본 + 첫 커밋 + 원격에 올림) · home · proj."""
    w = {"tmp": tmp_path, "env": genv(tmp_path), "home": tmp_path / "home", "proj": tmp_path / "proj",
         "repo": tmp_path / "repo", "remote": tmp_path / "remote.git", "other": tmp_path / "other"}
    w["cfg"] = w["home"] / ".claude"
    w["home"].mkdir(); w["proj"].mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(w["remote"])], env=w["env"], check=True, timeout=60)
    shutil.copytree(str(KIT), str(w["repo"] / "kit"), ignore=shutil.ignore_patterns("__pycache__"))
    tp = w["repo"] / "kit" / "tools.json"
    data = json.loads(tp.read_text(encoding="utf-8"))
    for t in data["tools"]:
        if t["id"] == "superpowers":
            t["checked_version"], t["checked_commit"], t["checked_on"] = "7.0.2", "a" * 40, "2026-11-20"
            t["use"] = True  # 진짜 목록에서는 내려 두었다 — 여기서는 켜서 Skill로 부르는 도구의 견본으로 쓴다
        if t["id"] == "pstack":
            t["checked_commit"] = "d" * 40
    tp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    git(w, w["repo"], "init", "-q", "-b", "main")
    git(w, w["repo"], "add", "-A")
    git(w, w["repo"], "commit", "-q", "-m", "init")
    git(w, w["repo"], "remote", "add", "origin", str(w["remote"]))
    git(w, w["repo"], "push", "-q", "-u", "origin", "main")
    return w


def tools_path(w):
    return w["repo"] / "kit" / "tools.json"


def tools_bytes(w):
    return tools_path(w).read_bytes()


def count(w):
    return int(git(w, w["repo"], "rev-list", "--count", "HEAD").strip())


def head(w):
    return git(w, w["repo"], "rev-parse", "HEAD").strip()


def remote_head(w):
    return git(w, w["remote"], "rev-parse", "main").strip()


def switch(w, value="true"):
    git(w, w["repo"], *SW_CMD, value)


def set_market(w, source=None, extra=None):
    f = w["cfg"] / "plugins" / "known_marketplaces.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    src = source if source is not None else {"source": "directory", "path": str(w["repo"] / "kit")}
    data = {"devkit": {"source": src, "installLocation": str(w["repo"] / "kit")}}
    data.update(extra or {})
    f.write_text(json.dumps(data), encoding="utf-8")


def write_records(w, plug, recs):
    f = w["cfg"] / "plugins" / "installed_plugins.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"version": 2, "plugins": {}}
    data["plugins"].setdefault(plug, []).extend(recs)
    f.write_text(json.dumps(data), encoding="utf-8")


def install(w, tool_id, scope="user", version="1.0.0", sha="a" * 40):
    """도구의 probe 파일을 만들고 깔린 기록을 한 줄 더한다(도구 목록은 tools.json 원본에서 읽는다)."""
    tool = next(t for t in json.loads((KIT / "tools.json").read_text(encoding="utf-8"))["tools"] if t["id"] == tool_id)
    root = w["cfg"] / "plugins" / "cache" / "m" / tool_id / version
    for rel in tool["probe"]:
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if rel in tool["read"]:
            f.write_bytes(FAKE)
        elif rel.endswith("SKILL.md"):
            f.write_text(SKILL_MD, encoding="utf-8")
        else:
            f.write_text("{}\n", encoding="utf-8")
    rec = {"scope": scope, "installPath": str(root), "version": version, "installedAt": "2026-01-01T00:00:00.000Z",
           "lastUpdated": "2026-01-01T00:00:00.000Z"}
    if scope != "user":
        rec["projectPath"] = str(w["proj"])
    if sha is not None:
        rec["gitCommitSha"] = sha
    write_records(w, tool["plugin"], [rec])
    return root


def add_devkit(w, scope="local", version="0.2.0"):
    ip = w["cfg"] / "plugins" / "cache" / "devkit" / "devkit" / version
    ip.mkdir(parents=True, exist_ok=True)
    rec = {"scope": scope, "installPath": str(ip), "version": version, "installedAt": "2026-01-01T00:00:00.000Z",
           "lastUpdated": "2026-01-01T00:00:00.000Z"}
    if scope != "user":
        rec["projectPath"] = str(w["proj"])
    write_records(w, "devkit@devkit", [rec])


def run(w, *args, cwd=None):
    r = subprocess.run([sys.executable, str(w["repo"] / "kit" / "scripts" / "doctor.py"), *args],
                       cwd=str(cwd if cwd is not None else w["repo"]), env=w["env"], capture_output=True, timeout=120,
                       stdin=subprocess.DEVNULL)
    out = r.stdout.decode("utf-8"); err = r.stderr.decode("utf-8")
    assert "Traceback" not in out + err
    return r.returncode, out, err


def other_push(w, edits):
    """둘째 사본에서 파일을 바꿔 원격에 올린다. edits: {상대 길: 덧붙일 글 또는 (json 고치는 함수)}."""
    other = w["other"]
    if not other.exists():
        subprocess.run(["git", "clone", "-q", str(w["remote"]), str(other)], env=w["env"], check=True, timeout=60)
    for rel, how in edits.items():
        f = other / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if callable(how):
            data = json.loads(f.read_text(encoding="utf-8"))
            how(data)
            f.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            f.write_text((f.read_text(encoding="utf-8") if f.exists() else "") + how, encoding="utf-8")
    git(w, other, "add", "-A")
    git(w, other, "commit", "-q", "-m", "other")
    git(w, other, "push", "-q", "origin", "HEAD:main")


def tool_of(data, tid):
    return next(t for t in data["tools"] if t["id"] == tid)


def head_tools(w, rev="HEAD"):
    return json.loads(git(w, w["repo"], "show", rev + ":kit/tools.json"))


@pytest.fixture
def fake_environ(monkeypatch):
    """함수를 직접 부르는 시험이 진짜 환경의 git 설정을 읽지 않게 os.environ을 가짜로 바꿔 끼운다."""
    def put(w):
        monkeypatch.setattr(os, "environ", dict(w["env"]))
    return put


# ---------- record ----------

def ready(tmp_path, version="7.0.3", sha="b" * 40, on=True):
    w = world(tmp_path)
    set_market(w)
    install(w, "superpowers", version=version, sha=sha)
    if on:
        switch(w)
    return w


def unchanged(w, before_bytes, before_count, before_remote):
    assert tools_bytes(w) == before_bytes
    assert count(w) == before_count
    assert remote_head(w) == before_remote


def test_record_commits_and_pushes(tmp_path):
    w = ready(tmp_path)
    n = count(w); other_before = head_tools(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 0, out
    assert count(w) == n + 1
    assert git(w, w["repo"], "show", "--name-only", "--format=", "HEAD").split() == ["kit/tools.json"]
    assert remote_head(w) == head(w)
    sp = tool_of(head_tools(w), "superpowers")
    assert (sp["checked_version"], sp["checked_commit"], sp["checked_on"]) == ("7.0.3", "b" * 40, "2026-11-27")
    after = head_tools(w)
    for t in other_before["tools"]:
        if t["id"] != "superpowers":
            assert tool_of(after, t["id"]) == t
    diff = git(w, w["repo"], "diff", "HEAD~1", "-U0")
    assert len([ln for ln in diff.splitlines() if re.match(r"^\+[^+]", ln)]) == 3


@pytest.mark.parametrize("value", [None, "false", "maybe"])
def test_record_switch(tmp_path, value):
    w = ready(tmp_path, on=False)
    if value is not None:
        git(w, w["repo"], *SW_CMD, value)
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)
    assert "7.0.3" in out


def test_record_hand_edited(tmp_path):
    w = ready(tmp_path)
    tools_path(w).write_bytes(tools_bytes(w) + b" ")
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)
    git(w, w["repo"], "add", "kit/tools.json")
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_behind(tmp_path):
    w = ready(tmp_path)
    other_push(w, {"note.txt": "x\n"})
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_diverged(tmp_path):
    w = ready(tmp_path)
    other_push(w, {"note.txt": "x\n"})
    (w["repo"] / "mine.txt").write_text("m\n", encoding="utf-8")
    git(w, w["repo"], "add", "mine.txt"); git(w, w["repo"], "commit", "-q", "-m", "mine")
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_no_upstream(tmp_path):
    w = ready(tmp_path)
    git(w, w["repo"], "branch", "--unset-upstream")
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_detached(tmp_path):
    w = ready(tmp_path)
    git(w, w["repo"], "checkout", "-q", "--detach")
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_not_main(tmp_path):
    w = ready(tmp_path)
    git(w, w["repo"], "checkout", "-q", "-b", "side")
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_fetch_fails(tmp_path):
    w = ready(tmp_path)
    git(w, w["repo"], "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_ahead_commits_only(tmp_path):
    w = ready(tmp_path)
    (w["repo"] / "mine.txt").write_text("m\n", encoding="utf-8")
    git(w, w["repo"], "add", "mine.txt"); git(w, w["repo"], "commit", "-q", "-m", "mine")
    n, r = count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 0, out
    assert count(w) == n + 1
    assert git(w, w["repo"], "show", "--name-only", "--format=", "HEAD").split() == ["kit/tools.json"]
    assert remote_head(w) == r                       # 사용자 커밋을 같이 올리지 않는다
    assert "푸시하지 않았습니다" in out


def test_record_other_staged_file_stays(tmp_path):
    w = ready(tmp_path)
    (w["repo"] / "x.txt").write_text("x\n", encoding="utf-8")
    git(w, w["repo"], "add", "x.txt")
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 0, out
    assert git(w, w["repo"], "show", "--name-only", "--format=", "HEAD").split() == ["kit/tools.json"]
    assert git(w, w["repo"], "diff", "--cached", "--name-only").split() == ["x.txt"]


def test_record_upstream_not_main_commits_only(tmp_path):
    w = ready(tmp_path)
    git(w, w["repo"], "push", "-q", "origin", "main:other")
    git(w, w["repo"], "branch", "--set-upstream-to=origin/other", "main")
    n, r = count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 0, out
    assert count(w) == n + 1
    assert remote_head(w) == r
    assert "푸시하지 않았습니다" in out and "origin/main이 아님" in out


def test_record_commit_fails_restores(tmp_path):
    w = ready(tmp_path)
    hook = w["repo"] / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    os.chmod(str(hook), 0o755)
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1
    unchanged(w, b, n, r)
    assert "커밋하지 못했습니다" in out


def test_record_staged_tools_stops(tmp_path):
    w = ready(tmp_path)
    head_bytes = tools_bytes(w)
    data = json.loads(head_bytes.decode("utf-8"))
    tool_of(data, "superpowers")["license"] = "Zzz"
    tools_path(w).write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    git(w, w["repo"], "add", "kit/tools.json")
    tools_path(w).write_bytes(head_bytes)                         # 작업 파일만 HEAD 내용으로 되돌림 → status는 MM
    assert git(w, w["repo"], "status", "--porcelain", "--", "kit/tools.json").startswith("MM")
    cached = git(w, w["repo"], "diff", "--cached")
    assert cached != ""
    n, r = count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 1 and "커밋하지 않은 손질이 있습니다" in out, out
    assert git(w, w["repo"], "diff", "--cached") == cached
    unchanged(w, head_bytes, n, r)


def test_record_empty_commit_not_written(doctor, tmp_path):
    w = world(tmp_path)
    install(w, "superpowers", version="7.0.2", sha=None)          # 깔린 기록에 gitCommitSha가 없음 · 판은 확인한 판과 같음
    data = json.loads(tools_bytes(w).decode("utf-8"))
    assert tool_of(data, "superpowers")["checked_commit"] != ""
    assert doctor.plan_record(data, w["cfg"], w["proj"], w["home"], "2026-11-27") is None


def test_record_push_skipped_when_hook_changes_non_facts(tmp_path):
    w = ready(tmp_path)
    hook = w["repo"] / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nsed -i 's/\"license\": \"MIT\"/\"license\": \"Zzz\"/' kit/tools.json\ngit add kit/tools.json\n", encoding="utf-8")
    os.chmod(str(hook), 0o755)
    n, r = count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert count(w) == n + 1, out                                  # 훅이 바꾼 채로 커밋은 되었다
    assert git(w, w["repo"], "show", "HEAD:kit/tools.json").count('"Zzz"') >= 1, "훅이 이 커밋 길에서 먹지 않음"
    assert rc == 1 and "푸시하지 않았습니다: 커밋에 사실 칸 밖이 바뀜" in out, out
    assert remote_head(w) == r


def test_swap_tools_atomic_failure_leaves_original(doctor, tmp_path, monkeypatch):
    d = tmp_path / "swap"
    d.mkdir()
    path = d / "tools.json"
    old_bytes = b'{"keep": 1}\n'
    path.write_bytes(old_bytes)

    def boom(*a, **k):
        raise OSError("zz")

    monkeypatch.setattr(os, "replace", boom)
    new = json.loads(tools_bytes_of_kit())
    assert doctor._swap_tools(path, old_bytes, new, lambda again: True) is False
    assert path.read_bytes() == old_bytes
    assert sorted(x.name for x in d.iterdir()) == ["tools.json"]


def test_swap_tools_atomic_success_leaves_no_temp(doctor, tmp_path):
    d = tmp_path / "swap"
    d.mkdir()
    path = d / "tools.json"
    old_bytes = tools_bytes_of_kit()
    path.write_bytes(old_bytes)
    new = json.loads(old_bytes)
    new["tools"][0]["checked_on"] = "2026-11-27"
    assert doctor._swap_tools(path, old_bytes, new, lambda again: True) is True
    assert json.loads(path.read_bytes()) == new
    assert sorted(x.name for x in d.iterdir()) == ["tools.json"]


def tools_bytes_of_kit():
    return (KIT / "tools.json").read_bytes()


def test_record_nothing_to_do(tmp_path):
    w = ready(tmp_path, version="7.0.2", sha="a" * 40)
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 0
    assert "적을 것 없음" in out
    unchanged(w, b, n, r)


def test_record_bad_today(tmp_path):
    w = ready(tmp_path)
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    for bad in ("2026-13-40", "yesterday"):
        rc, out, err = run(w, "record", "--today", bad)
        assert rc == 1
    unchanged(w, b, n, r)


def test_record_needs_repo_from_market(tmp_path):
    w = ready(tmp_path)
    (w["cfg"] / "plugins" / "known_marketplaces.json").unlink()
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")      # 스크립트가 저장소 안에 있어도 대체로 찾지 않는다
    assert rc == 1 and NO_REPO in out
    unchanged(w, b, n, r)
    rc, out, err = run(w, "record", "--today", "2026-11-27", "--repo", str(w["repo"]))
    assert rc == 0, out
    assert count(w) == n + 1


def test_write_record_outside_checked_stops(doctor, tmp_path, fake_environ):
    w = ready(tmp_path)
    fake_environ(w)
    data = json.loads(tools_bytes(w).decode("utf-8"))
    sp = tool_of(data, "superpowers")
    sp["use"] = False
    sp["checked_version"] = "7.0.3"
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, text = doctor.write_record(w["repo"], data)
    assert rc == 1
    unchanged(w, b, n, r)


def test_write_record_bad_shape_stops(doctor, tmp_path, fake_environ):
    w = ready(tmp_path)
    fake_environ(w)
    data = json.loads(tools_bytes(w).decode("utf-8"))
    data["version"] = 2
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, text = doctor.write_record(w["repo"], data)
    assert rc == 1
    unchanged(w, b, n, r)


def test_record_read_tool_untouched(doctor, tmp_path):
    w = world(tmp_path)
    install(w, "pstack", version="1.0.0", sha="c" * 40)
    data = json.loads(tools_bytes(w).decode("utf-8"))
    assert doctor.plan_record(data, w["cfg"], w["proj"], w["home"], "2026-11-27") is None
    install(w, "superpowers", version="7.0.3", sha="b" * 40)
    new = doctor.plan_record(data, w["cfg"], w["proj"], w["home"], "2026-11-27")
    assert new is not None
    assert tool_of(new, "pstack") == tool_of(data, "pstack")
    assert tool_of(new, "superpowers")["checked_version"] == "7.0.3"
    assert tool_of(data, "superpowers")["checked_version"] == "7.0.2"          # 들어온 목록은 그대로


def test_no_force_in_source():
    text = DOCTOR.read_text(encoding="utf-8")
    for bad in ("--force", '"-f"', "push --mirror", "--no-verify"):
        assert bad not in text
    # 영어 낱말 push(설정 열쇠 이름 devkit.autopush의 한 덩이는 낱말이 아니다)가 든 줄은 실제로 미는 그 줄 하나뿐이다
    assert len([ln for ln in text.splitlines() if re.search(r"\bpush\b", ln, re.IGNORECASE)]) == 1


# ---------- pull ----------

def pull_world(tmp_path):
    w = world(tmp_path)
    set_market(w)
    return w


def test_pull_facts_only_fast_forward(tmp_path):
    w = pull_world(tmp_path)
    other_push(w, {"kit/tools.json": lambda d: tool_of(d, "superpowers").update({"checked_on": "2026-11-25"})})
    rc, out, err = run(w, "pull")
    assert rc == 0, out
    assert head(w) == remote_head(w)


@pytest.mark.parametrize("path", ["kit/conduct.md", "kit/scripts/conduct.py", "kit/hooks/hooks.json"])
def test_pull_other_files_needs_approval(tmp_path, path):
    w = pull_world(tmp_path)
    before = head(w)
    other_push(w, {path: "\n"})
    rc, out, err = run(w, "pull")
    assert rc == 2, out
    assert head(w) == before
    assert path in out
    lines = [ln for ln in out.splitlines() if path in ln]
    if "/scripts/" in path or "/hooks/" in path:
        assert all(ln.startswith("[훅 코드]") for ln in lines)
    else:
        assert not any("[훅 코드]" in ln for ln in lines)
    assert out.splitlines()[-1] == "승인되면: doctor.py pull --approved " + remote_head(w) + ":" + before


def test_pull_rename_shows_original_name(tmp_path):
    w = pull_world(tmp_path)
    before = head(w)
    other = w["other"]
    subprocess.run(["git", "clone", "-q", str(w["remote"]), str(other)], env=w["env"], check=True, timeout=60)
    git(w, other, "mv", "kit/scripts/conduct.py", "moved-away.txt")
    git(w, other, "commit", "-q", "-m", "mv")
    git(w, other, "push", "-q", "origin", "HEAD:main")
    rc, out, err = run(w, "pull")
    assert rc == 2, out
    assert head(w) == before
    lines = [ln for ln in out.splitlines() if "kit/scripts/conduct.py" in ln]
    assert lines and all(ln.startswith("[훅 코드]") for ln in lines), out
    assert "moved-away.txt" in out


def _edit_license(d):
    tool_of(d, "superpowers").update({"license": "Apache-2.0"})


def _edit_pstack_commit(d):
    tool_of(d, "pstack").update({"checked_commit": "e" * 40})


@pytest.mark.parametrize("edit", [_edit_license, _edit_pstack_commit])
def test_pull_tools_non_fact_needs_approval(tmp_path, edit):
    w = pull_world(tmp_path)
    before = head(w)
    other_push(w, {"kit/tools.json": edit})
    rc, out, err = run(w, "pull")
    assert rc == 2 and head(w) == before


def test_pull_approved(tmp_path):
    w = pull_world(tmp_path)
    before = head(w)
    other_push(w, {"kit/conduct.md": "\n"})
    rc, out, err = run(w, "pull")
    assert rc == 2
    c = out.splitlines()[-1].split()[-1]
    r, h = c.split(":")
    assert h == before
    rc, out2, err = run(w, "pull", "--approved", "f" * 40)
    assert rc == 1 and head(w) == before
    assert "<원격 커밋>:<내 자리 커밋> 꼴" in out2
    rc, out2, err = run(w, "pull", "--approved", "f" * 40 + ":" + before)
    assert rc == 1 and head(w) == before
    assert "보인 뒤에 원격이나 내 자리가 바뀌었습니다" in out2
    rc, out2, err = run(w, "pull", "--approved", "zz")
    assert rc == 1 and head(w) == before
    rc, out2, err = run(w, "pull", "--approved", c)
    assert rc == 0, out2
    assert head(w) == r == remote_head(w)


def test_pull_nothing_behind(tmp_path):
    w = pull_world(tmp_path)
    rc, out, err = run(w, "pull")
    assert rc == 0 and "뒤진 것 없음" in out


def test_pull_hides_odd_names(tmp_path):
    w = pull_world(tmp_path)
    other_push(w, {"kit/a b.txt": "x\n"})
    rc, out, err = run(w, "pull")
    assert rc == 2
    assert "a b" not in out
    assert "(이름을 보일 수 없는 파일 1개)" in out


def test_pull_needs_repo_from_market(tmp_path):
    w = pull_world(tmp_path)
    (w["cfg"] / "plugins" / "known_marketplaces.json").unlink()
    rc, out, err = run(w, "pull")
    assert rc == 1 and NO_REPO in out
    rc, out, err = run(w, "pull", "--repo", str(w["proj"]))
    assert rc == 1 and NO_REPO in out
    rc, out, err = run(w, "pull", "--repo", str(w["repo"] / "kit"))     # git 맨 위가 아님
    assert rc == 1 and NO_REPO in out
    rc, out, err = run(w, "pull", "--repo", str(w["repo"]))
    assert rc == 0, out


def _dirty_untracked(w):
    (w["repo"] / "new.txt").write_text("n\n", encoding="utf-8")


def _dirty_tracked(w):
    (w["repo"] / "kit" / "rules.md").write_text("x\n", encoding="utf-8")


def _ahead(w):
    (w["repo"] / "mine.txt").write_text("m\n", encoding="utf-8")
    git(w, w["repo"], "add", "mine.txt"); git(w, w["repo"], "commit", "-q", "-m", "mine")


def _side(w):
    git(w, w["repo"], "checkout", "-q", "-b", "side")


def _no_upstream(w):
    git(w, w["repo"], "branch", "--unset-upstream")


def _detached(w):
    git(w, w["repo"], "checkout", "-q", "--detach")


@pytest.mark.parametrize("state", [_dirty_untracked, _dirty_tracked, _ahead, _side, _no_upstream, _detached])
def test_pull_refuses(tmp_path, state):
    w = pull_world(tmp_path)
    other_push(w, {"kit/conduct.md": "\n"})
    git(w, w["repo"], "fetch", "-q", "origin")
    state(w)
    before = head(w)
    rc, out, err = run(w, "pull")
    assert rc == 1, out
    assert head(w) == before


def test_pull_fetch_fails(tmp_path):
    w = pull_world(tmp_path)
    git(w, w["repo"], "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    before = head(w)
    rc, out, err = run(w, "pull")
    assert rc == 1 and "원격에서 받지 못했습니다" in out
    assert head(w) == before


# ---------- self ----------

def test_self_copy_prints_update(tmp_path):
    w = world(tmp_path)
    set_market(w, source={"source": "github", "repo": "zz/devkit"})
    add_devkit(w, "local", version="0.0.1")
    rc, out, err = run(w, "self", "--repo", str(w["repo"]))
    assert rc == 2, out
    assert "claude plugin update devkit@devkit --scope local" in out
    assert "proj" in out


def test_self_copy_dirty_kit(tmp_path):
    w = world(tmp_path)
    set_market(w, source={"source": "github", "repo": "zz/devkit"})
    add_devkit(w, "local", version="0.0.1")
    (w["repo"] / "kit" / "rules.md").write_text("한 줄 더\n", encoding="utf-8")
    rc, out, err = run(w, "self", "--repo", str(w["repo"]))
    assert rc == 1, out
    assert "claude plugin update" not in out


def repo_ver(w):
    return json.loads((w["repo"] / "kit" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]


def self_in_proc(doctor, w):
    return doctor.self_check(w["cfg"], w["proj"], w["repo"] / "kit", w["home"], w["env"])


def test_in_place_live_default_true(doctor):
    assert doctor.IN_PLACE_LIVE is True


def test_self_in_place(doctor, tmp_path, monkeypatch):
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version=repo_ver(w))
    monkeypatch.setattr(doctor, "IN_PLACE_LIVE", True)
    rc, text = self_in_proc(doctor, w)
    assert rc == 0, text
    assert "새 대화부터 적용됩니다" in text
    assert "claude plugin update" not in text


def test_self_in_place_version_differs(doctor, tmp_path, monkeypatch):
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version="0.0.1")
    monkeypatch.setattr(doctor, "IN_PLACE_LIVE", True)
    rc, text = self_in_proc(doctor, w)
    assert rc == 2, text
    assert "새 대화부터 적용됩니다" in text
    assert "저장소 판 %s와 달라 올리기도 권합니다" % repo_ver(w) in text
    assert "claude plugin update devkit@devkit --scope local" in text
    assert "--scope user" not in text and "uninstall" not in text


def test_self_cli_in_place_default_version_differs(tmp_path):
    # 상수를 건드리지 않은 실제 실행: 판이 다르면 「적용됩니다」에 올리는 명령이 붙고 승인을 기다린다
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version="0.0.1")
    rc, out, err = run(w, "self", "--repo", str(w["repo"]))
    assert rc == 2, out
    assert "저장소 판 %s와 달라 올리기도 권합니다" % repo_ver(w) in out
    assert "claude plugin update devkit@devkit --scope local" in out
    assert "적용 여부를 확인하지 못했습니다" not in out


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize("broken", ["missing", "garbage", "no-version"])
def test_self_in_place_repo_version_unreadable(doctor, tmp_path, monkeypatch, live, broken):
    # 저장소 판을 못 읽으면 「판이 달라」도 「적용됩니다」도 말하지 않고, 올리는 명령 없이 멈춘다
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version=repo_ver(w))
    pj = w["repo"] / "kit" / ".claude-plugin" / "plugin.json"
    if broken == "missing":
        pj.unlink()
    elif broken == "garbage":
        pj.write_text("{", encoding="utf-8")
    else:
        pj.write_text('{"name": "devkit"}', encoding="utf-8")
    monkeypatch.setattr(doctor, "IN_PLACE_LIVE", live)
    rc, text = self_in_proc(doctor, w)
    assert rc == 1, text
    assert "저장소의 판을 읽지 못했습니다" in text
    assert "새 대화부터 적용됩니다" not in text
    assert "달라" not in text
    assert "claude plugin update" not in text


def test_self_cli_in_place_default(tmp_path):
    # 상수를 건드리지 않은 실제 실행: directory 마켓 기록은 판이 같으면 올리는 명령 없이 「새 대화부터 적용」이다
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version=repo_ver(w))
    rc, out, err = run(w, "self", "--repo", str(w["repo"]))
    assert rc == 0, out
    assert "in-place" in out
    assert "새 대화부터 적용됩니다" in out
    assert "claude plugin update" not in out
    assert "적용 여부를 확인하지 못했습니다" not in out


@pytest.mark.parametrize("version", ["same", "0.0.1"])
def test_self_in_place_not_live(doctor, tmp_path, monkeypatch, version):
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version=repo_ver(w) if version == "same" else version)
    monkeypatch.setattr(doctor, "IN_PLACE_LIVE", False)
    rc, text = self_in_proc(doctor, w)
    assert rc == 2, text
    assert "적용 여부를 확인하지 못했습니다" in text
    assert "마켓 폴더에서 바로 도는 Claude Code면 새 대화부터 적용되고" in text
    assert "판 번호를 올린 뒤 아래 명령을 쳐야 반영됩니다" in text
    assert "claude plugin update devkit@devkit --scope local" in text
    assert "새 대화부터 적용됩니다" not in text
    assert "--scope user" not in text and "uninstall" not in text


def test_self_after_missing(tmp_path):
    w = world(tmp_path)
    set_market(w)
    rc, out, err = run(w, "self", "--after", "--scope", "local", "--project", str(w["proj"]))
    assert rc == 1
    lines = out.splitlines()
    assert lines[0] == "devkit이 빠졌습니다 — 비밀값 거르기와 끝내기 전 점검이 꺼져 있습니다"
    assert "kit/install.py --scope local" in lines[1]


def test_self_after_present(tmp_path):
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version="0.0.1")
    rc, out, err = run(w, "self", "--after", "--scope", "local", "--project", str(w["proj"]))
    assert rc == 0 and "devkit이 그대로 있습니다" in out
    rc, out, err = run(w, "self", "--after", "--scope", "user")
    assert rc == 1
    rc, out, err = run(w, "self", "--after", "--scope", "weird")
    assert rc == 1


# ---------- read 도구 ----------

def test_accept_read(tmp_path):
    w = world(tmp_path)
    set_market(w)
    root = install(w, "pstack", version="1.0.0", sha="c" * 40)
    before = head_tools(w)
    n = count(w)
    rc, out, err = run(w, "accept-read", "pstack", "--commit", "d" * 40, "--today", "2026-11-27")
    assert rc == 1
    assert json.loads(tools_bytes(w).decode("utf-8")) == before
    b = tools_bytes(w)
    rc, out, err = run(w, "accept-read", "pstack", "--commit", "c" * 40, "--today", "2026-11-27")
    assert rc == 0, out
    now = json.loads(tools_bytes(w).decode("utf-8"))
    ps = tool_of(now, "pstack")
    assert ps["checked_commit"] == "c" * 40 and ps["checked_version"] == "1.0.0" and ps["checked_on"] == "2026-11-27"
    import hashlib
    assert ps["read_sha256"] == {rel: hashlib.sha256((root / rel).read_bytes()).hexdigest() for rel in ps["read"]}
    for t in before["tools"]:
        if t["id"] != "pstack":
            assert tool_of(now, t["id"]) == t
    assert {k: v for k, v in ps.items() if k not in ("checked_commit", "checked_version", "checked_on", "read_sha256")} == \
        {k: v for k, v in tool_of(before, "pstack").items() if k not in ("checked_commit", "checked_version", "checked_on", "read_sha256")}
    assert count(w) == n
    assert tools_bytes(w) != b
    rc, out, err = run(w, "accept-read", "pstack", "--commit", "c" * 40, "--today", "2026-11-27")
    assert rc == 0 and "적을 것 없음" in out


def test_accept_read_bad_args(tmp_path):
    w = world(tmp_path)
    set_market(w)
    install(w, "pstack", version="1.0.0", sha="c" * 40)
    b = tools_bytes(w)
    for args in (("accept-read", "pstack"), ("accept-read", "pstack", "--commit", "zz"),
                 ("accept-read", "superpowers", "--commit", "c" * 40), ("accept-read", "nope", "--commit", "c" * 40),
                 ("accept-read", "pstack", "--commit", "c" * 40, "--today", "2026-99-99")):
        rc, out, err = run(w, *args)
        assert rc == 1, args
    assert tools_bytes(w) == b


def test_read_diff_without_git(tmp_path):
    w = world(tmp_path)
    plain = tmp_path / "mkt_plain"
    plain.mkdir()
    set_market(w, extra={"cursor-plugins": {"source": {"source": "github", "repo": "zz/plugins"}, "installLocation": str(plain)}})
    install(w, "pstack", version="1.0.0", sha="c" * 40)
    rc, out, err = run(w, "read-diff", "pstack")
    assert rc == 2, out
    assert "셀 수 없음" in out
    assert out.splitlines()[-1] == "승인되면: doctor.py accept-read pstack --commit " + "c" * 40


def test_read_diff_counts(tmp_path):
    w = world(tmp_path)
    mkt = tmp_path / "mkt"
    (mkt / "skills" / "poteto-mode" / "playbooks").mkdir(parents=True)
    git(w, mkt, "init", "-q", "-b", "main")
    pb = mkt / "skills" / "poteto-mode" / "playbooks" / "bug-fix.md"
    pb.write_text("one\n", encoding="utf-8")
    git(w, mkt, "add", "-A"); git(w, mkt, "commit", "-q", "-m", "a")
    old = git(w, mkt, "rev-parse", "HEAD").strip()
    pb.write_text("one\ntwo\n", encoding="utf-8")
    (mkt / "hooks").mkdir()
    (mkt / "hooks" / "h.json").write_text("{}\n", encoding="utf-8")
    git(w, mkt, "add", "-A"); git(w, mkt, "commit", "-q", "-m", "b")
    new = git(w, mkt, "rev-parse", "HEAD").strip()
    data = json.loads(tools_bytes(w).decode("utf-8"))
    tool_of(data, "pstack")["checked_commit"] = old
    tools_path(w).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    set_market(w, extra={"cursor-plugins": {"source": {"source": "github", "repo": "zz/plugins"}, "installLocation": str(mkt)}})
    install(w, "pstack", version="1.0.0", sha=new)
    rc, out, err = run(w, "read-diff", "pstack")
    assert rc == 2, out
    assert "셀 수 없음" not in out
    assert "바뀐 파일 수: 2" in out
    assert "바뀐 줄 수: 1" in out
    assert "hooks/ 아래 바뀐 것: 있음" in out
    assert "다름" in out
    assert out.splitlines()[-1] == "승인되면: doctor.py accept-read pstack --commit " + new
    b = tools_bytes(w)
    rc, out, err = run(w, "read-diff", "superpowers")
    assert rc == 1
    assert tools_bytes(w) == b


def test_unknown_args_usage(tmp_path):
    w = world(tmp_path)
    set_market(w)
    for args in (("pull", "--bogus"), ("record", "extra"), ("self", "--after"), ("read-diff",), ("pull", "--approved")):
        rc, out, err = run(w, *args)
        assert rc == 1, args
        assert "쓰는 법" in out


# ---------- 0.10.1 T11 ----------

FOUR = "- 앞 판과 견줄 수 없어 깔린 판을 그대로 봄:"


def _rd_world(tmp_path):
    w = world(tmp_path)
    plain = tmp_path / "mkt_plain"; plain.mkdir()
    set_market(w, extra={"cursor-plugins": {"source": {"source": "github", "repo": "zz/plugins"}, "installLocation": str(plain)}})
    return w


def test_read_diff_no_prev_shows_hooks(tmp_path):
    w = _rd_world(tmp_path)
    root = install(w, "pstack", version="1.0.0", sha="c" * 40)
    rc, out, err = run(w, "read-diff", "pstack")
    lines = out.splitlines()
    assert rc == 2
    i = lines.index(FOUR)
    assert lines[i - 1] == "- hooks/ 아래 바뀐 것: 셀 수 없음"
    assert lines[i + 1:i + 4] == ["- 깔린 판의 hooks/hooks.json: 없음",
                                  "- 깔린 판의 훅 선언(.claude-plugin/plugin.json의 hooks 칸): 없음",
                                  "- (알림) 훅은 마켓 항목에서도 선언될 수 있습니다 — 여기서는 보지 않았습니다"]
    (root / "hooks").mkdir(); (root / "hooks" / "hooks.json").write_text("{}", encoding="utf-8")
    (root / ".claude-plugin").mkdir(exist_ok=True)
    (root / ".claude-plugin" / "plugin.json").write_text('{"hooks": "./h.json"}', encoding="utf-8")
    rc, out, err = run(w, "read-diff", "pstack")
    assert "- 깔린 판의 hooks/hooks.json: 있음" in out.splitlines()
    assert "- 깔린 판의 훅 선언(.claude-plugin/plugin.json의 hooks 칸): 있음" in out.splitlines()
    (root / ".claude-plugin" / "plugin.json").write_text("[1]", encoding="utf-8")
    rc, out, err = run(w, "read-diff", "pstack")
    assert "- 깔린 판의 훅 선언(.claude-plugin/plugin.json의 hooks 칸): 읽지 못함" in out.splitlines()
    assert out.splitlines()[-1] == "승인되면: doctor.py accept-read pstack --commit " + "c" * 40


def test_installed_hooks_unit(doctor, tmp_path):
    f = tmp_path / "f"; f.write_text("x", encoding="utf-8")
    for bad in (str(f), "rel/path", None, str(tmp_path / "none")):
        assert doctor._installed_hooks(bad) == ("읽지 못함", "읽지 못함"), bad
    d = tmp_path / "d"; (d / "hooks" / "hooks.json").mkdir(parents=True)
    assert doctor._installed_hooks(str(d))[0] == "읽지 못함"


def test_skill_read_diff_hooks_sentence():
    t = (KIT / "skills" / "doctor" / "SKILL.md").read_text(encoding="utf-8")
    assert "셀 수 없으면 스크립트가 찍은 깔린 판의 훅 있음·없음을 보인다" in t


def test_read_diff_counts_no_four_lines(tmp_path):
    w = world(tmp_path)
    mkt = tmp_path / "mkt"
    (mkt / "skills" / "poteto-mode" / "playbooks").mkdir(parents=True)
    git(w, mkt, "init", "-q", "-b", "main")
    pb = mkt / "skills" / "poteto-mode" / "playbooks" / "bug-fix.md"
    pb.write_text("one\n", encoding="utf-8")
    git(w, mkt, "add", "-A"); git(w, mkt, "commit", "-q", "-m", "a")
    old = git(w, mkt, "rev-parse", "HEAD").strip()
    pb.write_text("one\ntwo\n", encoding="utf-8")
    (mkt / "hooks").mkdir()
    (mkt / "hooks" / "h.json").write_text("{}\n", encoding="utf-8")
    git(w, mkt, "add", "-A"); git(w, mkt, "commit", "-q", "-m", "b")
    new = git(w, mkt, "rev-parse", "HEAD").strip()
    data = json.loads(tools_bytes(w).decode("utf-8"))
    tool_of(data, "pstack")["checked_commit"] = old
    tools_path(w).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    set_market(w, extra={"cursor-plugins": {"source": {"source": "github", "repo": "zz/plugins"}, "installLocation": str(mkt)}})
    install(w, "pstack", version="1.0.0", sha=new)
    rc, out, err = run(w, "read-diff", "pstack")
    assert rc == 2, out
    assert FOUR not in out.splitlines()


# ---------- 0.10.1 T12 ----------

DIRTY = "(알림) kit/에 커밋하지 않은 것이 있습니다 — 그 자리에서 읽는 설치라 그 고침도 새 대화부터 돕니다"


def _in_place(tmp_path, monkeypatch, doctor):
    w = world(tmp_path)
    set_market(w)
    add_devkit(w, "local", version=repo_ver(w))
    monkeypatch.setattr(doctor, "IN_PLACE_LIVE", True)
    return w


def test_self_in_place_dirty_notice(doctor, tmp_path, monkeypatch):
    w = _in_place(tmp_path, monkeypatch, doctor)
    rc, text = self_in_proc(doctor, w)
    assert rc == 0 and DIRTY not in text
    with open(str(w["repo"] / "kit" / "README.md"), "a", encoding="utf-8") as f:
        f.write("x\n")
    rc, text = self_in_proc(doctor, w)
    assert rc == 0 and text.splitlines()[-1] == DIRTY


def test_self_in_place_dirty_git_fails(doctor, tmp_path, monkeypatch):
    w = _in_place(tmp_path, monkeypatch, doctor)
    with open(str(w["repo"] / "kit" / "README.md"), "a", encoding="utf-8") as f:
        f.write("x\n")
    real_git = doctor._git

    def fake(repo, *args, env_extra=None):
        return (128, "") if args[:1] == ("status",) else real_git(repo, *args, env_extra=env_extra)
    monkeypatch.setattr(doctor, "_git", fake)
    rc, text = self_in_proc(doctor, w)
    assert rc == 0 and DIRTY not in text


def test_self_in_place_dirty_gone_no_notice(doctor, tmp_path, monkeypatch):
    w = _in_place(tmp_path, monkeypatch, doctor)
    with open(str(w["repo"] / "kit" / "README.md"), "a", encoding="utf-8") as f:
        f.write("x\n")
    shutil.rmtree(str(w["proj"]))
    rc, text = self_in_proc(doctor, w)
    assert DIRTY not in text


def test_skill_report_notice_sentence():
    t = (KIT / "skills" / "doctor" / "SKILL.md").read_text(encoding="utf-8")
    assert "`self`가 찍은 `(알림)` 줄은 보고에 그대로 옮긴다" in t.splitlines()[-1]


# ---------- 0.10.2 009 ----------

def test_pull_approved_reset_after_show(tmp_path):
    """다시 일으켜 보는 시험 — 보인 뒤 내 자리를 뒤로 물리고 보인 표로 --approved를 치면 합치지 않는다.
    고침 전에는 같은 표가 옛 꼴 거절(40자 커밋이어야)로 떨어지고, 옛 꼴 원격 커밋 하나만 주면 뒤로 물린 자리부터 합쳤다."""
    w = pull_world(tmp_path)
    a = head(w)
    git(w, w["repo"], "commit", "-q", "--allow-empty", "-m", "b")
    git(w, w["repo"], "push", "-q", "origin", "main")
    b = head(w)
    other_push(w, {"kit/conduct.md": "\n"})
    rc, out, err = run(w, "pull")
    assert rc == 2, out
    token = out.splitlines()[-1].split()[-1]
    c = remote_head(w)
    assert token == c + ":" + b
    git(w, w["repo"], "reset", "-q", "--hard", "HEAD~1")
    assert head(w) == a
    rc, out, err = run(w, "pull", "--approved", token)
    assert rc == 1, out
    assert "보인 뒤에 원격이나 내 자리가 바뀌었습니다" in out
    assert head(w) == a


def test_pull_approved_head_moved(tmp_path):
    """보인 뒤 내 자리만 원격 쪽으로 앞으로 감(원격은 그대로) — 같은 표로는 합치지 않는다."""
    w = pull_world(tmp_path)
    other_push(w, {"kit/conduct.md": "\n"})
    other_push(w, {"kit/conduct.md": "\n"})
    rc, out, err = run(w, "pull")
    assert rc == 2, out
    token = out.splitlines()[-1].split()[-1]
    git(w, w["repo"], "merge", "-q", "--ff-only", "origin/main~1")
    moved = head(w)
    assert moved != token.split(":")[1] and moved != remote_head(w)
    rc, out, err = run(w, "pull", "--approved", token)
    assert rc == 1, out
    assert "보인 뒤에 원격이나 내 자리가 바뀌었습니다" in out
    assert head(w) == moved
    assert remote_head(w) == token.split(":")[0]


def test_pull_old_form_refused(tmp_path):
    w = pull_world(tmp_path)
    before = head(w)
    other_push(w, {"kit/conduct.md": "\n"})
    rc, out, err = run(w, "pull", "--approved", remote_head(w))
    assert rc == 1, out
    assert "--approved는 <원격 커밋>:<내 자리 커밋> 꼴이어야 합니다 — doctor.py pull이 보이는 줄을 그대로 쓴다" in out
    assert head(w) == before


def test_usage_pull_new_form(tmp_path):
    w = pull_world(tmp_path)
    rc, out, err = run(w, "pull", "--bogus")
    assert rc == 1
    assert "pull [--approved <원격 커밋>:<내 자리 커밋>]" in out
    assert "pull [--approved <커밋>]" not in out


# ---------- 0.10.2 012 ----------

def test_record_lower_version_skips(tmp_path):
    w = ready(tmp_path, version="7.0.1")                   # 적힌 판은 7.0.2
    b, n, r = tools_bytes(w), count(w), remote_head(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert rc == 0, out
    assert out.splitlines() == ["적지 않음: superpowers — 이 PC의 깔린 판 7.0.1가 적힌 판 7.0.2보다 낮습니다", "적을 것 없음"]
    unchanged(w, b, n, r)


def test_record_lower_version_other_tool_still_written(tmp_path):
    """한 도구가 낮아 건너뛰어도 적을 다른 도구가 있으면 머리 줄 뒤에 적은 결과가 이어진다."""
    w = ready(tmp_path, version="7.0.1")
    data = json.loads(tools_bytes(w).decode("utf-8"))
    mp = tool_of(data, "mattpocock-skills")
    install(w, "mattpocock-skills", version="9.9.9", sha="c" * 40)
    assert mp["checked_version"] != "9.9.9"
    n = count(w)
    rc, out, err = run(w, "record", "--today", "2026-11-27")
    assert out.splitlines()[0] == "적지 않음: superpowers — 이 PC의 깔린 판 7.0.1가 적힌 판 7.0.2보다 낮습니다"
    assert rc == 0, out
    assert tool_of(head_tools(w), "superpowers")["checked_version"] == "7.0.2"
    assert tool_of(head_tools(w), "mattpocock-skills")["checked_version"] == "9.9.9"
    assert count(w) == n + 1

