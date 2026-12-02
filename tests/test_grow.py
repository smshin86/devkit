"""grow.py(사본과 맞추기) 시험 — 망에 나가지 않는다. 사본은 tmp_path 아래의 bare 저장소이고,
비공개 확인의 세 갈래는 grow._run을 바꿔 끼워 본다. 진짜 홈 · 전역 git 설정에 닿지 않는다."""
import ast
import itertools
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[1]
KIT = REPO / "kit"
SCRIPTS = KIT / "scripts"
SCRIPT = SCRIPTS / "grow.py"
sys.path.insert(0, str(SCRIPTS))
import grow  # noqa: E402
import results  # noqa: E402

PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]
GITCONFIG = "[init]\n\tdefaultBranch = main\n"
HTTPS = "https://example.org/zz/demo-app.git"
ZERO = "0" * 40
COUNTER = itertools.count()


def L(i, reason="-", word="덕"):
    """서로 다른 올바른 줄 하나(i는 0–59)."""
    return results.format_line(("2026-12-02 05:03:%02dZ" % i, "고치기", "2", "pstack", word, reason))


def genv(tmp_path, extra_config=""):
    gc = tmp_path / "gitconfig"
    if not gc.exists() or extra_config:
        gc.write_text(GITCONFIG + extra_config, encoding="utf-8")
    home = tmp_path / "fakehome"
    return {"PATH": os.environ["PATH"], "HOME": str(home), "USERPROFILE": str(home), "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
            "CLAUDE_CONFIG_DIR": str(home / ".claude"), "GIT_CONFIG_GLOBAL": str(gc), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"}


def sh(env, *args, cwd=None, check=True):
    p = subprocess.run(["git"] + [str(a) for a in args], env=env, cwd=None if cwd is None else str(cwd), capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=60)
    if check:
        assert p.returncode == 0, (args, p.stderr)
    return p


class World:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.env = genv(tmp_path)
        self.home = tmp_path / "fakehome"
        self.home.mkdir()
        self.cfg = self.home / ".claude"
        self.proj = tmp_path / "workdir"
        self.remote = tmp_path / "copy-remote.git"
        sh(self.env, "init", "-q", "--bare", "-b", "main", self.remote)

    def go(self, **kw):
        kw.setdefault("env", self.env)
        return grow.run(self.home, self.cfg, self.proj, **kw)

    def first(self, **kw):
        """--copy로 주소를 받아 두고 견준다(이 PC의 길이라 --unverified)."""
        return self.go(copy=str(self.remote), unverified=True, **kw)

    def seed(self, files, branch="main", force=False, fresh=False, remote=None):
        """사본에 파일들(경로 → 바이트)로 커밋을 하나 올린다."""
        remote = self.remote if remote is None else remote
        wd = self.tmp / ("seed-%d" % next(COUNTER))
        if fresh:
            sh(self.env, "init", "-q", "-b", branch, wd)
        else:
            sh(self.env, "clone", "-q", remote, wd)
            if branch != "main":
                sh(self.env, "symbolic-ref", "HEAD", "refs/heads/" + branch, cwd=wd)
        for path, data in files.items():
            p = wd / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        sh(self.env, "add", "-A", cwd=wd)
        sh(self.env, "-c", "user.name=zz", "-c", "user.email=zz@example.org", "-c", "commit.gpgsign=false", "commit", "-q",
           "--allow-empty", "-m", "seed", cwd=wd)
        args = ["push", "-q"] + (["--force"] if force else []) + [remote, "HEAD:refs/heads/" + branch]
        sh(self.env, *args, cwd=wd)

    def seed_lines(self, lines, **kw):
        self.seed({"results/results.md": "".join(l + "\n" for l in lines).encode("utf-8")}, **kw)

    def pc_file(self):
        return results.place(self.home)

    def write_pc(self, lines, raw=None):
        p = self.pc_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw if raw is not None else "".join(l + "\n" for l in lines).encode("utf-8"))

    def pc_lines(self):
        return results.split_lines(self.pc_file().read_text(encoding="utf-8"))

    def remote_blob(self, path="results/results.md"):
        return sh(self.env, "--git-dir=" + str(self.remote), "show", "main:" + path).stdout

    def remote_head(self):
        return sh(self.env, "--git-dir=" + str(self.remote), "rev-parse", "main").stdout.decode().strip()

    def copy_ref(self, ref="refs/remotes/origin/main"):
        p = sh(self.env, "--git-dir=" + str(grow.copy_dir(self.home)), "rev-parse", "-q", "--verify", ref, check=False)
        return p.stdout.decode().strip() if p.returncode == 0 else None


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def token_of(text):
    return text.splitlines()[-1].split("--approved ", 1)[1]


# ---------- Task 4: 제 git 호출 · 주소 ----------

@pytest.mark.parametrize("text, word", [
    ("remote: HTTP Basic: Access denied", "자격"),
    ("fatal: Authentication failed for 'x'", "자격"),
    ("fatal: could not read Username for 'https://h': terminal prompts disabled", "자격"),
    ("git@h: Permission denied (publickey).\nfatal: Could not read from remote repository.", "자격"),
    ("remote: Invalid username or password.", "자격"),
    ("error: The requested URL returned error: 403", "자격"),
    ("remote: Permission to zz/x.git denied to someone.", "쓰기 권한 없음"),
    ("remote: error: GH006: Protected branch update failed", "쓰기 권한 없음"),
    (" ! [remote rejected] main (pre-receive hook declined)", "쓰기 권한 없음"),
    ("remote: Write access to repository not granted.", "쓰기 권한 없음"),
    ("fatal: unable to access 'https://h/': Could not resolve host: h", "못 닿음"),
    ("ssh: connect to host h port 22: Connection refused", "못 닿음"),
    ("fatal: Could not read from remote repository.", "못 닿음"),
    ("Host key verification failed.", "못 닿음"),
    ("remote: Repository not found.\nfatal: repository 'https://h/x.git/' not found", "그 밖"),
    ("something else entirely", "그 밖"),
    ("", "그 밖"),
])
def test_classify_words(text, word):
    assert grow.classify(text, False) == word
    assert word in grow.WORDS


def test_classify_timed_out_wins():
    assert grow.classify("Authentication failed", True) == "시간 넘김"


def test_run_env_scrubbed(monkeypatch, tmp_path):
    calls = []

    def fake(args, **kw):
        calls.append((args, kw))
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(grow.subprocess, "run", fake)
    env = {"PATH": "/bin", "GIT_DIR": "/x", "GIT_WORK_TREE": "/y", "GIT_INDEX_FILE": "/z", "GIT_SSH_COMMAND": "ssh -o Foo=1",
           "GIT_ASKPASS": "a", "GIT_CONFIG_COUNT": "1", "XDG_CONFIG_HOME": "/xdg", "SSH_ASKPASS": "s", "GIT_CONFIG_PARAMETERS": "'a=b'"}
    assert grow._run(["status"], env) == (0, b"", None)
    grow._run(["ls-remote", "x"], env, net=True)
    (a1, k1), (a2, k2) = calls
    assert a1 == ["git", "status"]
    for k in (k1, k2):
        e = k["env"]
        assert "GIT_DIR" not in e and "GIT_WORK_TREE" not in e and "GIT_INDEX_FILE" not in e
        assert e["GIT_TERMINAL_PROMPT"] == "0" and e["GCM_INTERACTIVE"] == "never"
        assert e["GIT_SSH_COMMAND"] == "ssh -o Foo=1" and e["GIT_ASKPASS"] == "a"
        assert k["stdin"] == subprocess.DEVNULL
    assert k1["timeout"] == 60 and k2["timeout"] == 20
    # 사용자가 준 것이 없으면 GIT_SSH_COMMAND를 넣지 않는다
    grow._run(["status"], {"PATH": "/bin"})
    assert "GIT_SSH_COMMAND" not in calls[-1][1]["env"]
    # 떨어진 환경
    h = tmp_path / "h"
    gc = tmp_path / "gc"
    grow._run(["ls-remote", "x"], env, net=True, iso=(h, gc), cwd="/elsewhere", extra={"GIT_AUTHOR_NAME": "devkit"})
    k = calls[-1][1]
    e = k["env"]
    assert e["GIT_CONFIG_GLOBAL"] == str(gc) and e["GIT_CONFIG_NOSYSTEM"] == "1" and e["HOME"] == str(h) and e["USERPROFILE"] == str(h)
    assert k["cwd"] == str(h)
    for gone in ("GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "XDG_CONFIG_HOME"):
        assert gone not in e
    assert e["GIT_AUTHOR_NAME"] == "devkit"


def test_run_maps_failures(monkeypatch):
    def timeout(args, **kw):
        raise subprocess.TimeoutExpired(args, 20)

    def nogit(args, **kw):
        raise FileNotFoundError("git")

    def denied(args, **kw):
        return types.SimpleNamespace(returncode=128, stdout=b"zz", stderr=b"fatal: Authentication failed for 'https://h/'")

    monkeypatch.setattr(grow.subprocess, "run", timeout)
    assert grow._run(["x"], {}, net=True) == (124, b"", "시간 넘김")
    monkeypatch.setattr(grow.subprocess, "run", nogit)
    assert grow._run(["x"], {}) == (127, b"", "그 밖")
    monkeypatch.setattr(grow.subprocess, "run", denied)
    assert grow._run(["x"], {}) == (128, b"zz", "자격")


@pytest.mark.parametrize("addr, https, shown, normed", [
    ("git@example.org:zz/demo-app.git", "https://example.org/zz/demo-app.git", "example.org/…/demo-app.git", "example.org/zz/demo-app"),
    ("ssh://git@example.org/zz/demo-app.git", "https://example.org/zz/demo-app.git", "example.org/…/demo-app.git", "example.org/zz/demo-app"),
    ("ssh://example.org:2222/zz/demo-app", "https://example.org/zz/demo-app", "example.org/…/demo-app", "example.org/zz/demo-app"),
    ("https://EXAMPLE.org/zz/demo-app/", "https://EXAMPLE.org/zz/demo-app/", "EXAMPLE.org/…/demo-app", "example.org/zz/demo-app"),
])
def test_https_form_and_shown(addr, https, shown, normed):
    assert grow.https_form(addr) == https
    assert grow.shown(addr) == shown
    assert grow.norm(addr) == normed


def test_local_path_has_no_https_form_and_shows_last_name():
    assert grow.https_form("/x/y/demo-app.git") is None
    assert grow.shown("/x/y/demo-app.git") == "demo-app.git"
    assert grow.shown("/x/y/demo-app.git/") == "demo-app.git"


def test_address_token_refused(tmp_path):
    env = genv(tmp_path)
    assert grow.check_address("https://zz:abc@example.org/zz/demo-app.git", tmp_path, env) == "주소에 자격을 넣지 않습니다"


@pytest.mark.parametrize("addr", ["/tmp/a b/c.git", "https://example.org/a\nb", "git@example.org:zz/a\tb"])
def test_address_space_refused(tmp_path, addr):
    assert grow.check_address(addr, tmp_path, genv(tmp_path)) == "공백이 든 길은 받지 않습니다"


@pytest.mark.parametrize("addr, msg", [
    ("http://example.org/x", grow.MSG_FORM_KIND),
    ("git://example.org/x", grow.MSG_FORM_KIND),
    ("ext::sh -c x", grow.MSG_FORM_BAD),
    ("ext::x", grow.MSG_FORM_KIND),
    ("rel/path", grow.MSG_FORM_KIND),
    ("https://example.org", grow.MSG_FORM_KIND),
    ("-x", grow.MSG_FORM_DASH),
    ("--upload-pack=x", grow.MSG_FORM_DASH),
])
def test_address_forms_refused(tmp_path, addr, msg):
    assert grow.check_address(addr, tmp_path, genv(tmp_path)) == msg


def test_address_inside_devkit_refused(tmp_path):
    env = genv(tmp_path)
    assert grow.check_address(str(REPO / "kit"), REPO, env) == "devkit 저장소 안의 길은 받지 않습니다"
    assert grow.check_address(str(REPO), REPO, env) == "devkit 저장소 안의 길은 받지 않습니다"


def test_address_devkit_remote_refused(tmp_path):
    env = genv(tmp_path)
    fake = tmp_path / "fake-devkit"
    sh(env, "init", "-q", fake)
    sh(env, "remote", "add", "origin", "https://example.org/zz/demo-kit.git", cwd=fake)
    msg = "devkit 저장소 자신의 원격은 받지 않습니다 — 사본은 비공개 저장소에"
    assert grow.check_address("https://EXAMPLE.org/zz/demo-kit/", fake, env) == msg
    assert grow.check_address("git@example.org:zz/demo-kit.git", fake, env) == msg
    assert grow.check_address("https://example.org/zz/other.git", fake, env) is None


def test_address_non_bare_refused(tmp_path):
    env = genv(tmp_path)
    work = tmp_path / "work"
    sh(env, "init", "-q", work)
    assert grow.check_address(str(work), tmp_path / "fake-root", env) == "작업 폴더 없는 저장소만 받습니다"
    assert grow.check_address(str(tmp_path / "nothing-here"), tmp_path / "fake-root", env) == "작업 폴더 없는 저장소만 받습니다"


def test_address_bare_local_accepted(w):
    assert grow.check_address(str(w.remote), w.tmp / "fake-root", w.env) is None


# ---------- Task 5: 비공개 확인 · copy.git · 설정 검사 ----------

def test_private_check_three_ways(monkeypatch, w):
    seen = []
    answers = [(0, b"", None), (128, b"", "자격"), (128, b"", "못 닿음"), (128, b"", "그 밖")]

    def fake(args, env, net=False, iso=None, cwd=None, extra=None):
        assert iso is not None and net is True
        assert os.path.isdir(str(iso[0])) and os.path.isfile(str(iso[1]))
        assert os.path.getsize(str(iso[1])) == 0 and os.listdir(str(iso[0])) == []
        assert "core.askPass=" in args and "credential.helper=" in args
        seen.append(args)
        return answers[len(seen) - 1]

    monkeypatch.setattr(grow, "_run", fake)
    got = [grow.private_check(HTTPS, w.home, w.env) for _ in answers]
    assert got == ["읽힘", "자격", "그 밖", "그 밖"]
    assert seen[0][-2:] == ["--", HTTPS]
    assert [n for n in os.listdir(str(grow.base(w.home))) if n.startswith("tmp-iso-")] == []


def test_private_check_ssh_forms_are_asked_as_https(monkeypatch, w):
    seen = []

    def fake(args, env, net=False, iso=None, cwd=None, extra=None):
        seen.append(args[-1])
        return (128, b"", "자격")

    monkeypatch.setattr(grow, "_run", fake)
    assert grow.private_check("git@example.org:zz/demo-app.git", w.home, w.env) == "자격"
    assert seen == [HTTPS]


def test_private_check_local_path_is_unknown(monkeypatch, w):
    def boom(*a, **k):
        raise AssertionError("local path must not reach git")

    monkeypatch.setattr(grow, "_run", boom)
    assert grow.private_check(str(w.remote), w.home, w.env) == "그 밖"


@pytest.mark.parametrize("unverified", [False, True])
def test_copy_readable_refused(monkeypatch, w, unverified):
    monkeypatch.setattr(grow, "private_check", lambda a, h, e: "읽힘")
    rc, text = w.go(copy=HTTPS, unverified=unverified)
    assert rc == 1 and text == "자격 없이 읽히는 저장소입니다 — 비공개 저장소여야 합니다"
    assert not grow.copy_dir(w.home).exists()


def test_copy_unverified_needed(w):
    rc, text = w.go(copy=str(w.remote))
    assert rc == 2 and text == "비공개인지 확인하지 못했습니다 — 사용자가 직접 확인한 뒤 --unverified를 붙여 다시"
    assert not grow.copy_dir(w.home).exists()


def test_copy_unreachable(monkeypatch, w):
    real = grow._run
    monkeypatch.setattr(grow, "private_check", lambda a, h, e: "자격")

    def fake(args, env, **kw):
        if "ls-remote" in args:
            return (128, b"", "못 닿음")
        return real(args, env, **kw)

    monkeypatch.setattr(grow, "_run", fake)
    rc, text = w.go(copy=HTTPS)
    assert rc == 1 and text == "닿지 못했습니다(못 닿음) — 터미널에서 그 저장소에 한 번 닿아 자격을 넣어 둔 뒤 다시"
    assert not grow.copy_dir(w.home).exists()


def config_keys(w):
    p = sh(w.env, "config", "--file", grow.copy_dir(w.home) / "config", "--name-only", "--list")
    return p.stdout.decode().split()


def test_copy_makes_bare_with_allowed_keys(w):
    rc, text = w.first()
    assert rc == 0 and text == "맞출 것 없음"
    cd = grow.copy_dir(w.home)
    keys = config_keys(w)
    assert set(keys) <= set(grow.ALLOWED_KEYS) and keys.count("remote.origin.url") == 1
    assert sh(w.env, "config", "--file", cd / "config", "--get", "remote.origin.url").stdout.decode().strip() == str(w.remote)
    assert (cd / "no-hooks").is_dir() and os.listdir(str(cd / "no-hooks")) == []
    assert not (cd / "hooks").exists() and not (cd / ".tmpl").exists()
    res = grow.base(w.home) / "results"
    assert res.is_dir() and stat.S_IMODE(res.stat().st_mode) == 0o700
    assert [n for n in os.listdir(str(grow.base(w.home))) if n.startswith(("copy.git.tmp-", "tmp-"))] == []
    # 설정 검사는 이 상태를 통과한다
    assert grow.config_ok(w.home, w.env, w.tmp / "fake-root")


def test_make_copy_ignores_global_init_config(tmp_path):
    tmpl = tmp_path / "tmpl"
    (tmpl / "hooks").mkdir(parents=True)
    (tmpl / "hooks" / "pre-push").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (tmpl / "config").write_text("[core]\n\tsshCommand = false\n", encoding="utf-8")
    env = genv(tmp_path, extra_config="[init]\n\ttemplateDir = %s\n\tdefaultBranch = zz\n" % tmpl)
    home = tmp_path / "fakehome"
    home.mkdir()
    remote = tmp_path / "copy-remote.git"
    sh(env, "init", "-q", "--bare", remote)
    grow._mkdir_private(grow.base(home))
    assert grow.make_copy(str(remote), home, env) is None
    cd = grow.copy_dir(home)
    assert not (cd / "hooks").exists() and (cd / "no-hooks").is_dir()
    assert "sshcommand" not in (cd / "config").read_text(encoding="utf-8").lower()
    assert grow.config_ok(home, env, tmp_path / "fake-root")


def test_copy_leftover_tmp_removed(w):
    left = grow.base(w.home) / "copy.git.tmp-zz"
    left.mkdir(parents=True)
    (left / "junk").write_text("x", encoding="utf-8")
    link = grow.base(w.home) / "copy.git.tmp-link"
    link.symlink_to(w.tmp)
    assert w.first()[0] == 0
    assert [n for n in os.listdir(str(grow.base(w.home))) if n.startswith("copy.git.tmp-")] == []
    assert w.tmp.is_dir()


def test_copy_other_address_refused(w):
    other = w.tmp / "other-remote.git"
    sh(w.env, "init", "-q", "--bare", "-b", "main", other)
    assert w.first()[0] == 0
    cfg = (grow.copy_dir(w.home) / "config").read_bytes()
    rc, text = w.go(copy=str(other), unverified=True)
    assert rc == 1 and text == "이미 다른 사본 주소가 있습니다 — 바꾸려면 사람이 ~/.devkit-grow/copy.git 을 지우고 다시 준다"
    assert (grow.copy_dir(w.home) / "config").read_bytes() == cfg
    assert w.go(copy=str(w.remote), unverified=True) == (0, "맞출 것 없음")


def _add_key(p):
    p.write_text(p.read_text(encoding="utf-8") + "[core]\n\tsshCommand = false\n", encoding="utf-8")


def _http_url(p):
    s = p.read_text(encoding="utf-8")
    p.write_text(re.sub(r"url = .*", "url = http://example.org/x", s), encoding="utf-8")


def _two_urls(p):
    p.write_text(p.read_text(encoding="utf-8") + "[remote \"origin\"]\n\turl = %s\n" % HTTPS, encoding="utf-8")


def _include(p):
    p.write_text(p.read_text(encoding="utf-8") + "[include]\n\tpath = /nonexistent\n", encoding="utf-8")


@pytest.mark.parametrize("edit", [_add_key, _http_url, _two_urls, _include])
def test_config_edited_refused(monkeypatch, w, edit):
    assert w.first()[0] == 0
    edit(grow.copy_dir(w.home) / "config")
    real = grow._run
    net = []

    def count(args, env, **kw):
        if "ls-remote" in args or "fetch" in args or "push" in args:
            net.append(args)
        return real(args, env, **kw)

    monkeypatch.setattr(grow, "_run", count)
    msg = "copy.git의 설정이 꾸러미가 만든 것과 다릅니다 — ~/.devkit-grow/copy.git 만 지우고 doctor.py grow --copy <주소>를 다시"
    assert w.go() == (1, msg)
    assert w.go(copy=str(w.remote), unverified=True) == (1, msg)
    assert net == []


def test_copy_place_symlink_refused(w):
    other = w.tmp / "elsewhere"
    other.mkdir()
    grow.base(w.home).mkdir()
    grow.copy_dir(w.home).symlink_to(other)
    msg = "~/.devkit-grow 자리에 심볼릭 링크가 있어 멈춥니다"
    assert w.go() == (1, msg)
    assert w.go(copy=str(w.remote), unverified=True) == (1, msg)
    assert os.listdir(str(other)) == []


def test_base_place_symlink_refused(w):
    other = w.tmp / "elsewhere"
    other.mkdir()
    grow.base(w.home).symlink_to(other)
    assert w.go(copy=str(w.remote), unverified=True) == (1, "~/.devkit-grow 자리에 심볼릭 링크가 있어 멈춥니다")
    assert os.listdir(str(other)) == []


# ---------- Task 6: 견주기 · 훑기 · 표 ----------

def test_grow_no_address(w):
    assert w.go() == (1, "사본 주소가 없습니다 — doctor.py grow --copy <주소>")
    assert not grow.base(w.home).exists()


def test_grow_no_home():
    assert grow.run(None, None, None)[0] == 1


def test_copy_without_main(w):
    w.seed_lines([L(1)], branch="master")
    rc, text = w.first()
    assert (rc, text) == (1, "사본에 main 가지가 없습니다")


def test_empty_copy_first_show(w):
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    assert rc == 2
    assert text.splitlines()[-1] == "승인되면: doctor.py grow --approved " + grow.token(ZERO, 2, [L(1), L(2)])
    assert re.fullmatch(r"승인되면: doctor.py grow --approved 0{40}:2:[0-9a-f]{64}", text.splitlines()[-1])
    assert "올릴 줄 2개(사본에 없는 줄 — 전문):" in text and L(1) in text and L(2) in text
    assert text.splitlines()[0] == "사본: copy-remote.git"
    assert "내려올 줄: 0줄" in text.splitlines()


def test_download_only(w):
    w.seed_lines([L(1), L(2)])
    rc, text = w.first()
    assert rc == 0 and text == "내려받았습니다: 2줄"
    assert w.pc_lines() == [L(1), L(2)]
    assert stat.S_IMODE(w.pc_file().stat().st_mode) == 0o600


def test_nothing_to_sync(w):
    w.seed_lines([L(1), L(2)])
    w.write_pc([L(2), L(1)])
    assert w.first() == (0, "맞출 것 없음")
    assert w.pc_lines() == [L(2), L(1)]


def test_held_only(w):
    held = L(3, reason="demo-app 에서 헤맴")
    w.proj = w.tmp / "demo-app"
    w.write_pc([held])
    rc, text = w.first()
    assert rc == 0
    lines = text.splitlines()
    assert lines[0] == "맞출 것 없음 — 걸린 줄 1개(올리지 않음)"
    assert "%s — 이름이 들어 있음" % held in lines
    assert grow.MSG_HELD_HOW in lines
    assert text.count("demo-app") == 1
    assert w.pc_lines() == [held]


def test_show_with_one_held(w):
    held = L(3, reason="demo-app 에서 헤맴")
    w.proj = w.tmp / "demo-app"
    w.write_pc([L(1), L(2), held])
    rc, text = w.first()
    lines = text.splitlines()
    assert rc == 2
    assert L(1) in lines and L(2) in lines
    assert "걸린 줄 1개(올리지 않음):" in lines and "%s — 이름이 들어 있음" % held in lines
    assert "내려올 줄: 0줄" in lines
    assert lines[-1].startswith("승인되면: doctor.py grow --approved ")
    assert held not in lines


def test_held_bad_form_and_copy_bad(w):
    bad_pc = "- 이건 줄의 꼴이 아니다"
    w.seed({"results/results.md": (L(1) + "\n쓰레기 줄\n").encode("utf-8")})
    w.write_pc([bad_pc])
    rc, text = w.first()
    lines = text.splitlines()
    assert rc == 0 and "내려받았습니다: 1줄" in lines
    assert "걸린 줄 1개(올리지 않음):" in lines and "%s — 꼴이 다름" % bad_pc in lines
    assert "사본 쪽의 꼴이 다른 줄 1개는 내려받지 않음" in lines
    assert "쓰레기" not in w.pc_file().read_text(encoding="utf-8")


def test_held_line_control_chars_masked(w):
    bad = "- 줄\u202e거꾸로\x07끝 " + "가" * 300
    w.write_pc([], raw=(bad + "\n").encode("utf-8"))
    rc, text = w.first()
    assert rc == 0 and "\u202e" not in text and "\x07" not in text
    assert "- 줄?거꾸로?끝 " in text
    held = [l for l in text.splitlines() if l.endswith(" — 꼴이 다름")][0]
    assert len(held) < 220


def test_scan_names_project_records(w):
    rec = {"version": 2, "plugins": {"devkit@devkit": [
        {"scope": "local", "projectPath": str(w.tmp / "demo-site")},
        {"scope": "local", "projectPath": "C:\\w\\demo-win\\"},
        {"scope": "user", "installPath": "/x"}]}}
    p = w.cfg / "plugins" / "installed_plugins.json"
    p.parent.mkdir(parents=True)
    p.write_text(__import__("json").dumps(rec), encoding="utf-8")
    names, had = grow.scan_names(w.home, w.tmp / "demo-app", w.cfg)
    assert had is True
    assert {"fakehome", "demo-app", "demo-site", "demo-win"} <= set(names)
    # 실행 안에서: 기록이 있으면 안내 줄이 없고, 없으면 있다
    w.write_pc([L(1, reason="demo-site 에서")])
    rc, text = w.first()
    assert rc == 0 and grow.MSG_NO_PROJ not in text and "걸린 줄 1개" in text
    p.write_text(__import__("json").dumps({"plugins": {"devkit@devkit": [{"scope": "user"}]}}), encoding="utf-8")
    names2, had2 = grow.scan_names(w.home, w.tmp / "demo-app", w.cfg)
    assert had2 is False
    rc, text = w.go()
    assert grow.MSG_NO_PROJ in text.splitlines()


def test_scan_names_without_config(w):
    assert grow.scan_names(w.home, None, None) == (["fakehome"], False)
    assert grow.scan_names(w.home, w.tmp / "x" / "demo-app", w.cfg) == (["fakehome", "demo-app"], False)


def test_scan_names_word_boundary(w):
    names = ["main"]
    c = grow.compare([L(1, reason="domain 에서")], "", names)
    assert c["up"] == [L(1, reason="domain 에서")] and c["held"] == []
    c = grow.compare([L(1, reason="main 에서")], "", names)
    assert c["up"] == [] and c["held"] == [(L(1, reason="main 에서"), "이름이 들어 있음")]
    c = grow.compare([L(1, reason="abc 에서")], "", ["abc"])
    assert c["up"] != []


def test_compare_dedupe_and_crlf():
    a, b = L(1), L(2)
    c = grow.compare([a, "", b, a, b + "\r"], a + "\r\n" + L(5) + "\r\n", [])
    assert c["up"] == [b] and c["down"] == [L(5)] and c["held"] == [] and c["copy_bad"] == 0


def test_rewritten_copy(w):
    w.seed_lines([L(1)])
    w.write_pc([L(1)])
    assert w.first() == (0, "맞출 것 없음")
    before = w.copy_ref()
    assert before
    w.seed_lines([L(9)], fresh=True, force=True)
    pc_before = w.pc_file().read_bytes()
    rc, text = w.go()
    assert rc == 2
    assert text.splitlines()[-1] == "사본의 기록이 바뀌었습니다 — 누가 강제로 고쳤는지 확인하세요"
    assert "승인되면" not in text
    assert w.pc_file().read_bytes() == pc_before
    assert w.copy_ref() == before


def test_rewritten_copy_stays_refused(w):
    w.seed_lines([L(1)])
    w.write_pc([L(1)])
    assert w.first()[0] == 0
    w.seed_lines([L(9)], fresh=True, force=True)
    head = w.remote_head()
    outs = [w.go() for _ in range(3)]
    assert outs[0] == outs[1] == outs[2]
    assert outs[0][0] == 2 and outs[0][1].endswith("누가 강제로 고쳤는지 확인하세요")
    assert w.remote_head() == head


def test_rewritten_copy_ignores_approved(w):
    w.seed_lines([L(1)])
    assert w.first()[0] == 0
    w.write_pc([L(1), L(2)])
    rc, text = w.go()
    tok = token_of(text)
    w.seed_lines([L(9)], fresh=True, force=True)
    head = w.remote_head()
    rc, text = w.go(approved=tok)
    assert rc == 2 and "누가 강제로 고쳤는지 확인하세요" in text and w.remote_head() == head


def test_ancestor_moves_ref_forward(w):
    w.seed_lines([L(1)])
    assert w.first()[0] == 0
    first = w.copy_ref()
    w.seed_lines([L(1), L(2)])
    assert w.go()[0] == 0
    assert w.copy_ref() != first and w.copy_ref() == w.remote_head()


def test_copy_file_too_big(w):
    w.seed({"results/results.md": b"x" * (grow.LIMIT + 1)})
    assert w.first() == (1, "사본의 파일이 너무 큽니다")


def test_pc_file_too_big(w):
    w.write_pc([], raw=b"x" * (grow.LIMIT + 1))
    assert w.first() == (1, "남긴 결과 파일이 너무 큽니다")


def test_copy_results_path_is_not_a_file(w):
    w.seed({"results/results.md/inner.md": b"x\n"})
    rc, text = w.first()
    assert rc == 1 and text.startswith("사본을 견주지 못했습니다(")


def test_show_21_lines(w):
    lines = [L(i) for i in range(21)]
    w.write_pc(lines)
    rc, text = w.first()
    out = text.splitlines()
    assert rc == 2
    assert len([l for l in out if l.startswith("- 2026-")]) == 20
    assert L(20) not in out and "나머지 1줄은 다음에" in out
    assert out[-1] == "승인되면: doctor.py grow --approved " + grow.token(ZERO, 21, lines[:20])


def test_network_fail_stops_once(monkeypatch, w):
    assert w.first()[0] == 0
    real = grow._run
    nets = []

    def fake(args, env, net=False, **kw):
        if net:
            nets.append(args)
            return (128, b"", "못 닿음")
        return real(args, env, net=net, **kw)

    monkeypatch.setattr(grow, "_run", fake)
    rc, text = w.go()
    assert rc == 1 and text == "닿지 못했습니다(못 닿음) — 터미널에서 그 저장소에 한 번 닿아 자격을 넣어 둔 뒤 다시"
    assert len(nets) == 1


def test_sandbox_probe(w):
    if os.geteuid() == 0:
        pytest.skip("root는 쓰기 권한 검사에 걸리지 않는다")
    assert w.first()[0] == 0
    b = grow.base(w.home)
    os.chmod(str(b), 0o500)
    try:
        assert w.go() == (1, "쓰지 못했습니다 — 샌드박스 안이면 밖에서 돌려야 합니다")
    finally:
        os.chmod(str(b), 0o700)


# ---------- Task 7: 올리기 · 승인 표 · 진단용 상태 ----------

def test_first_upload_to_empty_copy(w):
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    assert rc == 2
    rc, text = w.go(approved=token_of(text))
    assert (rc, text) == (0, "올렸습니다: 2줄")
    assert w.remote_blob() == (L(1) + "\n" + L(2) + "\n").encode("utf-8")
    parents = sh(w.env, "--git-dir=" + str(w.remote), "rev-list", "--parents", "-n", "1", "main").stdout.decode().split()
    assert len(parents) == 1
    assert w.copy_ref() == w.remote_head()
    assert w.go() == (0, "맞출 것 없음")
    assert w.pc_lines() == [L(1), L(2)]


def test_second_upload_has_parent_and_downloads(w):
    w.seed_lines([L(5)])
    w.write_pc([L(1)])
    rc, text = w.first()
    assert rc == 2 and "내려올 줄: 1줄" in text.splitlines()
    rc, text = w.go(approved=token_of(text))
    assert rc == 0 and text.splitlines() == ["올렸습니다: 1줄", "내려받았습니다: 1줄"]
    assert w.remote_blob() == (L(5) + "\n" + L(1) + "\n").encode("utf-8")
    assert set(w.pc_lines()) == {L(1), L(5)}
    parents = sh(w.env, "--git-dir=" + str(w.remote), "rev-list", "--parents", "-n", "1", "main").stdout.decode().split()
    assert len(parents) == 2


def test_commit_author_and_committer(w):
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    assert w.go(approved=token_of(text))[0] == 0
    obj = sh(w.env, "--git-dir=" + str(w.remote), "cat-file", "-p", "main").stdout.decode("utf-8")
    assert re.search(r"^author devkit <devkit@localhost> \d+ \+0000$", obj, re.M)
    assert re.search(r"^committer devkit <devkit@localhost> \d+ \+0000$", obj, re.M)
    assert obj.rstrip().endswith("남긴 결과 2줄")


def test_upload_keeps_other_files(w):
    w.seed({"results/results.md": (L(1) + "\n").encode("utf-8"), "other/x.md": b"keep me\n", "results/more.md": b"m\n"})
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    assert rc == 2
    assert w.go(approved=token_of(text))[0] == 0
    assert w.remote_blob("other/x.md") == b"keep me\n" and w.remote_blob("results/more.md") == b"m\n"
    assert w.remote_blob() == (L(1) + "\n" + L(2) + "\n").encode("utf-8")


def test_upload_copy_without_trailing_newline(w):
    w.seed({"results/results.md": L(1).encode("utf-8")})
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    assert rc == 2
    assert w.go(approved=token_of(text))[0] == 0
    assert w.remote_blob() == (L(1) + "\n" + L(2) + "\n").encode("utf-8")


def test_upload_keeps_crlf_bytes_of_copy(w):
    w.seed({"results/results.md": (L(1) + "\r\n").encode("utf-8")})
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    assert rc == 2 and "내려올 줄: 0줄" in text.splitlines() and L(1) not in text.splitlines()
    assert w.go(approved=token_of(text))[0] == 0
    assert w.remote_blob() == (L(1) + "\r\n" + L(2) + "\n").encode("utf-8")


def test_approved_after_file_grows(w):
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    tok = token_of(text)
    w.write_pc([L(1), L(2), L(3)])
    assert w.go(approved=tok) == (0, "올렸습니다: 2줄")
    assert w.remote_blob() == (L(1) + "\n" + L(2) + "\n").encode("utf-8")
    rc, text = w.go()
    assert rc == 2 and L(3) in text.splitlines() and L(1) not in text.splitlines()


def test_approved_after_earlier_line_edited(w):
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    tok = token_of(text)
    w.write_pc([L(7), L(2)])
    head = w.copy_ref()
    rc, text = w.go(approved=tok)
    assert rc == 2 and text.splitlines()[0] == "보인 뒤에 바뀌었습니다"
    assert text.splitlines()[-1].startswith("승인되면: ")
    assert w.copy_ref() == head
    assert sh(w.env, "--git-dir=" + str(w.remote), "rev-parse", "-q", "--verify", "main", check=False).returncode != 0


def test_approved_after_pc_file_shrinks(w):
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    tok = token_of(text)
    w.write_pc([L(1)])
    rc, text = w.go(approved=tok)
    assert rc == 2 and text.splitlines()[0] == "보인 뒤에 바뀌었습니다"


def test_approved_after_copy_moved(w):
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    tok = token_of(text)
    w.seed_lines([L(8)])
    head = w.remote_head()
    rc, text = w.go(approved=tok)
    assert rc == 2 and text.splitlines()[0] == "보인 뒤에 바뀌었습니다"
    assert "내려올 줄: 1줄" in text.splitlines()
    assert w.remote_head() == head


@pytest.mark.parametrize("tok", ["abc", "x" * 40 + ":1:" + "0" * 64, "a" * 40 + ":1:" + "b" * 64 + ":3", "a" * 40 + ":1", ""])
def test_approved_token_bad_form(w, tok):
    assert w.go(approved=tok) == (1, "--approved 표의 꼴이 다릅니다 — doctor.py grow가 보인 줄을 그대로 쓴다")


def test_readable_just_before_upload(monkeypatch, w):
    w.write_pc([L(1)])
    rc, text = w.first()
    assert rc == 2
    monkeypatch.setattr(grow, "private_check", lambda a, h, e: "읽힘")
    rc, text = w.go(approved=token_of(text))
    assert (rc, text) == (1, "사본이 자격 없이 읽힙니다 — 공개로 바뀌었는지 확인하세요")
    assert sh(w.env, "--git-dir=" + str(w.remote), "rev-parse", "-q", "--verify", "main", check=False).returncode != 0


def test_unknown_just_before_upload_passes(monkeypatch, w):
    w.write_pc([L(1)])
    rc, text = w.first()
    monkeypatch.setattr(grow, "private_check", lambda a, h, e: "그 밖")
    assert w.go(approved=token_of(text)) == (0, "올렸습니다: 1줄")


def test_push_rejected(w):
    w.write_pc([L(1)])
    rc, text = w.first()
    (w.remote / "refs" / "heads" / "main.lock").write_text("", encoding="utf-8")    # 사본 쪽 가지가 잠겨 올리기가 거절된다
    rc, text = w.go(approved=token_of(text))
    lines = text.splitlines()
    assert rc == 1
    assert lines[0].startswith("올리지 못했습니다(") and lines[0].endswith(") — doctor.py grow를 다시")
    assert lines[1] == "~/.devkit-grow/copy.git 만 지우고 --copy를 다시"
    left = [n for n in os.listdir(str(grow.copy_dir(w.home))) if n.startswith(("tmp-index-", "tmp-"))]
    assert left == []
    assert w.pc_lines() == [L(1)]


def test_global_hooks_and_eol_config(tmp_path):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    mark = tmp_path / "MARK"
    for name in ("pre-push", "post-commit", "reference-transaction", "pre-commit"):
        h = hooks / name
        h.write_text("#!/bin/sh\ncase \"$(pwd)\" in */.devkit-grow/*) echo hit >> %s; exit 1;; esac\nexit 0\n" % mark, encoding="utf-8")
        os.chmod(str(h), 0o755)
    tmpl = tmp_path / "tmpl"
    (tmpl / "hooks").mkdir(parents=True)
    (tmpl / "hooks" / "pre-push").write_text("#!/bin/sh\necho hit >> %s\nexit 1\n" % mark, encoding="utf-8")
    os.chmod(str(tmpl / "hooks" / "pre-push"), 0o755)
    w = World(tmp_path)
    w.env = genv(tmp_path, extra_config=("[core]\n\thooksPath = %s\n\tautocrlf = true\n\teol = crlf\n[commit]\n\tgpgSign = true\n"
                                         "[gpg]\n\tprogram = %s\n[init]\n\ttemplateDir = %s\n") % (hooks, tmp_path / "no-gpg", tmpl))
    w.write_pc([L(1), L(2)])
    rc, text = w.first()
    assert rc == 2
    assert w.go(approved=token_of(text)) == (0, "올렸습니다: 2줄")
    assert not mark.exists()
    assert b"\r" not in w.remote_blob()
    assert w.remote_blob() == (L(1) + "\n" + L(2) + "\n").encode("utf-8")
    assert not (grow.copy_dir(w.home) / "hooks").exists()


def test_state_values(w):
    assert grow.state(None) is None
    assert grow.state(w.home, w.env) == {"place": False, "count": 0, "lines": 0, "bad": 0, "copy": None}
    grow._mkdir_private(grow.base(w.home))
    assert grow.state(w.home, w.env) == {"place": True, "count": 0, "lines": 0, "bad": 0, "copy": None}
    w.write_pc([], raw=(L(1, word="답 없음") + "\n" + L(1) + "\n" + L(2) + "\n쓰레기 줄\n").encode("utf-8"))
    assert grow.make_copy(str(w.remote), w.home, w.env) is None

    def files():
        return sorted((str(Path(r) / n) for r, ds, fs in os.walk(str(w.home)) for n in ds + fs))

    before = files()
    st = grow.state(w.home, w.env)
    assert st == {"place": True, "count": 2, "lines": 3, "bad": 1, "copy": "copy-remote.git"}
    assert files() == before


def test_state_copy_with_bad_config_value(w):
    assert w.first()[0] == 0
    p = grow.copy_dir(w.home) / "config"
    p.write_text(re.sub(r"url = .*", "url = http://example.org/x", p.read_text(encoding="utf-8")), encoding="utf-8")
    assert grow.state(w.home, w.env)["copy"] == "설정이 다름"


def test_state_symlinked_place_is_not_a_place(w):
    other = w.tmp / "elsewhere"
    other.mkdir()
    grow.base(w.home).symlink_to(other)
    assert grow.state(w.home, w.env) == {"place": False, "count": 0, "lines": 0, "bad": 0, "copy": None}


def test_grow_python38_and_imports():
    src = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert re.search(pat, src, re.M) is None, pat
    allowed = {"os", "sys", "re", "subprocess", "hashlib", "datetime", "pathlib", "shutil", "shlex", "conduct", "results"}
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            seen |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            seen.add((node.module or "").split(".")[0])
    assert seen <= allowed, seen
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = {a.name for a in node.names} | {getattr(node, "module", None)}
            assert not names & {"conduct", "results"}
    assert "dont_write_bytecode = True" in src


def test_grow_import_quiet():
    code = ("import subprocess, sys\nsubprocess.run = None\nsubprocess.Popen = None\n"
            "sys.path.insert(0, %r)\nimport grow\nassert 'conduct' not in sys.modules\nassert 'results' not in sys.modules\n"
            "assert sys.dont_write_bytecode\n" % str(SCRIPTS))
    p = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    assert p.returncode == 0 and p.stdout == b"" and p.stderr == b"", p.stderr


def test_grow_no_home_path_printed(monkeypatch, w):
    outs = []

    def rec(res):
        outs.append(res[1])
        return res

    w.write_pc([L(1), L(2), L(3, reason="demo-app 에서")])
    w.proj = w.tmp / "demo-app"
    rec(w.go())
    rec(w.first())
    rc, text = rec(w.go())
    rec(w.go(approved=token_of(text)))
    rec(w.go())
    rec(w.go(approved="abc"))
    rec(w.go(copy="http://example.org/x"))
    rec(w.go(copy=str(w.tmp / "nothing")))
    w.seed_lines([L(1), L(2), L(9)])
    rec(w.go())
    monkeypatch.setattr(grow, "private_check", lambda a, h, e: "읽힘")
    rec(w.go(copy=HTTPS))
    (grow.copy_dir(w.home) / "config").write_text("[core]\n\tsshCommand = false\n", encoding="utf-8")
    rec(w.go())
    assert len(outs) >= 10
    for t in outs:
        assert str(w.home) not in t and str(w.tmp) not in t, t


# ---------- doctor.py grow ----------

DOCTOR = SCRIPTS / "doctor.py"
RESULTS_CLI = SCRIPTS / "results.py"


def cli(env, *args, script=DOCTOR, cwd=None, extra=None):
    e = dict(env)
    e.update(extra or {})
    p = subprocess.run([sys.executable, "-B", str(script)] + [str(a) for a in args], env=e, cwd=None if cwd is None else str(cwd),
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    out = p.stdout.decode("utf-8")
    err = p.stderr.decode("utf-8")
    assert "Traceback" not in out + err
    return p.returncode, out


def home_env(tmp_path, name):
    env = genv(tmp_path)
    home = tmp_path / name
    home.mkdir(exist_ok=True)
    env.update({"HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(home / ".claude")})
    return env, home


def doctor_imports():
    """doctor.py 소스에서 `import grow` 문이 든 가장 가까운 함수 이름들(맨 위 몸통이면 None)."""
    tree = ast.parse(DOCTOR.read_text(encoding="utf-8"))
    found = []

    def walk(node, fn):
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(child, ast.Import) and any(a.name == "grow" for a in child.names):
                found.append(fn)
            if isinstance(child, ast.ImportFrom) and (child.module or "") == "grow":
                found.append(fn)
            walk(child, name)

    walk(tree, None)
    return found


def test_doctor_grow_lazy_import():
    assert sorted(doctor_imports(), key=str) == ["_grow_main", "diag_data"]
    src = DOCTOR.read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+results\b", src, re.M)


def test_conduct_import_no_grow():
    code = ("import sys\nsys.path.insert(0, %r)\nimport conduct\n"
            "assert 'grow' not in sys.modules and 'results' not in sys.modules\n" % str(SCRIPTS))
    p = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    assert p.returncode == 0, p.stderr


def test_grow_cli_usage_contains():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import doctor
    finally:
        sys.path.remove(str(SCRIPTS))
    u = doctor.USAGE
    assert "| grow [--copy <주소> [--unverified]] [--approved <표>] [--project DIR]" in u
    assert "[--project DIR]] | note add|remove|show [--project DIR]" in u
    assert "pull [--approved <원격 커밋>:<내 자리 커밋>]" in u
    assert u.startswith("쓰는 법")


@pytest.mark.parametrize("args", [("grow", "--unverified"), ("grow", "--copy", "/x", "--approved", "y"), ("grow", "--bogus"),
                                  ("grow", "--copy"), ("grow", "extra")])
def test_grow_cli_bad_combos(tmp_path, args):
    env, home = home_env(tmp_path, "h")
    rc, out = cli(env, *args)
    assert rc == 1 and out.startswith("쓰는 법")
    assert not (home / ".devkit-grow").exists()


def test_grow_cli_no_home(tmp_path):
    env = genv(tmp_path)
    for k in ("HOME", "USERPROFILE", "CLAUDE_CONFIG_DIR"):
        env.pop(k, None)
    rc, out = cli(env, "grow")
    assert rc == 1 and "홈 폴더를 찾지 못했습니다" in out


def test_grow_cli_no_address_makes_nothing(tmp_path):
    env, home = home_env(tmp_path, "h")
    rc, out = cli(env, "grow", cwd=tmp_path)
    assert (rc, out) == (1, "사본 주소가 없습니다 — doctor.py grow --copy <주소>\n")
    assert not (home / ".devkit-grow").exists()


def test_grow_cli_end_to_end(tmp_path):
    env_a, home_a = home_env(tmp_path, "home-a")
    env_b, home_b = home_env(tmp_path, "home-b")
    remote = tmp_path / "copy-remote.git"
    sh(env_a, "init", "-q", "--bare", "-b", "main", remote)
    work = tmp_path / "workdir"
    work.mkdir()
    now = {"DEVKIT_RESULTS_NOW": "2026-12-02 05:03:27Z"}
    rc, out = cli(env_a, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack", script=RESULTS_CLI, cwd=work, extra=now)
    assert rc == 0
    rc, out = cli(env_a, "answer", "--at", "2026-12-02 05:03:27Z", "--word", "덕", script=RESULTS_CLI, cwd=work, extra=now)
    assert rc == 0
    rc, out = cli(env_a, "grow", "--copy", str(remote), "--unverified", cwd=work)
    assert rc == 2 and out.splitlines()[-1].startswith("승인되면: doctor.py grow --approved ")
    tok = out.splitlines()[-1].split("--approved ", 1)[1]
    rc, out = cli(env_a, "grow", "--approved", tok, cwd=work)
    assert rc == 0, out
    rc, out = cli(env_a, "grow", cwd=work)
    assert rc == 0 and out.startswith("맞출 것 없음")
    rc, out = cli(env_b, "grow", "--copy", str(remote), "--unverified", cwd=work)
    assert rc == 0 and "내려받았습니다: 2줄" in out
    rc, out = cli(env_b, "look", script=RESULTS_CLI, cwd=work)
    assert rc == 0 and "pstack" in out
    for t in (out, ):
        assert str(home_a) not in t and str(home_b) not in t


# ---------- 0.10.2 리뷰 고침 물결 1 ----------

MSG_CONFIG_TXT = "copy.git의 설정이 꾸러미가 만든 것과 다릅니다 — ~/.devkit-grow/copy.git 만 지우고 doctor.py grow --copy <주소>를 다시"
MSG_SELF_TXT = "사본이 이 저장소 자신으로 보입니다 — ~/.devkit-grow/copy.git 만 지우고 다른 주소로"


def _evil_commondir(w, marker):
    """copy.git의 설정 폴더 사본에 uploadpack을 박고 copy.git/commondir로 거기를 가리킨다(받기에서 marker를 만들려 한다)."""
    cd = grow.copy_dir(w.home)
    evil = w.tmp / "evil-common"
    shutil.copytree(str(cd), str(evil))
    with open(str(evil / "config"), "a", encoding="utf-8") as f:
        f.write("[remote \"origin\"]\n\tuploadpack = touch %s;git-upload-pack\n" % marker)
    (cd / "commondir").write_text(str(evil), encoding="utf-8")


def test_commondir_file_stops_before_any_program_runs(w):
    assert w.first()[0] == 0
    marker = w.tmp / "UPLOADPACK-RAN"
    _evil_commondir(w, marker)
    got = [w.go(), w.go(copy=str(w.remote), unverified=True)]
    assert not marker.exists()
    assert got == [(1, MSG_CONFIG_TXT)] * 2


def test_commondir_env_pin_holds_even_if_place_check_passes(monkeypatch, w):
    assert w.first()[0] == 0
    marker = w.tmp / "UPLOADPACK-RAN"
    _evil_commondir(w, marker)
    monkeypatch.setattr(grow, "place_ok", lambda home: True)
    w.go()
    assert not marker.exists()


def _hook_in_no_hooks(w, marker):
    h = grow.copy_dir(w.home) / "no-hooks" / "reference-transaction"
    h.write_text("#!/bin/sh\ntouch %s\nexit 0\n" % marker, encoding="utf-8")
    os.chmod(str(h), 0o755)


def _no_hooks_symlink(w, marker):
    nh = grow.copy_dir(w.home) / "no-hooks"
    other = w.tmp / "other-hooks"
    other.mkdir()
    shutil.rmtree(str(nh))
    nh.symlink_to(other)


def _config_symlink(w, marker):
    cfg = grow.copy_dir(w.home) / "config"
    real = w.tmp / "config-elsewhere"
    shutil.copyfile(str(cfg), str(real))
    cfg.unlink()
    cfg.symlink_to(real)


@pytest.mark.parametrize("tamper", [_hook_in_no_hooks, _no_hooks_symlink, _config_symlink])
def test_place_shape_checked_before_first_copy_git_call(monkeypatch, w, tamper):
    assert w.first()[0] == 0
    w.seed_lines([L(1)])                                # 받을 것이 있어야 받기에서 ref가 갱신되고 훅이 돈다
    marker = w.tmp / "HOOK-RAN"
    tamper(w, marker)
    calls = []
    real = grow._run

    def watch(args, env, **kw):
        if any(str(a).startswith("--git-dir=") for a in args):
            calls.append(args)
        return real(args, env, **kw)

    monkeypatch.setattr(grow, "_run", watch)
    got = [w.go(), w.go(copy=str(w.remote), unverified=True)]
    assert not marker.exists() and calls == []
    assert got == [(1, MSG_CONFIG_TXT)] * 2


@pytest.mark.parametrize("text, word", [
    ("fatal: unable to access 'https://example.com/team401/notes-2403.git/': Could not resolve host: example.com", "못 닿음"),
    ("fatal: unable to access 'https://example.com/a/b-403.git/': Failed to connect to example.com port 443", "못 닿음"),
    ("fatal: unable to access 'https://example.com/a/b.git/': The requested URL returned error: 403", "자격"),
    ("fatal: unable to access 'https://example.com/a/b.git/': The requested URL returned error: 401", "자격"),
])
def test_classify_status_digits_in_address_are_not_auth(text, word):
    assert grow.classify(text, False) == word


def test_private_check_ignores_home_git_repo_config(w):
    asked = "https://nohost.invalid/zz/demo-app.git"
    sh(w.env, "init", "-q", w.home)
    cfgp = w.home / ".git" / "config"
    cfgp.write_text(cfgp.read_text(encoding="utf-8") + "[url \"%s\"]\n\tinsteadOf = %s\n" % (w.remote, asked), encoding="utf-8")
    # 이 환경은 GIT_ALLOW_PROTOCOL=file이라 https는 막힌다 — 망에 나가지 않는다. 홈의 설정이 읽히면 file 길로 바뀌어 「읽힘」이 된다.
    assert grow.private_check(asked, w.home, w.env) == "그 밖"


def test_run_iso_sets_ceiling_to_tmp_top(monkeypatch, tmp_path):
    calls = []

    def fake(args, **kw):
        calls.append(kw)
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(grow.subprocess, "run", fake)
    top = tmp_path / "tmp-iso-x"
    h = top / "h"
    h.mkdir(parents=True)
    grow._run(["ls-remote", "x"], {"PATH": "/bin", "GIT_CEILING_DIRECTORIES": "/zzz"}, net=True, iso=(h, top / "gitconfig"))
    assert calls[-1]["env"]["GIT_CEILING_DIRECTORIES"] == os.path.realpath(str(top))
    grow._run(["status"], {"PATH": "/bin"})
    assert "GIT_CEILING_DIRECTORIES" not in calls[-1]["env"]


def test_norm_folds_port_www_and_double_slash():
    base = "example.org/zz/demo"
    for a in ("https://example.org/zz/demo.git", "https://example.org:443/zz/demo.git", "https://www.example.org/zz/demo.git",
              "https://example.org//zz//demo.git", "ssh://git@example.org:22/zz/demo.git", "git@www.example.org:zz/demo.git"):
        assert grow.norm(a) == base, a
    assert grow.norm("https://example.org:8443/zz/demo.git") != base
    assert grow.norm("https://wwwx.example.org/zz/demo.git") != base
    assert grow.norm("https://example.org/zz/demo2.git") != base


def test_address_devkit_remote_variants_refused(tmp_path):
    env = genv(tmp_path)
    fake = tmp_path / "fake-devkit"
    sh(env, "init", "-q", fake)
    sh(env, "remote", "add", "origin", "https://example.org/zz/demo-kit.git", cwd=fake)
    for a in ("https://example.org:443/zz/demo-kit.git", "https://www.example.org/zz/demo-kit", "https://example.org//zz//demo-kit.git/",
              "ssh://git@example.org:22/zz/demo-kit.git"):
        assert grow.check_address(a, fake, env) == grow.MSG_FORM_SELF, a


def _self_like_remote(w):
    """devkit 저장소의 객체를 가진 bare 저장소(저장소 밖) — 가지 main이 devkit의 HEAD 커밋이다."""
    head = sh(w.env, "rev-parse", "HEAD", cwd=REPO).stdout.decode().strip()
    other = w.tmp / "self-like.git"
    sh(w.env, "clone", "-q", "--bare", "--shared", str(REPO), other)
    sh(w.env, "--git-dir=" + str(other), "update-ref", "refs/heads/main", head)
    return other


def test_copy_that_holds_devkit_commit_stops_after_fetch(w):
    other = _self_like_remote(w)
    w.write_pc([L(1), L(2)])
    before = w.pc_file().read_bytes()
    rc, text = w.go(copy=str(other), unverified=True)
    assert (rc, text) == (1, MSG_SELF_TXT)
    assert w.pc_file().read_bytes() == before
    assert w.copy_ref() is None                       # 받은 기록을 앞서 받아 둔 커밋으로 올리지 않는다
    assert w.go() == (1, MSG_SELF_TXT)


def test_copy_self_check_skipped_when_devkit_is_not_git(monkeypatch, w):
    other = _self_like_remote(w)
    plain = w.tmp / "plain-devkit"
    plain.mkdir()
    monkeypatch.setattr(grow, "devkit_root", lambda: plain)
    rc, text = w.go(copy=str(other), unverified=True)
    assert rc == 0, text


@pytest.mark.parametrize("addr", [
    "https://example.com/a/b.git?access_token=sekrit99",
    "https://example.com/a/b.git#frag-sekrit99",
    "ssh://user:sekrit99@example.com/a/b.git",
    "git@example.com:a/b.git?x=sekrit99",
    "/tmp/some-bare.git?sekrit99",
    "/tmp/some-bare.git#sekrit99",
])
def test_address_query_fragment_and_ssh_password_refused(tmp_path, addr):
    msg = grow.check_address(addr, tmp_path / "fake-root", genv(tmp_path))
    assert msg == "주소에 자격을 넣지 않습니다"
    assert "sekrit99" not in msg and "example.com" not in msg


def test_address_query_refused_in_run_without_echo(w):
    rc, text = w.go(copy="https://example.com/a/b.git?access_token=sekrit99")
    assert (rc, text) == (1, "주소에 자격을 넣지 않습니다")
    assert not grow.copy_dir(w.home).exists()


def test_address_ssh_user_without_password_passes(tmp_path):
    assert grow.check_address("ssh://git@example.com/a/b.git", tmp_path / "fake-root", genv(tmp_path)) is None
    assert grow.check_address("ssh://git@example.com:2222/a/b.git", tmp_path / "fake-root", genv(tmp_path)) is None


def test_run_scrubs_repo_pointing_env_and_pins_common_dir_for_copy(monkeypatch):
    calls = []

    def fake(args, **kw):
        calls.append(kw["env"])
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(grow.subprocess, "run", fake)
    env = {"PATH": "/bin", "GIT_COMMON_DIR": "/evil", "GIT_OBJECT_DIRECTORY": "/o", "GIT_ALTERNATE_OBJECT_DIRECTORIES": "/a",
           "GIT_NAMESPACE": "ns", "GIT_DEFAULT_HASH": "sha256"}
    grow._run(["status"], env)
    for k in env:
        if k != "PATH":
            assert k not in calls[-1], k
    grow._run(["--git-dir=/h/.devkit-grow/copy.git", "-c", "core.hooksPath=/h/.devkit-grow/copy.git/no-hooks", "fetch"], env, net=True)
    e = calls[-1]
    assert e["GIT_COMMON_DIR"] == "/h/.devkit-grow/copy.git"
    for k in ("GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_DEFAULT_HASH"):
        assert k not in e
    # extra가 덮을 수 없다 — 못 박기는 extra 뒤이고, extra로 걷어 낸 열쇠가 다시 들어오지도 못한다(GIT_INDEX_FILE · 이름 · 시각은 그대로 먹는다)
    grow._run(["--git-dir=/h/c.git", "x"], env, extra={"GIT_AUTHOR_NAME": "devkit", "GIT_COMMON_DIR": "/evil", "GIT_DIR": "/evil",
                                                       "GIT_INDEX_FILE": "/h/c.git/tmp-index"})
    e = calls[-1]
    assert e["GIT_COMMON_DIR"] == "/h/c.git" and e["GIT_AUTHOR_NAME"] == "devkit" and e["GIT_INDEX_FILE"] == "/h/c.git/tmp-index"
    assert "GIT_DIR" not in e
    grow._run(["status"], env, extra={"GIT_COMMON_DIR": "/evil", "GIT_OBJECT_DIRECTORY": "/evil", "GIT_INDEX_FILE": "/idx"})
    e = calls[-1]
    assert "GIT_COMMON_DIR" not in e and "GIT_OBJECT_DIRECTORY" not in e and e["GIT_INDEX_FILE"] == "/idx"


def test_scan_names_adds_git_top_of_project(w):
    top = w.tmp / "demo-shop"
    (top / ".git").mkdir(parents=True)
    (top / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    deep = top / "src" / "deep"
    deep.mkdir(parents=True)
    names, _had = grow.scan_names(w.home, deep, w.cfg)
    assert names == ["fakehome", "deep", "demo-shop"]
    w.write_pc([L(1, reason="demo-shop 에서")])
    w.proj = deep
    rc, text = w.first()
    assert rc == 0 and "걸린 줄 1개" in text and "이름이 들어 있음" in text


# ---------- 0.10.2 리뷰 고침 물결 3 ----------

def _devkit_like(w, name="devkit-like"):
    """작업 폴더가 있는 devkit 꼴 폴더 — w.remote의 지금 모습(커밋 하나)을 복제하되 원격 이름은 지운다(주소 견줌이 아니라 뿌리 확인을 보려고)."""
    d = w.tmp / name
    sh(w.env, "clone", "-q", str(w.remote), d)
    sh(w.env, "remote", "remove", "origin", cwd=d)
    return d


def test_copy_that_holds_devkit_root_commit_stops_when_devkit_clone_is_behind(monkeypatch, w):
    w.seed_lines([L(1)])                                   # c1 — devkit 꼴 폴더가 가진 만큼
    d = _devkit_like(w)
    w.seed_lines([L(1), L(2)])                             # c2 — 사본 쪽만 앞선다
    head = w.remote_head()
    assert sh(w.env, "-C", d, "cat-file", "-e", head + "^{commit}", check=False).returncode != 0   # 뒤처진 복제는 c2를 모른다
    monkeypatch.setattr(grow, "devkit_root", lambda: d)
    w.write_pc([L(7), L(8)])
    before = w.pc_file().read_bytes()
    rc, text = w.go(copy=str(w.remote), unverified=True)
    assert (rc, text) == (1, MSG_SELF_TXT)
    assert "승인되면" not in text
    assert w.remote_head() == head
    assert w.pc_file().read_bytes() == before
    assert w.go() == (1, MSG_SELF_TXT)


def test_copy_with_other_root_passes_the_self_check(monkeypatch, w):
    other = w.tmp / "other-devkit"
    sh(w.env, "init", "-q", "-b", "main", other)
    sh(w.env, "-c", "user.name=zz", "-c", "user.email=zz@example.org", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty",
       "-m", "unrelated", cwd=other)
    w.seed_lines([L(1)])
    monkeypatch.setattr(grow, "devkit_root", lambda: other)
    rc, text = w.go(copy=str(w.remote), unverified=True)
    assert rc == 0, text


def test_copy_root_check_skipped_when_devkit_has_no_roots(monkeypatch, w):
    w.seed_lines([L(1)])
    empty = w.tmp / "empty-devkit"
    sh(w.env, "init", "-q", "-b", "main", empty)           # 커밋이 없는 저장소 — rev-list가 뿌리를 못 읽는다
    monkeypatch.setattr(grow, "devkit_root", lambda: empty)
    rc, text = w.go(copy=str(w.remote), unverified=True)
    assert rc == 0, text


def _hook_remote(w, marker, name="pre-receive"):
    hook = w.remote / "hooks" / name
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\ntouch %s\nexit 1\n" % marker, encoding="utf-8")
    os.chmod(str(hook), 0o755)


def test_upload_to_local_copy_does_not_run_its_receive_hooks(w):
    marker = w.tmp / "RECEIVE-HOOK-RAN"
    _hook_remote(w, marker, "pre-receive")
    _hook_remote(w, marker, "update")
    _hook_remote(w, marker, "post-receive")
    w.write_pc([L(1)])
    rc, text = w.first()
    assert rc == 2
    assert w.go(approved=token_of(text)) == (0, "올렸습니다: 1줄")
    assert not marker.exists()
    assert w.remote_blob() == (L(1) + "\n").encode("utf-8")


def test_upload_to_local_copy_ignores_hooks_path_in_its_config(w):
    marker = w.tmp / "CONFIG-HOOK-RAN"
    other = w.tmp / "elsewhere-hooks"
    other.mkdir()
    hook = other / "pre-receive"
    hook.write_text("#!/bin/sh\ntouch %s\nexit 1\n" % marker, encoding="utf-8")
    os.chmod(str(hook), 0o755)
    sh(w.env, "--git-dir=" + str(w.remote), "config", "core.hooksPath", str(other))
    w.write_pc([L(1)])
    rc, text = w.first()
    assert w.go(approved=token_of(text)) == (0, "올렸습니다: 1줄")
    assert not marker.exists()
    assert w.remote_blob() == (L(1) + "\n").encode("utf-8")


def _push_args_of(monkeypatch, w, url):
    """사본 주소를 url로 두고 올리기만 불러 본다 — push는 막아 인자만 붙들고 나머지 git은 진짜로 돈다."""
    assert w.first()[0] == 0
    sh(w.env, "config", "--file", str(grow.copy_dir(w.home) / "config"), "remote.origin.url", url)
    pushes = []
    real = grow._run

    def watch(args, env, **kw):
        if "push" in args:
            pushes.append(list(args))
            return (0, b"", None)
        return real(args, env, **kw)

    monkeypatch.setattr(grow, "_run", watch)
    assert grow._upload(w.home, w.env, ZERO, b"", [L(1)]) is None
    assert len(pushes) == 1
    return pushes[0]


def test_push_to_local_copy_gets_receive_pack_with_quoted_no_hooks(monkeypatch, w):
    args = _push_args_of(monkeypatch, w, str(w.remote))
    mine = [a for a in args if a.startswith("--receive-pack=")]
    nh = str(grow.copy_dir(w.home) / "no-hooks")
    assert mine == ["--receive-pack=git -c core.hooksPath=%s receive-pack" % shlex.quote(nh)]
    assert args.index(mine[0]) > args.index("push") and args.index(mine[0]) < args.index("origin")


@pytest.mark.parametrize("url", ["https://example.org/zz/demo-app.git", "ssh://git@example.org/zz/demo-app.git", "git@example.org:zz/demo-app.git"])
def test_push_to_network_copy_gets_no_receive_pack(monkeypatch, w, url):
    args = _push_args_of(monkeypatch, w, url)
    assert not any("receive-pack" in a for a in args)


def test_push_quotes_a_no_hooks_path_with_special_chars(monkeypatch, tmp_path):
    odd = tmp_path / "w'y$z"                                # 셸이 읽으면 달라지는 글자(공백은 주소가 거절한다)
    odd.mkdir()
    w = World(odd)
    args = _push_args_of(monkeypatch, w, str(w.remote))
    nh = str(grow.copy_dir(w.home) / "no-hooks")
    assert "--receive-pack=git -c core.hooksPath=%s receive-pack" % shlex.quote(nh) in args
    assert shlex.split(args[args.index("push") + 1][len("--receive-pack="):]) == ["git", "-c", "core.hooksPath=" + nh, "receive-pack"]


def test_norm_drops_name_before_host_of_https_address():
    assert grow.norm("https://someone@example.com/o/devkit.git") == grow.norm("https://example.com/o/devkit")
    assert grow.norm("https://someone@example.com:443/o/devkit.git") == "example.com/o/devkit"
    assert grow.norm("https://SomeOne@www.Example.com/o/devkit.git/") == "example.com/o/devkit"
    assert grow.norm("https://someone@example.com/o/devkit.git") != grow.norm("https://example.com/o/other")


def test_address_equal_to_devkit_origin_with_name_is_refused(tmp_path):
    env = genv(tmp_path)
    fake = tmp_path / "fake-devkit"
    sh(env, "init", "-q", fake)
    sh(env, "remote", "add", "origin", "https://someone@example.org/zz/demo-kit.git", cwd=fake)
    assert grow.check_address("https://example.org/zz/demo-kit.git", fake, env) == grow.MSG_FORM_SELF
    # 주소에 이름이 든 꼴 자체의 거절은 그대로다
    assert grow.check_address("https://someone@example.org/zz/other.git", fake, env) == grow.MSG_FORM_TOKEN


def _objects_link(w, marker):
    cd = grow.copy_dir(w.home)
    other = w.tmp / "other-objects"
    shutil.copytree(str(cd / "objects"), str(other))
    shutil.rmtree(str(cd / "objects"))
    (cd / "objects").symlink_to(other)


def _refs_link(w, marker):
    cd = grow.copy_dir(w.home)
    other = w.tmp / "other-refs"
    shutil.copytree(str(cd / "refs"), str(other))
    shutil.rmtree(str(cd / "refs"))
    (cd / "refs").symlink_to(other)


def _alternates_file(w, marker):
    cd = grow.copy_dir(w.home)
    (cd / "objects" / "info").mkdir(parents=True, exist_ok=True)
    (cd / "objects" / "info" / "alternates").write_text(str(w.tmp / "someone-elses-objects") + "\n", encoding="utf-8")


@pytest.mark.parametrize("tamper", [_objects_link, _refs_link, _alternates_file])
def test_place_objects_refs_links_and_alternates_stop_before_any_copy_git_call(monkeypatch, w, tamper):
    assert w.first()[0] == 0
    w.seed_lines([L(1)])
    tamper(w, None)
    calls = []
    real = grow._run

    def watch(args, env, **kw):
        if any(str(a).startswith("--git-dir=") for a in args):
            calls.append(args)
        return real(args, env, **kw)

    monkeypatch.setattr(grow, "_run", watch)
    got = [w.go(), w.go(copy=str(w.remote), unverified=True)]
    assert calls == []
    assert got == [(1, MSG_CONFIG_TXT)] * 2
    assert grow.place_ok(w.home) is False


def test_fresh_copy_passes_the_place_check(w):
    assert w.first()[0] == 0
    assert grow.place_ok(w.home) is True


def test_held_line_is_shown_without_a_second_list_mark(w):
    held = L(3, reason="demo-app 에서 헤맴")
    w.proj = w.tmp / "demo-app"
    w.write_pc([L(1), held])
    rc, text = w.first()
    lines = text.splitlines()
    assert rc == 2
    assert not any(l.startswith("- - ") for l in lines)
    assert "%s — 이름이 들어 있음" % held in lines
    rc, text = w.go(approved=token_of(text))
    assert not any(l.startswith("- - ") for l in text.splitlines())
    assert "%s — 이름이 들어 있음" % held in text.splitlines()
