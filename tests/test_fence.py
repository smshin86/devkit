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
    assert sorted(_doctor_imports("fence"), key=str) == ["_allow_main", "_allowed_main", "_block_main", "_fence_main"]


def test_doctor_usage_has_block():
    src = DOCTOR.read_text(encoding="utf-8")
    assert "| block add --group <1–5> --weight <막음|묻기> --form <꼴> --why <까닭> --seen <YYYY-MM-DD> | block check|show " in src


def test_fence_py38_stdlib():
    src = FENCE.read_text(encoding="utf-8")
    tree = ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert re.search(pat, src, re.M) is None, pat
    allowed = {"os", "sys", "re", "json", "hashlib", "datetime", "shutil", "subprocess", "shlex", "pathlib", "conduct", "block", "pwd", "fnmatch", "errno"}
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


# ---------- fence (겹 점검 · 탐침 · 적기) ----------

NOT_ROOT = pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root는 권한을 안 따진다")
CAND = ["Bash(examplectl stop-all *)", "Bash(examplectl * stop-all *)", "Bash(examplectl * stop-all)"]
FAKE = dict(version=lambda: (2, 1, 314), which=lambda n: "/fake/" + n, platform="linux", ignored=lambda p: True)
YES, NO = "예", "아니오"


def go(mods, project=None, **over):
    F, home = mods["fence"], mods["home"]
    project = Path(project) if project else home / "proj"
    project.mkdir(parents=True, exist_ok=True)
    kw = dict(FAKE)
    kw.update(account_home=lambda: str(home), env={"PATH": ""})
    kw.update(over)
    return F.run(str(home), home / ".claude", project, **kw)


def put(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def good_user(F):
    return {"sandbox": {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
                        "filesystem": {"allowWrite": [F.RESULTS], "denyRead": list(F.CRED_PATHS)}},
            "permissions": {"deny": list(F.READ_DENY + F.EDIT_DENY) + CAND, "ask": list(F.ASK_RULES),
                            "blockWritesOutsideWorkingDirectories": True}}


def setup_good(mods, mutate=None):
    """다 갖춘 자리: 사용자 설정 · 목록 한 줄 · results 폴더. mutate(dict)로 사용자 설정을 바꾼다."""
    F, home = mods["fence"], mods["home"]
    d = good_user(F)
    if mutate:
        mutate(d)
    put(home / ".claude" / "settings.json", d)
    write_list(home, L1 + "\n")
    (home / ".devkit-grow" / "results").mkdir(parents=True, exist_ok=True)
    return home / "proj"


def rows_of(text):
    out = {}
    for ln in text.splitlines():
        if ln.startswith("- ") and ": " in ln:
            t, _, rest = ln[2:].partition(": ")
            out[t] = rest
    return out


def token_of(text):
    m = re.search(r"--approved (\w+)", text)
    return m.group(1) if m else None


def local_path(home):
    return Path(home) / "proj" / ".claude" / "settings.local.json"


def _drop(d, *path):
    for k in path[:-1]:
        d = d[k]
    d.pop(path[-1], None)


def test_row_titles(mods):
    F = mods["fence"]
    assert F.ROWS[0] == "PATH의 claude 판"
    assert len(F.ROWS) == 8


ROW_CASES = [
    (0, True, None, {}),
    (0, False, None, dict(version=lambda: None)),
    (0, False, None, dict(version=lambda: (2, 1, 300))),
    (1, True, None, {}),
    (1, True, None, dict(platform="darwin", which=lambda n: None)),
    (1, False, None, dict(which=lambda n: None if n == "socat" else "/fake/" + n)),
    (1, False, None, dict(platform="win32")),
    (2, True, None, {}),
    (2, False, lambda d: _drop(d, "sandbox", "enabled"), {}),
    (3, True, None, {}),
    (3, False, lambda d: d["sandbox"]["filesystem"].update(allowWrite=[]), {}),
    (4, True, None, {}),
    (4, False, lambda d: d["sandbox"].update(excludedCommands=["examplectl *"]), {}),
    (5, True, None, {}),
    (5, False, lambda d: d["permissions"]["deny"].remove("Read(**/.env)"), {}),
    (5, False, lambda d: d["permissions"].update(blockWritesOutsideWorkingDirectories=False), {}),
    (5, False, lambda d: d["permissions"]["ask"].clear(), {}),
    (6, True, None, {}),
    (7, False, None, {}),
    (7, False, None, dict(probe_on=True)),
]


@pytest.mark.parametrize("idx,yes,mutate,over", ROW_CASES, ids=["c%d" % i for i in range(len(ROW_CASES))])
def test_rows_each(mods, idx, yes, mutate, over):
    F = mods["fence"]
    setup_good(mods, mutate)
    rc, text = go(mods, **over)
    got = rows_of(text)[F.ROWS[idx]]
    assert got.startswith(YES if yes else NO), (idx, got)
    if idx == 6:
        assert yes
    if idx == 7:
        assert not yes


def test_row6_and_row7_no_variants(mods):
    F = mods["fence"]
    setup_good(mods)
    (mods["home"] / ".devkit-grow" / "block" / "block.md").unlink()
    got = rows_of(go(mods)[1])
    assert got[F.ROWS[6]].startswith(NO) and "내장 줄만으로는 다섯 묶음을 덮지 못한다" in got[F.ROWS[6]]


@NOT_ROOT
def test_verdict_yes_only_with_probe(mods):
    F, home = mods["fence"], mods["home"]
    setup_good(mods)
    block = home / ".devkit-grow" / "block"
    rc0, text0 = go(mods)
    assert rc0 == 1 and F.VERDICT_NO % 1 in text0
    for t in ("관리자 강제 샌드박스", "--bare", "--settings", "seccomp"):
        assert t in text0
    assert F.NOT_SEEN in text0
    os.chmod(str(block), 0o500)
    os.chmod(str(home), 0o500)
    try:
        rc, text = go(mods, probe_on=True)
    finally:
        os.chmod(str(home), 0o700)
        os.chmod(str(block), 0o700)
    assert rc == 0 and F.VERDICT_YES in text and F.NOT_SEEN in text
    assert rows_of(text)[F.ROWS[7]].startswith(YES)


def test_version_low_or_unread(mods):
    F = mods["fence"]
    setup_good(mods)
    t = rows_of(go(mods, version=lambda: (2, 1, 300))[1])[F.ROWS[0]]
    assert t.startswith(NO) and "2.1.300 — 2.1.314 이상이 필요" in t
    assert "판을 읽지 못함" in rows_of(go(mods, version=lambda: None)[1])[F.ROWS[0]]
    assert rows_of(go(mods)[1])[F.ROWS[0]] == "예 (2.1.314)"


def test_version_below_onfailure(mods):
    F = mods["fence"]
    setup_good(mods)
    assert "고장이면 통과하는 판" in rows_of(go(mods, version=lambda: (2, 1, 290))[1])[F.ROWS[0]]
    assert "고장이면 통과하는 판" not in rows_of(go(mods, version=lambda: (2, 1, 300))[1])[F.ROWS[0]]


@pytest.mark.parametrize("name", ["enabled", "failIfUnavailable", "allowUnsandboxedCommands"])
def test_row3_needs_all_three(mods, name):
    F = mods["fence"]
    setup_good(mods, lambda d: _drop(d, "sandbox", name))
    t = rows_of(go(mods)[1])[F.ROWS[2]]
    assert t.startswith(NO) and name in t


@pytest.mark.parametrize("net", [{"allowUnixSockets": ["/x.sock"]}, {"allowAllUnixSockets": True}])
def test_unix_sockets_row3_no(mods, net):
    F = mods["fence"]
    setup_good(mods, lambda d: d["sandbox"].update(network=net))
    t = rows_of(go(mods)[1])[F.ROWS[2]]
    assert t.startswith(NO) and "유닉스 소켓이 열려 있다" in t


@pytest.mark.parametrize("net", [{"allowUnixSockets": []}, {"allowAllUnixSockets": False}])
def test_unix_sockets_closed_row3_yes(mods, net):
    F = mods["fence"]
    setup_good(mods, lambda d: d["sandbox"].update(network=net))
    assert rows_of(go(mods)[1])[F.ROWS[2]].startswith(YES)


def test_filesystem_disabled_row3_no(mods):
    F = mods["fence"]
    setup_good(mods, lambda d: d["sandbox"]["filesystem"].update(disabled=True))
    t = rows_of(go(mods)[1])[F.ROWS[2]]
    assert t.startswith(NO) and "filesystem.disabled가 켜져 있다" in t


def test_no_programs_no_failifunavailable(mods):
    F = mods["fence"]
    setup_good(mods, lambda d: _drop(d, "sandbox", "failIfUnavailable"))
    rc, text = go(mods, seen_blocked=True, which=lambda n: None if n == "socat" else "/fake/" + n)
    assert "failIfUnavailable = true" not in text
    assert "sudo apt-get install bubblewrap socat" in rows_of(text)[F.ROWS[1]]


def test_windows_no_failifunavailable(mods):
    F = mods["fence"]
    setup_good(mods, lambda d: _drop(d, "sandbox", "failIfUnavailable"))
    rc, text = go(mods, seen_blocked=True, platform="win32")
    assert "failIfUnavailable = true" not in text
    assert "Windows" in rows_of(text)[F.ROWS[1]]


def test_failifunavailable_two_steps(mods, monkeypatch):
    F, home = mods["fence"], mods["home"]
    # 이 자리에는 사용자 설정이 없다 — 다 빠져 있다
    rc, t1 = go(mods)
    assert rc == 2 and F.MSG_FAIL_LATER in t1
    assert "failIfUnavailable = true" not in t1 and "--seen-blocked" not in t1
    T1 = token_of(t1)
    monkeypatch.setattr(F, "probe", lambda h, a=None: ("blocked", F.PROBE_BLOCKED))
    rc, t2 = go(mods, probe_on=True)
    assert "sandbox.failIfUnavailable = true" in t2 and F.MSG_FAIL_LATER not in t2
    assert re.search(r"승인되면: .*--approved \w+ --seen-blocked --project ", t2)
    T = token_of(t2)
    assert T != T1
    assert go(mods, approved=T)[0] == 1                       # 인자 없는 표는 다르다
    assert go(mods, approved=T1, seen_blocked=True)[0] == 1   # 첫 표에 인자만 붙여도 다르다
    rc, text = go(mods, approved=T, seen_blocked=True)
    assert rc == 0 and text.startswith("적었습니다: ")
    assert json.loads(local_path(home).read_text(encoding="utf-8"))["sandbox"]["failIfUnavailable"] is True


@NOT_ROOT
def test_failifunavailable_write_fail_command(mods, monkeypatch):
    F, home = mods["fence"], mods["home"]
    monkeypatch.setattr(F, "probe", lambda h, a=None: ("blocked", F.PROBE_BLOCKED))
    T = token_of(go(mods, probe_on=True)[1])
    claude = home / "proj" / ".claude"
    claude.mkdir(parents=True)
    os.chmod(str(claude), 0o500)
    try:
        rc, text = go(mods, approved=T, seen_blocked=True)
    finally:
        os.chmod(str(claude), 0o700)
    assert rc == 1 and text.startswith(F.MSG_WRITE) and "--seen-blocked" in text
    assert not local_path(home).exists()
    cmd = text.split("\n", 1)[1]
    out = subprocess.run(["sh", "-c", 'set -- %s; printf "%%s\\n" "$@"' % cmd.replace("python3 ", "", 1)],
                         env={"HOME": str(home), "PATH": os.environ.get("PATH", "")}, stdout=subprocess.PIPE).stdout.decode("utf-8").splitlines()
    assert out[out.index("--project") + 1] == str(home / "proj")
    assert out[out.index("--approved") + 1] == T


def test_layers_merge(mods):
    F, home = mods["fence"], mods["home"]
    proj = home / "proj"
    put(home / ".claude" / "settings.json", {"permissions": {"deny": ["a", "x"], "blockWritesOutsideWorkingDirectories": True},
                                              "sandbox": {"enabled": True, "allowUnsandboxedCommands": False}})
    put(proj / ".claude" / "settings.json", {"permissions": {"ask": ["b"], "deny": ["x"]}, "sandbox": {"enabled": True}})
    put(proj / ".claude" / "settings.local.json", {"sandbox": {"enabled": False, "allowUnsandboxedCommands": True}})
    m = F.merged(F.layers(home / ".claude", proj))
    assert m["lists"]["permissions.deny"] == ["a", "x"] and m["lists"]["permissions.ask"] == ["b"]
    assert m["scalar"]["sandbox.enabled"] is False
    assert m["scalar"]["sandbox.allowUnsandboxedCommands"] is False
    assert m["scalar"]["permissions.blockWritesOutsideWorkingDirectories"] is True
    put(proj / ".claude" / "settings.local.json", {"permissions": {"blockWritesOutsideWorkingDirectories": False}})
    m = F.merged(F.layers(home / ".claude", proj))
    assert m["scalar"]["permissions.blockWritesOutsideWorkingDirectories"] is False


def test_approved_nothing_to_add(mods):
    setup_good(mods)
    assert go(mods, approved="x") == (0, "더할 것 없음")


def test_fail_later_not_repeated(mods):
    F, home = mods["fence"], mods["home"]
    rc, text = go(mods, probe_on=True, account_home=lambda: "/elsewhere")
    assert F.MSG_FAIL_LATER not in text and F.PROBE_OTHER_HOME in text
    put(local_path(home), {"sandbox": {"failIfUnavailable": False}})
    rc, text = go(mods)
    assert F.MSG_FAIL_LATER not in text
    assert "(알림) .claude/settings.local.json에 이미 다른 값이 있어 두었습니다: sandbox.failIfUnavailable" in text


COVER_NO = [("sandbox", "~/.devkit-grow"), ("sandbox", "~/.devkit-grow/"), ("sandbox", "~"), ("sandbox", "~/"),
            ("sandbox", "~/.devkit-grow/*"), ("sandbox", "~/.devkit-grow/block/block.md"), ("sandbox", "HOME/.devkit-grow")]


@pytest.mark.parametrize("kind,entry", COVER_NO)
def test_allowwrite_covering(mods, kind, entry):
    F, home = mods["fence"], mods["home"]
    entry = entry.replace("HOME", str(home))
    setup_good(mods, lambda d: d["sandbox"]["filesystem"]["allowWrite"].append(entry))
    t = rows_of(go(mods)[1])[F.ROWS[3]]
    assert t.startswith(NO) and "막을 목록 자리를 덮는 항목" in t
    assert str(home) not in t


def test_allowwrite_results_only_yes(mods):
    F = mods["fence"]
    setup_good(mods)
    assert rows_of(go(mods)[1])[F.ROWS[3]].startswith(YES)


def _other_cases(home):
    h = str(home)
    return [
        ("additionalDirectories", ["~/.devkit-grow"], False),
        ("allow", ["Edit(~/.devkit-grow/**)"], False),
        ("allow", ["Write(/" + h + "/.devkit-grow/block/x)"], False),
        ("allow", ["Edit(/../.devkit-grow/**)"], False),
        ("allow", ["Edit(./src/**)"], True),
        ("allow", ["Read(~/.devkit-grow/**)"], True),
    ]


@pytest.mark.parametrize("n", range(6))
def test_other_covering(mods, n):
    F, home = mods["fence"], mods["home"]
    key, vals, yes = _other_cases(home)[n]

    def mut(d):
        if key == "additionalDirectories":
            d["permissions"]["additionalDirectories"] = vals
        else:
            d["permissions"]["allow"] = vals
    setup_good(mods, mut)
    assert rows_of(go(mods)[1])[F.ROWS[3]].startswith(YES if yes else NO)


@pytest.mark.parametrize("where", ["home", "grow"])
def test_project_covers_block_row4_no(mods, where):
    F, home = mods["fence"], mods["home"]
    setup_good(mods)
    proj = home if where == "home" else home / ".devkit-grow"
    t = rows_of(go(mods, project=proj)[1])[F.ROWS[3]]
    assert t.startswith(NO) and "작업 폴더가 막을 목록 자리를 품는다" in t


def test_results_folder_missing(mods):
    F, home = mods["fence"], mods["home"]
    setup_good(mods)
    (home / ".devkit-grow" / "results").rmdir()
    t = rows_of(go(mods)[1])[F.ROWS[3]]
    assert t.startswith(NO) and "mkdir -p ~/.devkit-grow/results" in t


def test_excluded_group1(mods):
    F = mods["fence"]
    setup_good(mods, lambda d: d["sandbox"].update(excludedCommands=["examplectl *"]))
    t = rows_of(go(mods)[1])[F.ROWS[4]]
    assert t.startswith(NO) and "예외 목록에 든 묶음 1 프로그램: examplectl" in t


@pytest.mark.parametrize("form,want", [
    ("examplectl", ["Bash(examplectl *)"]),
    ("examplectl stop-all", CAND),
    ("examplectl stop-all now", ["Bash(examplectl stop-all now *)", "Bash(examplectl * stop-all now *)", "Bash(examplectl * stop-all now)"]),
    ("* stop-all", None),
    ("examplectl st?p", None),
])
def test_group1_candidates(mods, form, want):
    assert mods["fence"].candidates(tuple(form.split())) == want


@pytest.mark.parametrize("ignored", [True, None, False])
def test_candidates_need_ignored_file(mods, ignored):
    F = mods["fence"]
    write_list(mods["home"], L1 + "\n")
    rc, text = go(mods, ignored=lambda p: ignored)
    if ignored is False:
        assert F.MSG_NOT_IGNORED in text
        assert "Bash(examplectl stop-all *)" not in text
        assert "후보를 적지 않음" in rows_of(text)[F.ROWS[5]]
    else:
        assert F.MSG_NOT_IGNORED not in text
        for c in CAND:
            assert 'permissions.deny += "%s"' % c in text


def test_unbuildable_candidate_line_noted(mods):
    F = mods["fence"]
    write_list(mods["home"], "- 1 | 막음 | * --approved | 지어낸 까닭 | 2026-01-15\n")
    t = rows_of(go(mods)[1])[F.ROWS[5]]
    assert t.startswith(NO) and "후보를 만들지 못한 줄 1" in t


def test_row7_needs_user_line(mods):
    F, home = mods["fence"], mods["home"]
    setup_good(mods)
    for body in (None, "# 주석만\n"):
        if body is None:
            list_file(home).unlink()
        else:
            write_list(home, body)
        t = rows_of(go(mods)[1])[F.ROWS[6]]
        assert t.startswith(NO) and "내장 줄만으로는 다섯 묶음을 덮지 못한다" in t
    setup_good(mods, lambda d: d.update(disableAllHooks=True))
    t = rows_of(go(mods)[1])[F.ROWS[6]]
    assert t.startswith(NO) and "disableAllHooks가 켜져" in t


def test_row7_broken_list(mods):
    F, home = mods["fence"], mods["home"]
    setup_good(mods)
    write_list(home, "- 1 | 쓰레기\n")
    t = rows_of(go(mods)[1])[F.ROWS[6]]
    assert t.startswith(NO) and "깨짐:" in t


def test_read_deny_env_exact(mods):
    F = mods["fence"]
    assert len(F.READ_DENY) == 6 and F.READ_DENY[-1] == "Read(**/.env)"


def test_covers_glob_cut_mid_word(mods, tmp_path):
    """글롭이 낱말 가운데서 잘리는 항목은 그 낱말을 떼어 더 넓게 본다(= 덮음)."""
    home, project = str(mods["home"]), str(tmp_path / "proj")
    target = home + "/.devkit-grow/block"
    covers = mods["fence"].covers
    assert covers("~/.devkit-gr*", "sandbox", home, project, target) is True
    assert covers("~/.devkit-grow/results", "sandbox", home, project, target) is False
    assert covers("~/other*", "sandbox", home, project, target) is True    # 낱말을 떼면 홈 전체 — 지금 코드가 내는 값을 못 박는다


def test_screen_has_no_home_path(mods, tmp_path):
    home = mods["home"]
    put(home / "proj" / ".claude" / "settings.json", b"{bad")
    rc, text = go(mods)
    assert str(home) not in text and str(tmp_path) not in text
    assert text.startswith("겹 점검 — ~/proj\n")
    assert "읽지 못한 설정 파일: ~/proj/.claude/settings.json" in rows_of(text)["샌드박스 설정"]
    assert rc == 2 and re.search(r"승인되면: doctor\.py fence --approved \w+ --project ~/proj\n?$", text)


def test_screen_layout(mods):
    F = mods["fence"]
    rc, text = go(mods)
    lines = text.split("\n")
    assert lines[0] == "겹 점검 — ~/proj"
    assert [ln.split(": ")[0] for ln in lines[1:9]] == ["- " + t for t in F.ROWS]
    assert lines[9].startswith("지켜보지 않고 돌려도 되는 자리인가: 아니오 — 빠진 것 ")
    assert lines[10] == F.NOT_SEEN
    assert "적을 것(.claude/settings.local.json에 더하기만):" in lines
    assert "  1. sandbox.enabled = true" in lines
    assert 'permissions.deny += "Read(~/.ssh/**)"' in text


def _fresh_token(mods, **over):
    rc, text = go(mods, **over)
    assert rc == 2
    return token_of(text)


def test_approved_writes_local_only(mods):
    F, home = mods["fence"], mods["home"]
    user = put(home / ".claude" / "settings.json", {"theme": "x"})
    proj = put(home / "proj" / ".claude" / "settings.json", {"permissions": {"deny": ["Mine"]}})
    ub, pb = user.read_bytes(), proj.read_bytes()
    T = _fresh_token(mods)
    rc, text = go(mods, approved=T)
    assert rc == 0 and text == "적었습니다: %d개 — .claude/settings.local.json\n" % 20 + F.APPLY_NOTE
    assert user.read_bytes() == ub and proj.read_bytes() == pb
    d = json.loads(local_path(home).read_text(encoding="utf-8"))
    assert d["sandbox"]["enabled"] is True and d["sandbox"]["allowUnsandboxedCommands"] is False
    assert d["sandbox"]["filesystem"]["allowWrite"] == [F.RESULTS]
    assert d["sandbox"]["filesystem"]["denyRead"] == list(F.CRED_PATHS)
    assert d["permissions"]["deny"] == list(F.READ_DENY + F.EDIT_DENY)
    assert d["permissions"]["ask"] == list(F.ASK_RULES)
    assert d["permissions"]["blockWritesOutsideWorkingDirectories"] is True


def test_approved_token_mismatch(mods):
    home = mods["home"]
    _fresh_token(mods)
    rc, text = go(mods, approved="0123456789abcdef")
    assert rc == 1 and "보인 표와 지금 빠진 것이 다릅니다" in text
    assert not local_path(home).exists()


def test_token_ignores_probe(mods, monkeypatch):
    F = mods["fence"]
    a = token_of(go(mods)[1])
    monkeypatch.setattr(F, "probe", lambda h, x=None: ("open", F.PROBE_OPEN))
    assert token_of(go(mods, probe_on=True)[1]) == a


def test_approved_only_subset(mods):
    home = mods["home"]
    T = _fresh_token(mods)
    rc, text = go(mods, approved=T, only="1,3")
    assert rc == 0 and text.startswith("적었습니다: 2개")
    d = json.loads(local_path(home).read_text(encoding="utf-8"))
    assert d == {"sandbox": {"enabled": True, "filesystem": {"allowWrite": ["~/.devkit-grow/results"]}}}


@pytest.mark.parametrize("only", ["0", "99", "1,1", "a", "", "1,,2", " 1"])
def test_approved_only_bad(mods, only):
    home = mods["home"]
    T = _fresh_token(mods)
    assert go(mods, approved=T, only=only) == (1, None)
    assert not local_path(home).exists()


BAD_LOCAL = [b"{bad", b"\xef\xbb\xbf{}", b"[]", b'{"permissions": 3}', b'{"permissions": {"deny": "x"}}',
             b'{"sandbox": {"filesystem": 1}}', b'{"sandbox": []}']


@pytest.mark.parametrize("raw", BAD_LOCAL, ids=["json", "bom", "list", "perm3", "denystr", "fs1", "sandboxlist"])
def test_approved_bad_json_untouched(mods, raw):
    home = mods["home"]
    p = put(local_path(home), raw)
    rc, text = go(mods)
    T = token_of(text)
    rc, text = go(mods, approved=T)
    assert rc == 1 and "손대지 않았습니다: .claude/settings.local.json" in text
    assert p.read_bytes() == raw
    assert [x.name for x in p.parent.iterdir()] == ["settings.local.json"]


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="심볼릭 링크 없음")
def test_approved_symlink_untouched(mods):
    F, home = mods["fence"], mods["home"]
    other = put(home / "other.json", b'{"x": 1}\n')
    lp = local_path(home)
    lp.parent.mkdir(parents=True)
    try:
        os.symlink(str(other), str(lp))
    except OSError:
        pytest.skip("링크를 만들 수 없음")
    T = token_of(go(mods)[1])
    assert go(mods, approved=T) == (1, F.MSG_LINK)
    assert other.read_bytes() == b'{"x": 1}\n' and os.path.islink(str(lp))


@pytest.mark.skipif(not hasattr(os, "chmod") or os.name == "nt", reason="POSIX 권한")
def test_approved_keeps_mode(mods):
    home = mods["home"]
    p = put(local_path(home), {"a": 1})
    os.chmod(str(p), 0o640)
    T = token_of(go(mods)[1])
    assert go(mods, approved=T)[0] == 0
    assert (p.stat().st_mode & 0o777) == 0o640


def test_approved_changed_between(mods, monkeypatch):
    F, home = mods["fence"], mods["home"]
    T = token_of(go(mods)[1])
    lp = local_path(home)
    real = os.fsync

    def fake(fd):
        with open(str(lp), "ab") as f:
            f.write(b" ")
        real(fd)
    with monkeypatch.context() as mp:
        mp.setattr(F.os, "fsync", fake)
        assert go(mods, approved=T) == (1, F.MSG_CHANGED)
    assert lp.read_bytes() == b" "
    assert [x.name for x in lp.parent.iterdir()] == ["settings.local.json"]


def test_approved_keeps_existing(mods):
    home = mods["home"]
    lp = put(local_path(home), {"a": 1, "permissions": {"deny": ["Keep"], "defaultMode": "plan"}, "sandbox": {"enabled": False}})
    T = token_of(go(mods)[1])
    assert go(mods, approved=T)[0] == 0
    d = json.loads(lp.read_text(encoding="utf-8"))
    assert d["a"] == 1 and d["permissions"]["defaultMode"] == "plan"
    assert d["permissions"]["deny"][0] == "Keep" and len(d["permissions"]["deny"]) == 10
    assert d["sandbox"]["enabled"] is False          # 다른 값은 그대로 둔다


def test_approved_twice_same(mods):
    home = mods["home"]
    T = token_of(go(mods)[1])
    assert go(mods, approved=T)[0] == 0
    first = local_path(home).read_bytes()
    assert go(mods, approved=T) == (0, "더할 것 없음")
    assert local_path(home).read_bytes() == first


@NOT_ROOT
def test_approved_write_fail_shows_command(mods):
    F, home = mods["fence"], mods["home"]
    T = token_of(go(mods)[1])
    claude = home / "proj" / ".claude"
    claude.mkdir(parents=True)
    os.chmod(str(claude), 0o500)
    try:
        rc, text = go(mods, approved=T, only="1,2")
    finally:
        os.chmod(str(claude), 0o700)
    assert rc == 1 and text.startswith(F.MSG_WRITE + "\n")
    cmd = text.split("\n", 1)[1]
    assert cmd.startswith("python3 ") and "/scripts/doctor.py fence --approved %s --only 1,2 --project ~/proj" % T in cmd
    assert str(home) not in text
    assert list(claude.iterdir()) == []


def _prefixed(home):
    found = []
    for root, _dirs, files in os.walk(str(home)):
        found += [f for f in files if f.startswith(".devkit-fence-probe-")]
    return found


def test_probe_open_removes_file(mods):
    F, home = mods["fence"], mods["home"]
    assert F.probe(str(home), lambda: str(home)) == ("open", F.PROBE_OPEN)
    assert _prefixed(home) == []


@NOT_ROOT
def test_probe_blocked(mods):
    F, home = mods["fence"], mods["home"]
    (home / ".devkit-grow" / "results").mkdir(parents=True)
    os.chmod(str(home), 0o500)
    try:
        got = F.probe(str(home), lambda: str(home))
    finally:
        os.chmod(str(home), 0o700)
    assert got == ("blocked", F.PROBE_BLOCKED)
    assert _prefixed(home) == []


@NOT_ROOT
def test_probe_three_places(mods):
    F, home = mods["fence"], mods["home"]
    block, results = home / ".devkit-grow" / "block", home / ".devkit-grow" / "results"
    block.mkdir(parents=True)
    results.mkdir()
    acct = lambda: str(home)
    try:
        os.chmod(str(home), 0o500)
        os.chmod(str(block), 0o500)
        assert F.probe(str(home), acct) == ("blocked", F.PROBE_BLOCKED)
        os.chmod(str(results), 0o500)
        assert F.probe(str(home), acct) == ("error", F.PROBE_RESULTS_FAIL)
        os.chmod(str(results), 0o700)
        os.chmod(str(block), 0o700)
        assert F.probe(str(home), acct) == ("open", F.PROBE_OPEN)
    finally:
        for p in (home, block, results):
            os.chmod(str(p), 0o700)
    assert _prefixed(home) == []


def test_probe_no_results_folder_blocked(mods):
    F, home = mods["fence"], mods["home"]
    if not hasattr(os, "geteuid") or os.geteuid() == 0:
        pytest.skip("root")
    os.chmod(str(home), 0o500)
    try:
        assert F.probe(str(home), lambda: str(home)) == ("blocked", F.PROBE_BLOCKED)
    finally:
        os.chmod(str(home), 0o700)


def test_probe_other_home(mods):
    F, home = mods["fence"], mods["home"]
    assert F.probe(str(home), lambda: "/elsewhere") == ("error", F.PROBE_OTHER_HOME)
    rc, text = go(mods, probe_on=True, account_home=lambda: "/elsewhere")
    assert rows_of(text)[F.ROWS[7]].startswith(NO) and F.PROBE_OTHER_HOME in text
    assert F.probe(str(home), lambda: None) == ("open", F.PROBE_OPEN)


def test_doctor_fence_dispatch(mods, monkeypatch):
    D, home = mods["doctor"], mods["home"]
    import fence as RF
    monkeypatch.setattr(RF, "claude_version", lambda env: (2, 1, 314))
    monkeypatch.setattr(RF, "git_ignored", lambda project: True)
    proj = home / "proj"
    proj.mkdir()
    rc, text = run_doctor(monkeypatch, D, "fence", "--project", str(proj))
    assert rc in (1, 2) and text.startswith("겹 점검 — ~/proj\n")
    T = token_of(text)
    for argv in (["fence", "--only", "1"], ["fence", "--seen-blocked"], ["fence", "--probe", "--approved", "x"],
                 ["fence", "--approved", T, "--only", "99", "--project", str(proj)], ["fence", "--bogus"], ["fence", "extra"]):
        assert run_doctor(monkeypatch, D, *argv) == (1, D.USAGE + "\n"), argv
    rc, text = run_doctor(monkeypatch, D, "fence", "--approved", "0123456789abcdef", "--project", str(proj))
    assert rc == 1 and "보인 표와 지금 빠진 것이 다릅니다" in text


def test_usage_has_block_and_fence(mods):
    want = ("쓰는 법: doctor.py shape [<경로>] | diag [--project DIR] [--no-fetch] | pull [--approved <원격 커밋>:<내 자리 커밋>] | record [--today D] | "
            "read-diff <id> | accept-read <id> --commit <커밋> [--today D] | self [--after --scope S [--project DIR]] "
            "| note add|remove|show [--project DIR] | grow [--copy <주소> [--unverified]] [--approved <표>] [--project DIR] "
            "| block add --group <1–5> --weight <막음|묻기> --form <꼴> --why <까닭> --seen <YYYY-MM-DD> | block check|show "
            "| fence [--probe] [--approved <표> [--only <번호,…>] [--seen-blocked]] [--project DIR] "
            "| allowed --project DIR | allow test --project DIR --cmd '<명령>' [--secs <10–600>] "
            "| allow no-test|run --project DIR | allow drop test|no-test|run --project DIR "
            "(pull·record·read-diff·accept-read·self는 --repo DIR도 받음)")
    assert mods["doctor"].USAGE == want


# ---------- Phase 5 — doctor 스킬 글 ----------

SKILL_FENCE_STEP = ("3. `doctor.py fence --project <지금 프로젝트>`를 돌리고 그 화면(여덟 줄 · 판정 줄 · 적을 것)을 그대로 보인다. "
                    "설정을 적은 뒤에는 「새 대화에서 doctor를 불러 `doctor.py fence --probe --project <지금 프로젝트>`를 돌린다」고 알린다.")
SKILL_FENCE_LINES = [
    "- 겹 점검의 적을 것 — `doctor.py fence`가 보인 번호 목록을 그대로 보인다. 승인되면 화면의 「승인되면:」 줄을 그대로 친다"
    "(뺀 번호가 있으면 `--only <남긴 번호>`를 붙인다). 이 명령은 권한 물음을 거친다.",
    "- 막을 줄 적기 — 사용자가 실제로 겪었다고 말한 일만, 사용자가 말한 꼴 · 까닭 · 본 날로 "
    "`doctor.py block add --group <1–5> --weight <막음|묻기> --form \"<꼴>\" --why \"<까닭>\" --seen <YYYY-MM-DD>`를 친다. "
    "짐작으로 채우지 않는다. 지우기 · 고치기는 사용자의 손이다. 손으로 고쳤다고 하면 `doctor.py block check`를 돌린다.",
    "- `fence --approved`나 `block add`가 「쓰지 못했습니다」로 멈추면 찍힌 명령 한 줄을 그대로 보인다 — 사용자가 제 터미널에서 친다.",
]
SKILL_FENCE_NO = "- 막을 목록에 걸려 막힌 명령을 다른 꼴로 돌려 치기 · 막을 목록 · 끄는 표식 · 허락 기록을 셸로 고치기."
SKILL_WIDE = ("- 지켜보지 않는 실행(사용자가 승인할 수 없는 자리)에서는 `grow --approved` · `pull --approved` · `fence --approved` · "
              "`block add` · `allow` · `grown.py`의 쓰는 명령(`fetch` · `put` · `on` · `drop` · `make` · `row`)을 치지 않는다 — 보인 표만 남기고 멈춘다.")


def test_skill_fence_lines():
    lines = (KIT / "skills" / "doctor" / "SKILL.md").read_text(encoding="utf-8").splitlines()
    for want in [SKILL_FENCE_STEP] + SKILL_FENCE_LINES + [SKILL_FENCE_NO, SKILL_WIDE]:
        assert lines.count(want) == 1, want
    i2 = next(i for i, l in enumerate(lines) if l.startswith("2. 「할 일」에서"))
    assert lines[i2 + 1] == SKILL_FENCE_STEP
    i = next(i for i, l in enumerate(lines) if l.startswith("- 사본 주소 받기"))
    assert lines[i + 1:i + 4] == SKILL_FENCE_LINES and lines[i + 4].startswith("- 맞추기가 「쓰지 못했습니다")
    j = lines.index("## 4. 하지 않는 것")
    assert lines[j + 2] == SKILL_FENCE_NO
    assert len(lines) == 50
    assert len([l for l in lines if "지켜보지 않는 실행" in l]) == 1
    for l in [SKILL_FENCE_STEP] + SKILL_FENCE_LINES + [SKILL_FENCE_NO]:
        assert "--force" not in l and "--all" not in l
