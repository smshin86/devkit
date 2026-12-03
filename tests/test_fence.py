"""fence — doctor block add|check|show · doctor fence 시험. 늘 tmp_path 아래의 가짜 홈만 쓴다."""
import ast
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
FENCE = SCRIPTS / "fence.py"
DOCTOR = SCRIPTS / "doctor.py"
BLOCK = SCRIPTS / "block.py"
PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]
L1 = "- 1 | 막음 | examplectl stop-all | 지어낸 까닭 | 2026-01-15"
L3 = "- 3 | 묻기 | examplectl push | 지어낸 까닭 | 2026-01-15"
ADD = dict(group="1", weight="막음", form="examplectl stop-all", why="지어낸 까닭", seen="2026-01-15")
MODS = ("doctor", "conduct", "fence", "block")


@pytest.fixture
def mods(tmp_path, monkeypatch):
    """fence · doctor를 새로 들여오고 sys.path · sys.modules를 되돌린다. 홈은 tmp_path/home."""
    home = tmp_path / "home"
    home.mkdir()
    for k in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(k, str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    saved_path = list(sys.path)
    saved_mods = {k: sys.modules.get(k) for k in MODS}
    try:
        sys.path.insert(0, str(SCRIPTS))
        out = {}
        for name, path in (("doctor", DOCTOR), ("fence", FENCE), ("block", BLOCK)):
            spec = importlib.util.spec_from_file_location("devkit_%s_for_fence_test" % name, str(path))
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            out[name] = m
        out["home"] = home
        yield out
    finally:
        sys.path[:] = saved_path
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def list_file(home):
    return Path(home) / ".devkit-grow" / "block" / "block.md"


def write_list(home, text):
    p = list_file(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return p


def add(F, home, **over):
    kw = dict(ADD)
    kw.update(over)
    return F.block_add(home, kw["group"], kw["weight"], kw["form"], kw["why"], kw["seen"])


class _Stream:
    def __init__(self):
        self.buffer = io.BytesIO()


def run_doctor(monkeypatch, doctor, *argv):
    out = _Stream()
    monkeypatch.setattr(sys, "stdout", out)
    rc = doctor.main(list(argv))
    return rc, out.buffer.getvalue().decode("utf-8")


# ---------- block add ----------

def test_add_appends_only(mods):
    F, home = mods["fence"], mods["home"]
    assert add(F, home)[0] == 0
    first = list_file(home).read_bytes()
    assert first == (L1 + "\n").encode("utf-8")
    assert add(F, home, group="3", weight="묻기", form="examplectl push")[0] == 0
    now = list_file(home).read_bytes()
    assert now.startswith(first) and now == (L1 + "\n" + L3 + "\n").encode("utf-8")


@pytest.mark.skipif(not hasattr(os, "geteuid"), reason="POSIX 권한")
def test_add_creates_place(mods):
    F, home = mods["fence"], mods["home"]
    assert add(F, home)[0] == 0
    assert (home / ".devkit-grow").stat().st_mode & 0o777 == 0o700
    assert (home / ".devkit-grow" / "block").stat().st_mode & 0o777 == 0o700


def test_add_refuses_broken_list(mods):
    F, home = mods["fence"], mods["home"]
    write_list(home, "- 1 | x\n")
    rc, text = add(F, home)
    assert rc == 1 and text == F.MSG_LIST_BROKEN % "1째 줄: 칸이 다섯이 아님"
    assert list_file(home).read_bytes() == b"- 1 | x\n"


def test_add_duplicate_is_noop(mods):
    F, home = mods["fence"], mods["home"]
    assert add(F, home)[0] == 0
    before = list_file(home).read_bytes()
    rc, text = add(F, home, why="다른 까닭", seen="2026-02-01")
    assert rc == 0 and text == F.MSG_SAME % L1
    assert list_file(home).read_bytes() == before


def test_add_after_no_newline_end(mods):
    F, home = mods["fence"], mods["home"]
    old = "- 2 | 막음 | foo bar | r | 2026-01-15"
    write_list(home, old)
    assert add(F, home)[0] == 0
    assert list_file(home).read_bytes() == (old + "\n" + L1 + "\n").encode("utf-8")


BAD_ADDS = [dict(group="1", weight="묻기"), dict(why="a|b"), dict(why="a\nb"), dict(seen="2026-02-30"),
            dict(form="a b c d e f g h i"), dict(form="")]


@pytest.mark.parametrize("over", BAD_ADDS, ids=["group1_ask", "pipe", "newline", "bad_date", "nine_words", "empty_form"])
def test_add_rejects_bad(mods, over):
    F, home = mods["fence"], mods["home"]
    rc, text = add(F, home, **over)
    assert rc == 1 and text.startswith("적지 않았습니다 — ")
    assert not list_file(home).exists() and not (home / ".devkit-grow").exists()


WIDE = [("ls", "ls"), ("*", "ls"), ("git", "git status"), ("* status", "git status"), ("python3", "python3 doctor.py block check"),
        ("claude", "claude plugin disable devkit"), ("cd", "cd /tmp")]


@pytest.mark.parametrize("weight", ["막음", "묻기"])
@pytest.mark.parametrize("form,first", WIDE)
def test_add_rejects_too_wide(mods, form, first, weight):
    F, home = mods["fence"], mods["home"]
    rc, text = add(F, home, group="3", weight=weight, form=form)
    assert (rc, text) == (1, F.MSG_TOO_WIDE % first)
    assert not list_file(home).exists()


@pytest.mark.parametrize("form", ["examplectl stop-all", "* --approved"])
def test_add_accepts_narrow(mods, form):
    F, home = mods["fence"], mods["home"]
    assert add(F, home, form=form)[0] == 0


def test_add_normalizes_first_word(mods):
    F, home = mods["fence"], mods["home"]
    assert add(F, home, form="/opt/x/examplectl.exe stop-all")[0] == 0
    assert list_file(home).read_text(encoding="utf-8") == L1 + "\n"


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root는 권한을 안 따진다")
def test_add_write_fail_shows_command(mods):
    F, home = mods["fence"], mods["home"]
    block_dir = home / ".devkit-grow" / "block"
    block_dir.mkdir(parents=True)
    os.chmod(str(block_dir), 0o500)
    try:
        rc, text = add(F, home, form="examplectl push", why="지어낸 '까닭'")
    finally:
        os.chmod(str(block_dir), 0o700)
    first, second = text.split("\n")
    assert rc == 1 and first == F.MSG_WRITE
    assert "doctor.py block add" in second and str(home) not in text
    argv = shlex.split(second)
    assert argv[argv.index("--form") + 1] == "examplectl push" and argv[argv.index("--why") + 1] == "지어낸 '까닭'"
    assert argv[argv.index("--group") + 1] == "1" and argv[argv.index("--seen") + 1] == "2026-01-15"
    assert not list_file(home).exists()


def test_sh_path(mods):
    F, home = mods["fence"], mods["home"]
    assert F.sh_path(home, home) == "~"
    assert F.sh_path(home / "a b" / "c", home) == "~/'a b/c'"
    assert F.sh_path(home / "plain" / "x", home) == "~/plain/x"
    outside = "/opt/x y/z"
    assert F.sh_path(outside, home) == shlex.quote(outside)
    for p in (home, home / "a b" / "c", outside):
        assert "'~" not in F.sh_path(p, home)


def test_added_line_read_by_hook(mods):
    F, home = mods["fence"], mods["home"]
    assert add(F, home)[0] == 0
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "examplectl stop-all"},
               "permission_mode": "default", "cwd": str(home)}
    r = subprocess.run([sys.executable, "-I", "-S", str(BLOCK)], input=json.dumps(payload).encode("utf-8"), cwd=str(home),
                       env={"PATH": os.environ.get("PATH", ""), "HOME": str(home)}, capture_output=True, timeout=30)
    assert r.returncode == 0 and json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


# ---------- block check · show ----------

def test_check_and_show(mods):
    F, home = mods["fence"], mods["home"]
    assert F.block_check(home) == (0, F.MSG_NO_LIST) == (0, "막을 목록 없음 — 내장 줄 4만 돈다")
    assert F.block_show(home) == (0, "막을 목록: 줄 0 (막음 0 · 묻기 0) · 묶음 1:0 2:0 3:0 4:0 5:0 · 내장 줄 4(늘 묻기)")
    write_list(home, "# 주석\n" + L1 + "\n\n" + L3 + "\n")
    assert F.block_check(home) == (0, "막을 목록: 깨진 줄 없음 — 줄 2")
    assert F.block_show(home) == (0, "막을 목록: 줄 2 (막음 1 · 묻기 1) · 묶음 1:1 2:0 3:1 4:0 5:0 · 내장 줄 4(늘 묻기)")
    write_list(home, L1 + "\n- 2 | x\n")
    broken = "막을 목록이 깨졌습니다: 2째 줄: 칸이 다섯이 아님 — 고장이면 모든 셸 명령이 막힌다. 사용자가 제 터미널에서 ~/.devkit-grow/block/block.md 를 고친다"
    assert F.block_check(home) == (1, broken) and F.block_show(home) == (1, broken)


TWELVE = [("1", "막음", "examplectl stop-all", "r", "2026-01-15"), ("2", "묻기", "examplectl push", "r", "2026-01-15"),
          ("3", "막음", "a b c d e f g h", "r", "2026-01-15"), ("3", "막음", "a b c d e f g h i", "r", "2026-01-15"),
          ("4", "막음", "examplectl", "r" * 200, "2026-01-15"), ("4", "막음", "examplectl", "r" * 201, "2026-01-15"),
          ("5", "묻기", "examplectl push", "r", "2026-13-01"), ("6", "막음", "examplectl", "r", "2026-01-15"),
          ("1", "묻기", "examplectl", "r", "2026-01-15"), ("2", "끄기", "examplectl", "r", "2026-01-15"),
          ("2", "막음", "/opt/x/examplectl.exe go", "r", "2026-01-15"), ("2", "막음", "examplectl go*", "r", "20260115")]


@pytest.mark.parametrize("fields", TWELVE)
def test_fence_uses_block_rules(mods, fields):
    F, B, home = mods["fence"], mods["block"], mods["home"]
    assert "def parse_line" not in FENCE.read_text(encoding="utf-8")
    line, _why = B.parse_line("- %s | %s | %s | %s | %s" % fields)
    rc, text = F.block_add(home, *fields)
    assert (rc == 0) == (line is not None), text
    if rc == 0:
        assert list_file(home).read_text(encoding="utf-8").count("\n") == 1


# ---------- doctor 넘겨주기 ----------

def test_doctor_block_dispatch(mods, monkeypatch):
    D, F, home = mods["doctor"], mods["fence"], mods["home"]
    rc, text = run_doctor(monkeypatch, D, "block", "add", "--group", "1", "--weight", "막음", "--form", "examplectl stop-all",
                          "--why", "지어낸 까닭", "--seen", "2026-01-15")
    assert (rc, text) == (0, F.MSG_ADDED % L1 + "\n")
    assert list_file(home).read_text(encoding="utf-8") == L1 + "\n"
    assert run_doctor(monkeypatch, D, "block", "check") == (0, "막을 목록: 깨진 줄 없음 — 줄 1\n")
    assert run_doctor(monkeypatch, D, "block", "show")[1].startswith("막을 목록: 줄 1 (막음 1 · 묻기 0)")
    assert run_doctor(monkeypatch, D, "block", "bogus") == (1, D.USAGE + "\n")
    assert run_doctor(monkeypatch, D, "block") == (1, D.USAGE + "\n")
    assert run_doctor(monkeypatch, D, "block", "check", "--group", "1") == (1, D.USAGE + "\n")


FIVE = ["--group", "1", "--weight", "막음", "--form", "examplectl stop-all", "--why", "r", "--seen", "2026-01-15"]


@pytest.mark.parametrize("skip", [0, 2, 4, 6, 8])
def test_doctor_block_add_needs_all_five(mods, monkeypatch, skip):
    D, home = mods["doctor"], mods["home"]
    argv = FIVE[:skip] + FIVE[skip + 2:]
    assert run_doctor(monkeypatch, D, "block", "add", *argv) == (1, D.USAGE + "\n")
    assert not list_file(home).exists()


def _doctor_imports(name):
    tree = ast.parse(DOCTOR.read_text(encoding="utf-8"))
    found = []

    def walk(node, fn):
        for child in ast.iter_child_nodes(node):
            cur = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(child, ast.Import) and any(a.name == name for a in child.names):
                found.append(fn)
            if isinstance(child, ast.ImportFrom) and (child.module or "") == name:
                found.append(fn)
            walk(child, cur)

    walk(tree, None)
    return found


def test_doctor_fence_lazy_import():
    assert sorted(_doctor_imports("fence"), key=str) == ["_block_main"]


def test_doctor_usage_has_block():
    src = DOCTOR.read_text(encoding="utf-8")
    assert "| block add --group <1–5> --weight <막음|묻기> --form <꼴> --why <까닭> --seen <YYYY-MM-DD> | block check|show " in src


def test_fence_py38_stdlib():
    src = FENCE.read_text(encoding="utf-8")
    tree = ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert re.search(pat, src, re.M) is None, pat
    allowed = {"os", "sys", "re", "json", "hashlib", "datetime", "shutil", "subprocess", "shlex", "pathlib", "conduct", "block", "pwd"}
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
            assert not names & {"conduct", "block", "pwd"}
    assert "dont_write_bytecode = True" in src
    raw = FENCE.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n") and not raw.endswith(b"\n\n")
