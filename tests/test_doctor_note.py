"""doctor note add|remove|show — 프로젝트 폴더 CLAUDE.local.md의 두 줄(0.10.0 Task 10) 시험.

파일·git은 전부 tmp_path 아래 임시 폴더·임시 저장소에서만 쓴다(홈·git 설정도 tmp_path 아래로 바꿔 끼운다).
"""
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

KIT = Path(__file__).resolve().parents[1] / "kit"
DOCTOR = KIT / "scripts" / "doctor.py"
README = KIT / "README.md"
SKILL = KIT / "skills" / "doctor" / "SKILL.md"
GITCONFIG = "[user]\n\tname = zz\n\temail = zz@example.org\n[init]\n\tdefaultBranch = main\n[commit]\n\tgpgsign = false\n"
OLD_LINES = ("옛 줄 하나.",)


def genv(tmp_path):
    gc = tmp_path / "gitconfig"
    if not gc.exists():
        gc.write_text(GITCONFIG, encoding="utf-8")
    return {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "CLAUDE_CONFIG_DIR": str(tmp_path / "home" / ".claude"),
            "GIT_CONFIG_GLOBAL": str(gc), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(tmp_path),
            "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = genv(tmp_path)
    (tmp_path / "home").mkdir(exist_ok=True)
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in e.items():
        monkeypatch.setenv(k, v)
    return e


@pytest.fixture
def doctor(env):
    saved_path = list(sys.path)
    saved_mods = {k: sys.modules.get(k) for k in ("doctor", "conduct")}
    try:
        spec = importlib.util.spec_from_file_location("doctor_note_under_test", str(DOCTOR))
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


def git(env, repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    return r.stdout.decode("utf-8")


def mkgit(tmp_path, env, name="proj"):
    p = tmp_path / name
    p.mkdir()
    git(env, p, "init", "-q", "-b", "main")
    return p


def commit_all(env, repo, msg="c"):
    git(env, repo, "add", "-A")
    git(env, repo, "commit", "-q", "-m", msg)


def exclude_bytes(repo):
    f = Path(repo) / ".git" / "info" / "exclude"
    return f.read_bytes() if f.exists() else b""


def snap(d):
    d = Path(d)
    return {str(f.relative_to(d)): f.read_bytes() for f in sorted(d.rglob("*"))
            if f.is_file() and ".git" not in f.relative_to(d).parts}


def block(doctor, eol="\n"):
    return (eol.join([doctor.NOTE_BEGIN, *doctor.NOTE_LINES, doctor.NOTE_END]) + eol).encode("utf-8")


def old_block(doctor, eol="\n"):
    return (eol.join([doctor.NOTE_BEGIN, *OLD_LINES, doctor.NOTE_END]) + eol).encode("utf-8")


def old_sha(doctor):
    return doctor.note_body_sha(list(OLD_LINES))


def exclude_count(repo):
    return exclude_bytes(repo).split(b"\n").count(b"/CLAUDE.local.md")


# ---------- add ----------

def test_add_creates_file(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    rc, text = doctor.note_add(p)
    assert rc == 0, text
    assert (p / "CLAUDE.local.md").read_bytes() == block(doctor)
    assert exclude_count(p) == 1
    rc, text = doctor.note_add(p)
    assert rc == 0 and "이미 있습니다" in text
    assert (p / "CLAUDE.local.md").read_bytes() == block(doctor)
    assert exclude_count(p) == 1


@pytest.mark.parametrize("before", [b"# mine\nkeep\n", b"# mine"])
def test_add_appends_keep_bytes(doctor, tmp_path, env, before):
    p = mkgit(tmp_path, env)
    (p / "CLAUDE.local.md").write_bytes(before)
    rc, text = doctor.note_add(p)
    assert rc == 0, text
    want = before + (b"" if before.endswith(b"\n") else b"\n") + block(doctor)
    assert (p / "CLAUDE.local.md").read_bytes() == want
    assert before in (p / "CLAUDE.local.md").read_bytes()[:len(before)]


def test_add_subfolder_writes_in_folder(doctor, tmp_path, env):
    # 하위 폴더 프로젝트: 그 폴더에 쓰고, 바깥 저장소의 이 PC용 제외 목록에 그 폴더까지의 길로 한 줄(014)
    p = mkgit(tmp_path / "home", env, "big")
    (p / "x.txt").write_text("x", encoding="utf-8"); commit_all(env, p)
    sub = p / "a" / "b"; sub.mkdir(parents=True)
    rc, text = doctor.note_add(sub)
    assert (rc, text) == (0, "넣었습니다")
    assert (sub / "CLAUDE.local.md").read_bytes() == block(doctor)
    assert not (p / "CLAUDE.local.md").exists()
    assert exclude_bytes(p).split(b"\n").count(b"/a/b/CLAUDE.local.md") == 1
    assert "CLAUDE.local.md" not in git(env, p, "status", "--porcelain", "--untracked-files=all")
    shown = doctor.note_show(sub)
    assert "넣을 자리: ~/big/a/b/CLAUDE.local.md" in shown.splitlines() and str(tmp_path) not in shown
    assert doctor.note_remove(sub) == (0, "뺐습니다")
    assert exclude_bytes(p).split(b"\n").count(b"/a/b/CLAUDE.local.md") == 1      # 빼기 때도 남김


def test_add_crlf_file(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    (p / "CLAUDE.local.md").write_bytes(b"a\r\nb\r\n")
    rc, text = doctor.note_add(p)
    assert rc == 0, text
    assert (p / "CLAUDE.local.md").read_bytes() == b"a\r\nb\r\n" + block(doctor, "\r\n")


def test_add_from_subfolder(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    sub = p / "a" / "b"; sub.mkdir(parents=True)
    assert doctor.note_add(sub)[0] == 0
    assert (sub / "CLAUDE.local.md").exists() and not (p / "CLAUDE.local.md").exists()
    assert exclude_count(p) == 0
    assert doctor.note_add(sub) == (0, "이미 있습니다")
    assert exclude_bytes(p).split(b"\n").count(b"/a/b/CLAUDE.local.md") == 1


def test_add_refuses_home(doctor, tmp_path, env, monkeypatch):
    home = tmp_path / "home"
    git(env, home, "init", "-q", "-b", "main")             # 홈이 git 저장소인 꼴
    ex = exclude_bytes(home)
    rc, text = doctor.note_add(home)
    assert rc == 1 and "홈 폴더에는 넣지 않습니다" in text, text
    assert not (home / "CLAUDE.local.md").exists()
    assert exclude_bytes(home) == ex
    plain_home = tmp_path / "home2"                       # 홈이 git이 아닌 꼴
    plain_home.mkdir()
    monkeypatch.setenv("HOME", str(plain_home))
    rc, text = doctor.note_add(plain_home)
    assert rc == 1 and "홈 폴더에는 넣지 않습니다" in text, text
    assert not (plain_home / "CLAUDE.local.md").exists()
    assert not (plain_home / ".git").exists()


def test_add_not_git(doctor, tmp_path, env, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    rc, text = doctor.note_add(plain)
    assert rc == 0, text
    assert (plain / "CLAUDE.local.md").read_bytes() == block(doctor)
    assert not (plain / ".git").exists()
    # git이 아예 없을 때도 Traceback 없이 같은 갈래로 간다
    nogit = tmp_path / "nogit"
    nogit.mkdir()
    empty = tmp_path / "emptybin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    rc, text = doctor.note_add(nogit)
    assert rc == 0, text
    assert (nogit / "CLAUDE.local.md").read_bytes() == block(doctor)


def test_add_refuses_tracked(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    (p / "CLAUDE.local.md").write_bytes(b"mine\n")
    commit_all(env, p)
    ex = exclude_bytes(p)
    rc, text = doctor.note_add(p)
    assert rc == 1 and "저장소에 올라가 있어" in text
    assert (p / "CLAUDE.local.md").read_bytes() == b"mine\n"
    assert exclude_bytes(p) == ex


def test_add_refuses_hand_edited(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    assert doctor.note_add(p)[0] == 0
    f = p / "CLAUDE.local.md"
    edited = f.read_bytes().replace(doctor.NOTE_LINES[1].encode("utf-8"), "내가 바꾼 줄".encode("utf-8"))
    assert edited != f.read_bytes()
    f.write_bytes(edited)
    rc, text = doctor.note_add(p)
    assert rc == 1 and "손댄" in text
    assert f.read_bytes() == edited


def test_add_replaces_past_body(doctor, tmp_path, env, monkeypatch):
    p = mkgit(tmp_path, env)
    f = p / "CLAUDE.local.md"
    f.write_bytes(b"# top\n" + old_block(doctor) + b"tail\n")
    monkeypatch.setattr(doctor, "PAST_BODIES_SHA256", (old_sha(doctor),) + tuple(doctor.PAST_BODIES_SHA256))
    rc, text = doctor.note_add(p)
    assert rc == 0, text
    assert f.read_bytes() == b"# top\n" + block(doctor) + b"tail\n"


def test_add_order_exclude_before_file(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    (p / ".gitignore").write_bytes(b"!CLAUDE.local.md\n")
    commit_all(env, p)
    rc, text = doctor.note_add(p)
    assert rc == 1 and "제외하지 않아" in text
    assert not (p / "CLAUDE.local.md").exists()


@pytest.mark.parametrize("with_claude", [False, True])
def test_add_refuses_agents_only(doctor, tmp_path, env, with_claude):
    p = mkgit(tmp_path, env)
    (p / "AGENTS.md").write_bytes(b"# agents\n")
    ex = exclude_bytes(p)
    rc, text = doctor.note_add(p)
    assert rc == 1 and "AGENTS.md" in text and "대신 읽어 주지 않" in text
    assert not (p / "CLAUDE.local.md").exists()
    assert exclude_bytes(p) == ex
    shown = doctor.note_show(p)
    assert "AGENTS.md" in shown
    if with_claude:
        (p / "CLAUDE.md").write_bytes(b"# claude\n")
        rc, text = doctor.note_add(p)
        assert rc == 0, text
        assert (p / "CLAUDE.local.md").read_bytes() == block(doctor)


def test_add_refusals_touch_nothing(doctor, tmp_path, env):
    # 손댄 덩이 · broken 표시 · 추적되는 파일
    cases = {
        "edited": block(doctor).replace(doctor.NOTE_LINES[0].encode("utf-8"), "손댐".encode("utf-8")),
        "broken": (doctor.NOTE_BEGIN + "\nx\n").encode("utf-8"),
        "tracked": b"mine\n",
    }
    for name, content in cases.items():
        p = mkgit(tmp_path, env, name)
        (p / "CLAUDE.local.md").write_bytes(content)
        if name == "tracked":
            commit_all(env, p)
        before = snap(p)
        ex = exclude_bytes(p)
        rc, text = doctor.note_add(p)
        assert rc == 1, (name, text)
        assert snap(p) == before, name
        assert exclude_bytes(p) == ex, name


# ---------- remove ----------

def test_remove_exact(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    f = p / "CLAUDE.local.md"
    f.write_bytes(b"# mine\nkeep")
    before = f.read_bytes()
    assert doctor.note_add(p)[0] == 0
    ex = exclude_bytes(p)
    rc, text = doctor.note_remove(p)
    assert rc == 0, text
    assert f.read_bytes() == before + b"\n"        # 덧붙일 때 붙인 줄바꿈 하나는 남는다
    assert exclude_bytes(p) == ex
    # 줄바꿈으로 끝나던 파일은 넣기 전과 바이트가 같다
    f.write_bytes(b"# mine\nkeep\n")
    before = f.read_bytes()
    assert doctor.note_add(p)[0] == 0
    assert doctor.note_remove(p)[0] == 0
    assert f.read_bytes() == before


def test_remove_in_subfolder(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    assert doctor.note_add(p)[0] == 0
    sub = p / "a"; sub.mkdir()
    before = (p / "CLAUDE.local.md").read_bytes(); ex = exclude_bytes(p)
    assert doctor.note_remove(sub) == (0, "뺄 것이 없습니다")
    assert (p / "CLAUDE.local.md").read_bytes() == before and exclude_bytes(p) == ex
    assert not (sub / "CLAUDE.local.md").exists()


def test_remove_refuses_home(doctor, tmp_path, env):
    home = tmp_path / "home"
    (home / "CLAUDE.local.md").write_bytes(block(doctor))
    rc, text = doctor.note_remove(home)
    assert rc == 1 and "홈 폴더에는 넣지 않습니다" in text, text
    assert (home / "CLAUDE.local.md").read_bytes() == block(doctor)


def test_remove_keeps_bom(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    f = p / "CLAUDE.local.md"
    f.write_bytes(b"\xef\xbb\xbf" + block(doctor) + b"rest\n")
    rc, text = doctor.note_remove(p)
    assert rc == 0, text
    assert f.read_bytes() == b"\xef\xbb\xbf" + b"rest\n"


def test_remove_crlf_body(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    f = p / "CLAUDE.local.md"
    f.write_bytes(b"a\r\n" + block(doctor, "\r\n") + b"b\r\n")
    rc, text = doctor.note_remove(p)
    assert rc == 0, text
    assert f.read_bytes() == b"a\r\nb\r\n"


def test_remove_past_body(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    f = p / "CLAUDE.local.md"
    f.write_bytes(b"a\n" + old_block(doctor) + b"b\n")
    rc, text = doctor.note_remove(p)
    assert rc == 1 and f.read_bytes() == b"a\n" + old_block(doctor) + b"b\n"
    rc, text = doctor.note_remove(p, past=(old_sha(doctor),) + tuple(doctor.PAST_BODIES_SHA256))
    assert rc == 0, text
    assert f.read_bytes() == b"a\nb\n"


def test_remove_hand_edited_untouched(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    assert doctor.note_add(p)[0] == 0
    f = p / "CLAUDE.local.md"
    edited = f.read_bytes().replace((doctor.NOTE_END + "\n").encode("utf-8"), ("내가 더한 줄\n" + doctor.NOTE_END + "\n").encode("utf-8"))
    f.write_bytes(edited)
    rc, text = doctor.note_remove(p)
    assert rc == 1 and "손댄" in text
    assert f.read_bytes() == edited


@pytest.mark.parametrize("raw", [
    "<!-- devkit:begin -->\nx\n",
    "x\n<!-- devkit:end -->\n",
    "<!-- devkit:begin -->\na\n<!-- devkit:end -->\n<!-- devkit:begin -->\nb\n<!-- devkit:end -->\n",
])
def test_remove_broken_markers(doctor, tmp_path, env, raw):
    p = mkgit(tmp_path, env)
    f = p / "CLAUDE.local.md"
    f.write_bytes(raw.encode("utf-8"))
    rc, text = doctor.note_remove(p)
    assert rc == 1 and f.read_bytes() == raw.encode("utf-8")


def test_remove_nothing_to_remove(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    rc, text = doctor.note_remove(p)
    assert rc == 0 and "뺄 것이 없습니다" in text
    assert not (p / "CLAUDE.local.md").exists()
    (p / "CLAUDE.local.md").write_bytes(b"mine\n")
    rc, text = doctor.note_remove(p)
    assert rc == 0 and "뺄 것이 없습니다" in text
    assert (p / "CLAUDE.local.md").read_bytes() == b"mine\n"


def test_remove_leaves_empty_file(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    assert doctor.note_add(p)[0] == 0
    rc, text = doctor.note_remove(p)
    assert rc == 0, text
    assert (p / "CLAUDE.local.md").read_bytes() == b""


# ---------- show ----------

def test_show_writes_nothing(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    (p / "CLAUDE.local.md").write_bytes(b"mine\n")
    before = snap(p)
    ex = exclude_bytes(p)
    text = doctor.note_show(p)
    for line in doctor.NOTE_LINES:
        assert line in text
    assert doctor.NOTE_WARN in text and doctor.DISABLE_HINT in text
    assert snap(p) == before and exclude_bytes(p) == ex
    fresh = mkgit(tmp_path, env, "fresh")
    doctor.note_show(fresh)
    assert not (fresh / "CLAUDE.local.md").exists()


def test_show_subfolder(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    sub = p / "a"; sub.mkdir()
    before = snap(p); ex = exclude_bytes(p)
    text = doctor.note_show(sub)
    assert "넣지 않는 까닭" not in text
    assert any(l.startswith("넣을 자리: ") and l.endswith("a/CLAUDE.local.md") for l in text.splitlines())
    assert snap(p) == before and exclude_bytes(p) == ex
    assert "넣지 않는 까닭: 홈 폴더에는 넣지 않습니다" in doctor.note_show(tmp_path / "home")
    assert "넣지 않는 까닭" not in doctor.note_show(p)


# ---------- 상수 · 글 ----------

def test_past_has_current(doctor):
    assert doctor.note_body_sha(list(doctor.NOTE_LINES)) in doctor.PAST_BODIES_SHA256
    assert doctor.note_body_sha(list(doctor.NOTE_LINES)) == hashlib.sha256(("\n".join(doctor.NOTE_LINES) + "\n").encode("utf-8")).hexdigest()


def test_note_body_sha_normalizes(doctor):
    base = doctor.note_body_sha(["a", "b"])
    assert doctor.note_body_sha(["\ufeffa", "b\r"]) == base


def test_find_note_shapes(doctor):
    b, e = doctor.NOTE_BEGIN, doctor.NOTE_END
    assert doctor.find_note("x\ny\n") is None
    assert doctor.find_note("x\n%s\na\n%s\ny\n" % (b, e)) == (1, 3)
    assert doctor.find_note("%s\na\n" % b) == "broken"
    assert doctor.find_note("%s\na\n%s\n" % (e, b)) == "broken"


def test_note_lines_match_design(doctor):
    assert len(doctor.NOTE_LINES) == 2
    assert "devkit 상황표가 정한다" in doctor.NOTE_LINES[0]
    assert "상황표가 부를 때만 돈다" in doctor.NOTE_LINES[1]


def test_doctor_skill_note_line():
    t = SKILL.read_text(encoding="utf-8")
    for s in ("doctor.py note show", "doctor.py note add", "doctor.py note remove", "effort-router의 늘 발동을 이 프로젝트에서 멈춥니다"):
        assert s in t, s


def test_readme_note_line():
    lines = README.read_text(encoding="utf-8").splitlines()
    assert "`CLAUDE.local.md`" in lines[3] and "`.devkit/screens.md`" in lines[3]
    start = lines.index("## doctor")
    nxt = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    body = "\n".join(lines[start:nxt])
    for s in ("CLAUDE.local.md", "넣은 그대로일 때만 뺀다", "AGENTS.md"):
        assert s in body, s
    assert "막아 준다" not in "\n".join(lines)


def test_readme_doctor_three_unasked_and_scope_line():
    lines = README.read_text(encoding="utf-8").splitlines()
    start = lines.index("## doctor")
    nxt = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    body = "\n".join(lines[start:nxt])
    assert "묻지 않고 하는 것은 셋이다" in body
    assert "ⓒ 자라는 목록" in body
    assert "묻지 않고 하는 것은 둘이다" not in body
    assert "홈 폴더(나 그 윗폴더)이면 넣지 않는다." in body


# ---------- 명령줄 ----------

def run_cli(env, *args):
    return subprocess.run([sys.executable, "-B", str(DOCTOR), *args], env=env, capture_output=True, timeout=60,
                          stdin=subprocess.DEVNULL, cwd=env["HOME"])


def test_note_cli(tmp_path, env):
    plain = tmp_path / "plain"
    plain.mkdir()
    r = run_cli(env, "note", "show", "--project", str(plain))
    assert r.returncode == 0, r.stderr
    assert b"Traceback" not in r.stderr and "effort-router".encode("utf-8") in r.stdout
    assert not (plain / "CLAUDE.local.md").exists()
    for args in (("note",), ("note", "bogus"), ("note", "add", "--bogus")):
        r = run_cli(env, *args)
        assert r.returncode == 1 and "쓰는 법".encode("utf-8") in r.stdout and b"note add|remove|show" in r.stdout, args
    r = run_cli(env, "note", "add", "--project", str(plain))
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert (plain / "CLAUDE.local.md").exists()
    r = run_cli(env, "note", "remove", "--project", str(plain))
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert (plain / "CLAUDE.local.md").read_bytes() == b""


# ---------- 0.10.1 T7 ----------

def _nothing_changed(p, before, ex):
    assert snap(p) == before and exclude_bytes(p) == ex


@pytest.mark.parametrize("name", ["a*b", "q?", "br[x]", "back\\slash", "c\x01"])
def test_add_refuses_pattern_chars(doctor, tmp_path, env, name):
    p = mkgit(tmp_path, env)
    sub = p / name; sub.mkdir()
    before, ex = snap(p), exclude_bytes(p)
    assert doctor.note_add(sub) == (1, "프로젝트 폴더까지의 길에 git 제외 무늬로 읽히는 글자가 있어 넣지 않습니다")
    _nothing_changed(p, before, ex)


def test_add_refuses_undecodable_name(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    raw = os.fsencode(str(p)) + b"/z\xff"
    os.mkdir(raw)
    sub = Path(os.fsdecode(raw))
    before, ex = snap(p), exclude_bytes(p)
    assert doctor.note_add(sub)[0] == 1
    _nothing_changed(p, before, ex)
    assert doctor.note_add(sub) == (1, doctor.MSG_PATTERN)
    assert not (sub / "CLAUDE.local.md").exists() and exclude_count(p) == 0


def test_add_refuses_above_home(doctor, tmp_path, env):
    rc, text = doctor.note_add(tmp_path)
    assert (rc, text) == (1, doctor.MSG_HOME)
    assert not (tmp_path / "CLAUDE.local.md").exists()


@pytest.mark.parametrize("nogit", [False, True])
def test_add_refuses_git_broken(doctor, tmp_path, env, monkeypatch, nogit):
    p = tmp_path / "brk"
    (p / ".git").mkdir(parents=True); (p / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    if nogit:
        empty = tmp_path / "emptybin"; empty.mkdir()
        monkeypatch.setenv("PATH", str(empty))
    assert doctor.note_add(p) == (1, "git이 이 저장소를 읽지 못해 넣지 않습니다")
    assert not (p / "CLAUDE.local.md").exists()


@pytest.mark.parametrize("deeper", [False, True])
def test_add_refuses_overlap(doctor, tmp_path, env, deeper):
    outer = mkgit(tmp_path, env, "outer")
    inner = outer / "in"; inner.mkdir()
    (inner / "f.txt").write_text("f", encoding="utf-8"); commit_all(env, outer)
    git(env, inner, "init", "-q", "-b", "main")
    proj = inner / "s" if deeper else inner
    proj.mkdir(exist_ok=True)
    before, ex = snap(outer), exclude_bytes(inner)
    assert doctor.note_add(proj) == (1, "바깥 저장소가 이 폴더의 파일을 올려 두고 있어 넣지 않습니다 — 저장소가 겹쳐 있습니다")
    assert snap(outer) == before and exclude_bytes(inner) == ex


def test_add_nested_repo_not_tracked_ok(doctor, tmp_path, env):
    multi = mkgit(tmp_path, env, "multi")
    (multi / "README").write_text("r", encoding="utf-8"); commit_all(env, multi)
    own = mkgit(multi, env, "own")
    assert doctor.note_add(own) == (0, "넣었습니다")
    assert exclude_count(own) == 1


def test_add_refuses_agents_above(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    (p / "AGENTS.md").write_text("a", encoding="utf-8")
    sub = p / "s"; sub.mkdir(); (sub / "CLAUDE.md").write_text("c", encoding="utf-8")
    before, ex = snap(p), exclude_bytes(p)
    assert doctor.note_add(sub) == (1, doctor.MSG_AGENTS)
    _nothing_changed(p, before, ex)


def test_add_refuses_symlink_exclude(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    info = p / ".git" / "info"; info.mkdir(exist_ok=True)
    if (info / "exclude").exists():
        (info / "exclude").unlink()
    real = tmp_path / "ex-real"; real.write_bytes(b"# mine\n")
    (info / "exclude").symlink_to(real)
    assert doctor.note_add(p) == (1, "이 PC의 제외 목록이 심볼릭 링크라 넣지 않습니다")
    assert real.read_bytes() == b"# mine\n" and not (p / "CLAUDE.local.md").exists()


def test_add_above_has_block(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    assert doctor.note_add(p)[0] == 0
    sub = p / "a"; sub.mkdir()
    ex = exclude_bytes(p)
    want = "윗폴더에 이미 있습니다(%s)" % Path(os.path.realpath(str(p)), "CLAUDE.local.md")
    assert doctor.note_add(sub) == (0, want)
    assert not (sub / "CLAUDE.local.md").exists() and exclude_bytes(p) == ex


# --- 013: 거절하면 흔적을 남기지 않는다 ---

def test_undo_on_gitignore_negation(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    (p / ".gitignore").write_text("!CLAUDE.local.md\n", encoding="utf-8")
    ex = exclude_bytes(p)
    assert doctor.note_add(p) == (1, "git이 이 파일을 제외하지 않아 넣지 않습니다")
    assert exclude_bytes(p) == ex and not (p / "CLAUDE.local.md").exists()


def test_undo_removes_made_info(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    shutil.rmtree(str(p / ".git" / "info"), ignore_errors=True)
    (p / ".gitignore").write_text("!CLAUDE.local.md\n", encoding="utf-8")
    assert doctor.note_add(p)[0] == 1
    assert not (p / ".git" / "info").exists()


@pytest.mark.parametrize("before", [b"/CLAUDE.local.md\n", b"# x"])
def test_undo_keeps_bytes(doctor, tmp_path, env, before):
    p = mkgit(tmp_path, env)
    (p / ".git" / "info").mkdir(exist_ok=True)
    (p / ".git" / "info" / "exclude").write_bytes(before)
    (p / ".gitignore").write_text("!CLAUDE.local.md\n", encoding="utf-8")
    assert doctor.note_add(p)[0] == 1
    assert exclude_bytes(p) == before                      # 이미 있던 줄은 남고, 줄바꿈 없던 끝도 그대로


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root는 쓸 수 없는 폴더에도 쓴다")
def test_undo_on_write_failure(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    ex = exclude_bytes(p)
    p.chmod(0o555)
    try:
        assert doctor.note_add(p) == (1, "CLAUDE.local.md를 쓰지 못했습니다")
    finally:
        p.chmod(0o755)
    assert exclude_bytes(p) == ex and not (p / "CLAUDE.local.md").exists()


def test_undo_keeps_others_edit(doctor, tmp_path, env, monkeypatch):
    p = mkgit(tmp_path, env)
    real_git = doctor._git

    def fake(repo, *args, env_extra=None):
        if args[:1] == ("check-ignore",):
            f = p / ".git" / "info" / "exclude"
            f.write_bytes(f.read_bytes() + b"/other\n")       # 그 사이 누가 고침
            return (1, "")
        return real_git(repo, *args, env_extra=env_extra)
    monkeypatch.setattr(doctor, "_git", fake)
    assert doctor.note_add(p)[0] == 1
    lines = exclude_bytes(p).split(b"\n")
    assert b"/CLAUDE.local.md" in lines and b"/other" in lines   # 건드리지 않음


# ---------- 0.10.1 T8 ----------

def test_note_state_values(doctor, tmp_path, env, monkeypatch):
    home = tmp_path / "home"
    plain = tmp_path / "plain"; plain.mkdir()
    st = doctor.note_state(plain)
    assert (st["state"], st["git"], st["exclude"], st["wide"], st["why"]) == ("none", False, None, "git 저장소가 아닌 폴더", None)
    p = mkgit(tmp_path, env)
    st = doctor.note_state(p)
    assert st["state"] == "none" and st["wide"] is None and st["exclude"][1] == "/CLAUDE.local.md"
    assert st["exclude"][0].endswith(".git/info/exclude") and st["shown"].endswith("proj/CLAUDE.local.md")
    mkgit(p, env, "child")
    assert doctor.note_state(p)["wide"] == "바로 아래에 다른 git 저장소가 있는 폴더"
    assert doctor.note_add(p)[0] == 0
    st = doctor.note_state(p)
    assert st["state"] == "ok" and st["leak"] is False
    sub = p / "a"; sub.mkdir()
    st = doctor.note_state(sub)
    assert st["state"] == "above" and st["above_at"].endswith("proj/CLAUDE.local.md")
    assert doctor.note_state(home)["state"] == "blocked" and doctor.note_state(home)["why"] == doctor.MSG_HOME
    q = mkgit(tmp_path, env, "q"); (q / "AGENTS.md").write_text("a", encoding="utf-8")
    assert (doctor.note_state(q)["state"], doctor.note_state(q)["why"]) == ("blocked", doctor.MSG_AGENTS)
    r = mkgit(tmp_path, env, "r"); (r / "CLAUDE.local.md").mkdir()
    assert doctor.note_state(r)["state"] == "blocked"
    s = mkgit(tmp_path, env, "s"); (s / "CLAUDE.local.md").write_bytes(b"mine\n")
    assert doctor.note_state(s)["state"] == "empty"
    (s / "CLAUDE.local.md").write_bytes(old_block(doctor))
    monkeypatch.setattr(doctor, "PAST_BODIES_SHA256", (old_sha(doctor),) + tuple(doctor.PAST_BODIES_SHA256))
    assert doctor.note_state(s)["state"] == "old"
    (s / "CLAUDE.local.md").write_bytes(block(doctor).replace(doctor.NOTE_LINES[0].encode("utf-8"), b"x"))
    assert doctor.note_state(s)["state"] == "touched"


def test_note_state_leak(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    (p / ".gitignore").write_text("!CLAUDE.local.md\n", encoding="utf-8")
    (p / "CLAUDE.local.md").write_bytes(block(doctor))
    st = doctor.note_state(p)
    assert st["state"] == "ok" and st["leak"] is True


def test_note_state_writes_nothing(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    sub = p / "a"; sub.mkdir()
    before, ex = snap(p), exclude_bytes(p)
    for d in (p, sub, tmp_path / "home"):
        doctor.note_state(d); doctor.note_show(d)
    assert snap(p) == before and exclude_bytes(p) == ex


def test_note_show_new_lines(doctor, tmp_path, env):
    plain = tmp_path / "plain"; plain.mkdir()
    lines = doctor.note_show(plain).splitlines()
    assert "알림: git 저장소가 아닌 폴더입니다 — 이 폴더 아래의 다른 프로젝트에서 연 대화에도 읽힙니다" in lines
    assert not any(l.startswith("제외 목록:") for l in lines)
    p = mkgit(tmp_path, env)
    sub = p / "a"; sub.mkdir()
    lines = doctor.note_show(sub).splitlines()
    i = next(i for i, l in enumerate(lines) if l.startswith("넣을 자리: "))
    assert lines[i + 1].startswith("제외 목록: ") and lines[i + 1].endswith(".git/info/exclude에 /a/CLAUDE.local.md 한 줄(빼기 때도 남김)")
    assert doctor.note_add(p)[0] == 0
    lines = doctor.note_show(sub).splitlines()
    assert "지금: 윗폴더에 있음(%s)" % Path(os.path.realpath(str(p)), "CLAUDE.local.md") in lines
    (p / ".gitignore").write_text("!CLAUDE.local.md\n", encoding="utf-8")
    assert "알림: 이 파일을 git이 제외하지 않습니다 — 저장소에 올라갈 수 있습니다" in doctor.note_show(p).splitlines()


def test_note_show_symlink_exclude_why(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    info = p / ".git" / "info"; info.mkdir(exist_ok=True)
    if (info / "exclude").exists():
        (info / "exclude").unlink()
    real = tmp_path / "ex-real"; real.write_bytes(b"")
    (info / "exclude").symlink_to(real)
    assert "넣지 않는 까닭: 이 PC의 제외 목록이 심볼릭 링크라 넣지 않습니다" in doctor.note_show(p).splitlines()


def test_usage_note_separated(doctor):
    assert "[--project DIR]] | note add|remove|show [--project DIR]" in doctor.USAGE


# ---------- 0.10.1 리뷰 고침 3 ----------

def _git_dirs(root):
    found = []
    for d, names, _files in os.walk(str(root), followlinks=False):
        if ".git" in names:
            found.append(os.path.join(d, ".git"))
    return found


def test_add_through_symlinked_project(doctor, tmp_path, env):
    repo = mkgit(tmp_path, env, "repo")
    (repo / "a" / "b").mkdir(parents=True)
    x = tmp_path / "x"; x.mkdir()
    link = x / "link"; link.symlink_to(repo / "a" / "b")
    assert doctor.note_add(link) == (0, "넣었습니다")
    ex = Path(os.path.realpath(str(repo))) / ".git" / "info" / "exclude"
    assert ex.read_bytes().split(b"\n").count(b"/a/b/CLAUDE.local.md") == 1
    assert _git_dirs(tmp_path) == [os.path.join(str(repo), ".git")]
    st = doctor.note_state(link)
    assert st["exclude"][0] == doctor._shown(ex, tmp_path / "home")


def _gitlink_world(tmp_path, env):
    outer = mkgit(tmp_path, env, "outer")
    (outer / "r.txt").write_text("r", encoding="utf-8"); commit_all(env, outer)
    sub = outer / "sub"; sub.mkdir()
    git(env, sub, "init", "-q", "-b", "main")
    (sub / "f.txt").write_text("f", encoding="utf-8"); commit_all(env, sub)
    head = git(env, sub, "rev-parse", "HEAD").strip()
    git(env, outer, "update-index", "--add", "--cacheinfo", "160000,%s,sub" % head)
    return outer, sub


def test_add_submodule_root_not_overlap(doctor, tmp_path, env):
    outer, sub = _gitlink_world(tmp_path, env)
    assert git(env, outer, "ls-files", "-s", "--", "sub/").startswith("160000 ")     # 발판: 바깥은 gitlink 한 줄만 올려 둠
    assert doctor.note_add(sub) == (0, "넣었습니다")
    assert exclude_count(sub) == 1


def test_add_refuses_gitlink_inside_inner(doctor, tmp_path, env):
    outer = mkgit(tmp_path, env, "outer")
    (outer / "r.txt").write_text("r", encoding="utf-8"); commit_all(env, outer)
    inner = outer / "inner"; inner.mkdir()
    git(env, inner, "init", "-q", "-b", "main")
    (inner / "f.txt").write_text("f", encoding="utf-8"); commit_all(env, inner)
    head = git(env, inner, "rev-parse", "HEAD").strip()
    git(env, outer, "update-index", "--add", "--cacheinfo", "160000,%s,inner/deps/lib" % head)
    assert git(env, outer, "ls-files", "-s", "--", "inner/").startswith("160000 ")      # 발판: 바깥이 inner 안쪽 gitlink 한 줄만 올려 둠
    before, ex = snap(outer), exclude_bytes(inner)
    assert doctor.note_add(inner) == (1, doctor.MSG_OVERLAP)
    assert not (inner / "CLAUDE.local.md").exists()
    assert snap(outer) == before and exclude_bytes(inner) == ex


def test_add_submodule_root_korean_path_not_overlap(doctor, tmp_path, env):
    outer = mkgit(tmp_path, env, "outer")
    (outer / "r.txt").write_text("r", encoding="utf-8"); commit_all(env, outer)
    sub = outer / "한글폴더"; sub.mkdir()
    git(env, sub, "init", "-q", "-b", "main")
    (sub / "f.txt").write_text("f", encoding="utf-8"); commit_all(env, sub)
    head = git(env, sub, "rev-parse", "HEAD").strip()
    git(env, outer, "update-index", "--add", "--cacheinfo", "160000,%s,한글폴더" % head)
    assert git(env, outer, "ls-files", "-s", "--", "한글폴더/").startswith("160000 ")
    assert doctor._note_facts(sub, tmp_path / "home", env=env)["why"] != doctor.MSG_OVERLAP


def test_leak_false_when_git_cannot_answer(doctor, tmp_path, env):
    p = tmp_path / "brk"
    (p / ".git").mkdir(parents=True); (p / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (p / "CLAUDE.local.md").write_bytes(block(doctor))
    st = doctor.note_state(p)
    assert st["leak"] is False
    assert not any("git이 제외하지 않습니다" in l for l in doctor.note_show(p).splitlines())


def test_note_state_above_before_exclude_link(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    assert doctor.note_add(p)[0] == 0
    sub = p / "a"; sub.mkdir()
    info = p / ".git" / "info"
    real = tmp_path / "ex-real"; real.write_bytes((info / "exclude").read_bytes())
    (info / "exclude").unlink(); (info / "exclude").symlink_to(real)
    rc, text = doctor.note_add(sub)
    assert rc == 0 and text.startswith("윗폴더에 이미 있습니다(")
    st = doctor.note_state(sub)
    assert st["state"] == "above" and st["why"] is None
    assert doctor.note_state(p)["state"] == "blocked"        # 제 폴더에 있는 덩이는 여전히 막힌다(add도 MSG_EXCLUDE_LINK)


def test_note_show_no_exclude_line_when_blocked(doctor, tmp_path, env):
    p = mkgit(tmp_path, env)
    sub = p / "a*b"; sub.mkdir()
    lines = doctor.note_show(sub).splitlines()
    assert not any(l.startswith("제외 목록:") for l in lines)
    assert "넣지 않는 까닭: " + doctor.MSG_PATTERN in lines


def test_note_show_exclude_place_hidden(doctor, tmp_path, env):
    p = mkgit(tmp_path, env, "한글저장소")
    lines = doctor.note_show(p).splitlines()
    assert "제외 목록: 이 저장소의 info/exclude에 /CLAUDE.local.md 한 줄(빼기 때도 남김)" in lines
    assert not any("자리를 보일 수 없음" in l for l in lines if l.startswith("제외 목록:"))


def test_above_place_tail_when_hidden(doctor, tmp_path, env):
    # 윗폴더 파일의 자리를 보일 수 없으면(길에 한글 폴더) 끝 두 칸 — add의 글과 state · show의 글이 같다
    base = tmp_path / "한글"; base.mkdir()
    p = mkgit(base, env, "x")
    assert doctor.note_add(p)[0] == 0
    sub = p / "a"; sub.mkdir()
    assert doctor.note_add(sub) == (0, "윗폴더에 이미 있습니다(.../x/CLAUDE.local.md)")
    assert doctor.note_state(sub)["above_at"] == ".../x/CLAUDE.local.md"
    assert "지금: 윗폴더에 있음(.../x/CLAUDE.local.md)" in doctor.note_show(sub).splitlines()
