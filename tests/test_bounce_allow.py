import sys
sys.dont_write_bytecode = True

import ast
import datetime
import importlib.util
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
BOUNCE = SCRIPTS / "bounce.py"
DOCTOR = SCRIPTS / "doctor.py"

_spec = importlib.util.spec_from_file_location("devkit_bounce", BOUNCE)
BN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BN)
_bspec = importlib.util.spec_from_file_location("devkit_block_for_bounce", SCRIPTS / "block.py")
BL = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(BL)
_fspec = importlib.util.spec_from_file_location("devkit_fence_for_bounce", SCRIPTS / "fence.py")
FE = importlib.util.module_from_spec(_fspec)
_fspec.loader.exec_module(FE)

PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]
ROOT = "/home/devkit-test/example-notes"
DAY = "2026-12-01"
BAD_CMD_TEXT = "명령에 「%s」가 들었습니다 — 한 프로그램을 부르는 한 줄만 받습니다. 묶어야 하면 프로젝트의 스크립트로 묶어 그것을 부릅니다"
BAD_ROOT = ("뿌리는 절대 길이어야 합니다", "뿌리 길에 「|」나 제어 글자를 쓸 수 없습니다", "뿌리 길의 앞뒤에 빈칸이 있습니다")


# ---------- 허락 기록을 읽고 가르는 함수(Phase 1) ----------

def test_bounce_bytecode_off_first():
    tree = ast.parse(BOUNCE.read_text(encoding="utf-8"))
    body = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    assert isinstance(body[0], ast.Import) and body[0].names[0].name == "sys"
    nxt = body[1]
    assert isinstance(nxt, ast.Assign) and ast.dump(nxt.targets[0]).replace("Store()", "Load()") == ast.dump(ast.parse("sys.dont_write_bytecode").body[0].value)
    assert isinstance(nxt.value, ast.Constant) and nxt.value.value is True


def test_bounce_source_py38():
    src = BOUNCE.read_text(encoding="utf-8")
    ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert re.search(pat, src, re.M) is None, pat
    seen = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            seen |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            seen.add((node.module or "").split(".")[0])
    assert seen <= {"sys", "collections", "json", "os", "re", "shlex", "runpy"}, seen
    for word in ("subprocess", "os.system", "popen"):
        assert word not in src


def test_constants():
    assert BN.CMD_MAX == 300
    assert (BN.SECS_MIN, BN.SECS_MAX, BN.SECS_DEFAULT) == (10, 600, 120)
    assert BN.ALLOW_MAX_BYTES == 32768
    assert BN.ALLOW_PARTS == (".devkit-grow", "block", "allow.md")
    assert BN.KINDS == ("test", "no-test", "run")
    assert BN.BAD_CMD == (("|", "|"), (";", ";"), ("&", "&"), ("<", "<"), (">", ">"), ("`", "`"), ("$(", "$("), ("$'", "$'"), ("\n", "줄 바꿈"))


def test_check_cmd_ok():
    for cmd in ("examplectl test --quick", "python3 -m pytest -q", "examplectl test '한글 이름'"):
        assert BN.check_cmd(cmd) is None, cmd


def test_check_cmd_rejects_nine():
    assert len(BN.BAD_CMD) == 9
    for sym, shown in BN.BAD_CMD:
        got = BN.check_cmd("examplectl a" + sym + "b")
        assert got == BAD_CMD_TEXT % shown, (sym, got)
        assert "「%s」" % shown in got


def test_check_cmd_empty_control_length():
    assert BN.check_cmd("") == "명령이 비었습니다"
    assert BN.check_cmd("  ") == "명령이 비었습니다"
    assert BN.check_cmd("a\tb") == "명령에 제어 글자가 들었습니다"
    assert BN.check_cmd("a\x7fb") == "명령에 제어 글자가 들었습니다"
    assert BN.check_cmd("a" * 300) is None
    assert BN.check_cmd("a" * 301) == "명령이 300자를 넘습니다"


def test_check_cmd_order():
    assert BN.check_cmd("x|" + "a" * 400) == BAD_CMD_TEXT % "|"


def test_check_root():
    assert BN.check_root("rel/p") == BAD_ROOT[0]
    assert BN.check_root("/a|b") == BAD_ROOT[1]
    assert BN.check_root("/a\nb") == BAD_ROOT[1]
    assert BN.check_root("/a ") == BAD_ROOT[2]
    assert BN.check_root("/x/y") is None


def test_check_secs():
    assert BN.check_secs("10") == 10 and BN.check_secs("600") == 600 and BN.check_secs("120") == 120
    for bad in ("9", "601", "abc", "", "1200", "-5"):
        assert BN.check_secs(bad) is None, bad


def test_parse_row_shapes():
    t = BN.parse_row("- test | %s | %s | 120 | examplectl test --quick" % (ROOT, DAY), 3)
    assert t == BN.Row("test", ROOT, DAY, 120, "examplectl test --quick", 3)
    n = BN.parse_row("- no-test | %s | %s | |" % (ROOT, DAY))
    assert n == BN.Row("no-test", ROOT, DAY, None, "", 0)
    r = BN.parse_row("- run | %s | %s | |" % (ROOT, DAY), 7)
    assert r == BN.Row("run", ROOT, DAY, None, "", 7)
    for bad in ("- test | %s | %s | 120" % (ROOT, DAY),                              # 조각 넷
                "- test | %s | %s | 120 | a | b" % (ROOT, DAY),                        # 조각 여섯
                "- test | %s | 2026-1-01 | 120 | examplectl test" % ROOT,               # 날 꼴
                "- no-test | %s | %s | 30 | |" % (ROOT, DAY),                          # no-test에 secs
                "- no-test | %s | %s | | x" % (ROOT, DAY),                             # no-test에 cmd
                "- other | %s | %s | |" % (ROOT, DAY),                                 # 모르는 종류
                "- test | rel/p | %s | 120 | examplectl test" % DAY,                   # 상대 뿌리
                "- test | %s | %s | 5 | examplectl test" % (ROOT, DAY),                # 상한 범위 밖
                "- test | %s | %s | 120 | " % (ROOT, DAY),                             # 빈 명령
                "test | %s | %s | 120 | examplectl test" % (ROOT, DAY),                # "- " 없음
                "", "# - test | a", "   "):
        assert BN.parse_row(bad) is None, bad


def _good_text(sep="\n"):
    return sep.join((
        "# 허락 기록",
        "",
        "- test | %s | %s | 30 | examplectl test '한글 이름'" % (ROOT, DAY),
        "- run | %s | %s | |" % (ROOT, DAY),
        "")
    )


def test_parse_allow_crlf_bom(tmp_path):
    lf = BN.parse_allow(_good_text("\n"))
    crlf = BN.parse_allow(_good_text("\r\n"))
    assert lf == crlf and len(lf[0]) == 2 and lf[1] == []
    assert [r.n for r in lf[0]] == [3, 4]
    p = tmp_path / "a.md"
    p.write_bytes(b"\xef\xbb\xbf" + _good_text("\r\n").encode("utf-8"))
    assert BN.parse_allow(p.read_bytes().decode("utf-8-sig")) == lf


def test_parse_allow_comments_blank_bad():
    text = "\n".join(("# c", "", "   ", "  # indented", "- test | broken", "- run | %s | %s | |" % (ROOT, DAY), "junk", ""))
    rows, bad = BN.parse_allow(text)
    assert [r.kind for r in rows] == ["run"] and rows[0].n == 6
    assert bad == [5, 7]


def test_rows_for_later_wins_and_other_root():
    other = "/home/devkit-test/example-org"
    text = "\n".join(("- test | %s | %s | 30 | examplectl a" % (ROOT, DAY),
                      "- test | %s | %s | 60 | examplectl b" % (ROOT, DAY),
                      "- test | %s | %s | 90 | examplectl c" % (other, DAY),
                      "- run | %s | %s | |" % (other, DAY)))
    rows, bad = BN.parse_allow(text)
    got = BN.rows_for(rows, ROOT)
    assert bad == [] and set(got) == {"test"} and got["test"].cmd == "examplectl b"
    assert set(BN.rows_for(rows, other)) == {"test", "run"}
    assert BN.rows_for(rows, ROOT.upper()) == {}                       # 글자 그대로 같아야 같은 뿌리


def test_format_row_roundtrip():
    for cmd in ("examplectl test --quick", "examplectl test '한글 이름'", 'python3 -m pytest -k "a b"'):
        row = BN.parse_row(BN.format_row("test", ROOT, DAY, 45, cmd))
        assert (row.kind, row.root, row.day, row.secs, row.cmd) == ("test", ROOT, DAY, 45, cmd)
    for kind in ("no-test", "run"):
        line = BN.format_row(kind, ROOT, DAY)
        row = BN.parse_row(line)
        assert (row.kind, row.root, row.day, row.secs, row.cmd) == (kind, ROOT, DAY, None, "")
    assert BN.format_row("no-test", ROOT, DAY) == "- no-test | %s | %s | |" % (ROOT, DAY)
    assert BN.format_row("test", ROOT, DAY, 120, "examplectl x") == "- test | %s | %s | 120 | examplectl x" % (ROOT, DAY)


def _put(home, data):
    p = Path(BN.allow_path(home))
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data, encoding="utf-8")
    return p


def test_read_allow_states(tmp_path):
    home = tmp_path / "h"
    home.mkdir()
    assert BN.allow_path(home) == BN.allow_path(str(home)) == str(home / ".devkit-grow" / "block" / "allow.md")
    assert BN.read_allow(home) == ("none", [], [])
    p = _put(home, _good_text())
    state, rows, bad = BN.read_allow(home)
    assert state == "ok" and len(rows) == 2 and bad == []
    _put(home, b"x" * 32768)
    assert BN.read_allow(home)[0] == "ok"                              # 정확히 32768바이트는 받는다(깨진 줄일 뿐)
    _put(home, b"x" * 32769)
    assert BN.read_allow(home) == ("bad", None, "32768바이트를 넘습니다")
    _put(home, b"\xff\xfe\x00bad")
    assert BN.read_allow(home) == ("bad", None, "UTF-8이 아닙니다")
    p.unlink()
    p.mkdir()                                                          # 그 자리가 폴더
    state, rows, why = BN.read_allow(home)
    assert state == "bad" and rows is None and why.startswith("읽지 못했습니다(")


def test_home_dir_same_as_block():
    forms = ({"HOME": "/home/devkit-test"},
             {"HOME": "", "USERPROFILE": "/home/tester"},
             {"HOME": "relative/home"},
             {},
             {"HOME": "/home/devkit-test", "USERPROFILE": "/home/tester"})
    for env in forms:
        assert BN.home_dir(env) == BL.home_dir(env), env


# ---------- doctor allowed · allow(Phase 2) ----------

SWITCH_NONE = "끄는 스위치(이 명령의 환경에서): DEVKIT_BOUNCE=없음 · DEVKIT_CHANGE_SCAN=없음"
CMD = "examplectl test --quick"
SIZE_TEXT = "허락 기록이 32768바이트를 넘게 되어 쓰지 않았습니다"
READ_FAIL = "허락 기록을 읽지 못해 쓰지 않았습니다: "


def doc(home, *argv, extra_env=None):
    """doctor.py를 하위 프로세스로 돌린다 — (rc, stdout 글). 환경은 PATH · HOME(tmp 홈) · PYTHONDONTWRITEBYTECODE뿐."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, "-I", "-S", str(DOCTOR)] + [str(a) for a in argv], env=env, cwd=str(home.parent),
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    assert r.stderr == b""
    return r.returncode, r.stdout.decode("utf-8")


@pytest.fixture
def ws(tmp_path):
    home = tmp_path / "home"
    proj = home / "proj"
    proj.mkdir(parents=True)
    return home, proj, Path(BN.allow_path(home))


def usage_of(home):
    rc, out = doc(home)
    assert rc == 1 and "allowed --project DIR" in out and "allow test --project DIR" in out
    return out


def two_days():
    return datetime.date.today().isoformat()


def test_allow_test_writes(ws):
    home, proj, ap = ws
    before = two_days()
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    after = two_days()
    assert rc == 0
    real = os.path.realpath(str(proj))
    m = re.fullmatch(r"적었습니다: - test \| ~/proj \| (\S+) \| 120 \| " + re.escape(CMD) + "\n", out)
    assert m and m.group(1) in {before, after}
    assert ap.read_text(encoding="utf-8") == "- test | %s | %s | 120 | %s\n" % (real, m.group(1), CMD)


def test_allow_secs(ws):
    home, proj, ap = ws
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD, "--secs", "30")
    assert rc == 0 and BN.parse_row(ap.read_text(encoding="utf-8").strip()).secs == 30
    ap.unlink()
    for bad in ("9", "601", "x"):
        rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD, "--secs", bad)
        assert (rc, out) == (1, "상한은 10에서 600 사이의 초입니다\n"), bad
        assert not ap.exists()


def test_allow_usage(ws):
    home, proj, ap = ws
    usage = usage_of(home)
    for argv in (("allow", "test", "--cmd", CMD),
                 ("allow", "test", "--project", proj),
                 ("allow", "no-test", "--project", proj, "--cmd", "x"),
                 ("allow", "run", "--project", proj, "--secs", "30"),
                 ("allow", "drop", "--project", proj),
                 ("allow", "drop", "bogus", "--project", proj),
                 ("allow", "bogus", "--project", proj),
                 ("allow",), ("allowed",), ("allowed", "--project")):
        assert doc(home, *argv) == (1, usage), argv
    assert not ap.exists()


def test_allow_rejects_eight_and_length(ws):
    home, proj, ap = ws
    for sym, shown in BN.BAD_CMD:
        rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", "examplectl a" + sym + "b")
        assert (rc, out) == (1, BAD_CMD_TEXT % shown + "\n"), sym
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", "a" * 301)
    assert (rc, out) == (1, "명령이 300자를 넘습니다\n")
    for cmd in (" " + CMD, CMD + " "):
        rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", cmd)
        assert (rc, out) == (1, "명령의 앞뒤에 빈칸이 있습니다\n"), cmd
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", "  ")
    assert (rc, out) == (1, "명령이 비었습니다\n")
    assert not ap.exists()


def test_allow_not_dir(ws):
    home, proj, ap = ws
    gone = proj / "nope"
    rc, out = doc(home, "allow", "test", "--project", gone, "--cmd", CMD)
    assert rc == 1 and out.startswith("폴더가 아닙니다: ")
    assert not ap.exists()


def test_allow_test_and_notest_replace(ws):
    home, proj, ap = ws
    real = os.path.realpath(str(proj))
    doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    rc, out = doc(home, "allow", "no-test", "--project", proj)
    lines = out.splitlines()
    assert rc == 0 and lines[0].startswith("적었습니다: - no-test | ~/proj | ")
    assert len(lines) == 2 and lines[1].startswith("지운 줄: - test | ~/proj | ") and lines[1].endswith("| 120 | " + CMD)
    rows, bad = BN.parse_allow(ap.read_text(encoding="utf-8"))
    assert [r.kind for r in rows] == ["no-test"] and rows[0].root == real and bad == []
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    lines = out.splitlines()
    assert rc == 0 and lines[0].startswith("적었습니다: - test | ") and lines[1].startswith("지운 줄: - no-test | ")
    assert [r.kind for r in BN.parse_allow(ap.read_text(encoding="utf-8"))[0]] == ["test"]


def test_allow_run_independent(ws):
    home, proj, ap = ws
    doc(home, "allow", "run", "--project", proj)
    doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    doc(home, "allow", "no-test", "--project", proj)
    got = BN.rows_for(BN.parse_allow(ap.read_text(encoding="utf-8"))[0], os.path.realpath(str(proj)))
    assert set(got) == {"run", "no-test"}


def test_allow_keeps_other_lines_bytes(ws):
    home, proj, ap = ws
    real = os.path.realpath(str(proj))
    other = "/home/devkit-test/example-org"
    head = ("# 주석\r\n- test | %s | 2026-01-01 | 60 | examplectl other\n- 깨진 줄\n- run | %s | 2026-01-02 | |\r\n" % (other, other)).encode("utf-8")
    ap.parent.mkdir(parents=True)
    ap.write_bytes(b"\xef\xbb\xbf" + head)
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    assert rc == 0
    data = ap.read_bytes()
    new = ("- test | %s | %s | 120 | %s\n" % (real, out.split(" | ")[2], CMD)).encode("utf-8")
    assert data == b"\xef\xbb\xbf" + head + new
    rc, out = doc(home, "allow", "no-test", "--project", proj)                       # 새 줄만 갈아 낀다
    assert rc == 0 and ap.read_bytes().startswith(b"\xef\xbb\xbf" + head) and ap.read_bytes().count(b"\n") == head.count(b"\n") + 1
    # 가운데 줄을 지워도 나머지는 그대로(CRLF 줄 포함)
    mid = ("- no-test | %s | 2026-01-03 | |\r\n" % real).encode("utf-8")
    tail = "- 또 깨진 줄\r\n".encode("utf-8")
    ap.write_bytes(b"\xef\xbb\xbf" + head + mid + tail)
    rc, out = doc(home, "allow", "drop", "no-test", "--project", proj)
    assert rc == 0 and out.startswith("지웠습니다: - no-test | ~/proj | 2026-01-03 | ")
    assert ap.read_bytes() == b"\xef\xbb\xbf" + head + tail
    # 줄 바꿈 없이 끝난 글에는 새 줄 앞에 줄 바꿈 하나
    ap.write_bytes(b"# c")
    doc(home, "allow", "run", "--project", proj)
    assert ap.read_bytes().startswith(b"# c\n- run | " + real.encode("utf-8"))


def test_allow_same_again(ws):
    home, proj, ap = ws
    real = os.path.realpath(str(proj))
    ap.parent.mkdir(parents=True)
    ap.write_text("- test | %s | 2020-01-01 | 120 | %s\n" % (real, CMD), encoding="utf-8")
    data = ap.read_bytes()
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    assert rc == 0 and out == "이미 있습니다: - test | ~/proj | 2020-01-01 | 120 | %s\n" % CMD
    assert ap.read_bytes() == data
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD, "--secs", "120")
    assert rc == 0 and out.startswith("이미 있습니다: ") and ap.read_bytes() == data
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD, "--secs", "30")        # 상한이 다르면 갈아 낀다
    assert rc == 0 and out.startswith("적었습니다: ") and BN.parse_row(ap.read_text(encoding="utf-8").strip()).secs == 30
    doc(home, "allow", "run", "--project", proj)
    data = ap.read_bytes()
    rc, out = doc(home, "allow", "run", "--project", proj)
    assert rc == 0 and out.startswith("이미 있습니다: - run | ~/proj | ") and ap.read_bytes() == data


def test_allow_drop(ws):
    home, proj, ap = ws
    doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    rc, out = doc(home, "allow", "drop", "test", "--project", proj)
    assert rc == 0 and out.startswith("지웠습니다: - test | ~/proj | ") and out.endswith("| 120 | " + CMD + "\n")
    assert BN.parse_allow(ap.read_text(encoding="utf-8")) == ([], [])
    rc, out = doc(home, "allow", "drop", "test", "--project", proj)
    assert (rc, out) == (0, "지울 줄이 없습니다: test · ~/proj\n")


def test_allow_drop_missing_dir(ws):
    home, proj, ap = ws
    doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    os.rmdir(str(proj))
    for argv in (("allow", "test", "--project", proj, "--cmd", CMD), ("allowed", "--project", proj)):
        rc, out = doc(home, *argv)
        assert rc == 1 and out.startswith("폴더가 아닙니다: "), argv
    rc, out = doc(home, "allow", "drop", "test", "--project", proj)
    assert rc == 0 and out.startswith("지웠습니다: - test | ~/proj | ")
    assert BN.parse_allow(ap.read_text(encoding="utf-8")) == ([], [])


def test_allow_realpath(ws):
    home, proj, ap = ws
    link = home / "link"
    link.symlink_to(proj, target_is_directory=True)
    rc, out = doc(home, "allow", "test", "--project", link, "--cmd", CMD)
    assert rc == 0
    assert BN.parse_row(ap.read_text(encoding="utf-8").strip()).root == os.path.realpath(str(proj))
    assert "link" not in ap.read_text(encoding="utf-8")


def test_allow_write_fail(ws):
    home, proj, ap = ws
    (home / ".devkit-grow").mkdir()
    (home / ".devkit-grow" / "block").write_text("x", encoding="utf-8")
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    lines = out.splitlines()
    assert rc == 1 and len(lines) == 2 and lines[0] == FE.MSG_WRITE
    assert lines[1] == "python3 %s/scripts/doctor.py allow test --project ~/proj --secs 120 --cmd '%s'" % (FE.sh_path(KIT, home), CMD)
    assert sorted(p.name for p in (home / ".devkit-grow").iterdir()) == ["block"]
    (home / ".devkit-grow" / "block").unlink()
    (home / ".devkit-grow" / "block").mkdir()
    (home / ".devkit-grow" / "block").chmod(0o500)                       # 폴더에 못 쓴다 → 임시 파일을 못 만든다
    try:
        if os.access(str(home / ".devkit-grow" / "block"), os.W_OK):
            return                                                       # root로 돌면 막히지 않는다
        rc, out = doc(home, "allow", "no-test", "--project", proj)
        lines = out.splitlines()
        assert rc == 1 and lines[0] == FE.MSG_WRITE and lines[1].endswith("allow no-test --project ~/proj")
        assert list((home / ".devkit-grow" / "block").iterdir()) == []
    finally:
        (home / ".devkit-grow" / "block").chmod(0o700)


def test_allow_unwritable_line_keeps_cmd(ws):
    home, proj, ap = ws
    (home / ".devkit-grow").mkdir()
    (home / ".devkit-grow" / "block").write_text("x", encoding="utf-8")       # 허락 기록 폴더 자리에 보통 파일 → 쓰지 못한다
    cmd = "examplectl test --dir=%s/proj/t" % home
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", cmd)
    lines = out.splitlines()
    assert rc == 1 and len(lines) == 2 and lines[0] == FE.MSG_WRITE
    assert lines[1] == "python3 %s/scripts/doctor.py allow test --project ~/proj --secs 120 --cmd %s" % (FE.sh_path(KIT, home), shlex.quote(cmd))


def _fill(ap, size):
    """바른 주석 줄로 정확히 size바이트."""
    ap.parent.mkdir(parents=True, exist_ok=True)
    body = (b"# " + b"x" * 98 + b"\n") * (size // 101)
    body += b"#" + b"x" * (size - len(body) - 2) + b"\n"
    assert len(body) == size
    ap.write_bytes(body)
    return body


def test_allow_size_cap(ws):
    home, proj, ap = ws
    data = _fill(ap, 32700)
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    assert (rc, out) == (1, SIZE_TEXT + "\n") and ap.read_bytes() == data
    data = _fill(ap, 32769)
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    assert rc == 1 and out.startswith(READ_FAIL) and ap.read_bytes() == data
    rc, out = doc(home, "allow", "drop", "run", "--project", proj)
    assert rc == 1 and out.startswith(READ_FAIL) and ap.read_bytes() == data


def test_allow_unreadable(ws):
    home, proj, ap = ws
    if os.geteuid() == 0:
        pytest.skip("root는 권한 000도 읽는다")
    doc(home, "allow", "test", "--project", proj, "--cmd", CMD)
    data, mode = ap.read_bytes(), ap.stat().st_mode & 0o777
    ap.chmod(0)
    try:
        rc, out = doc(home, "allowed", "--project", proj)
        assert rc == 1 and out.startswith("허락 기록: 읽지 못함 — ~/.devkit-grow/block/allow.md (")
        rc, out = doc(home, "allow", "no-test", "--project", proj)
        assert rc == 1 and out.startswith(READ_FAIL)
        assert ap.stat().st_mode & 0o777 == 0
    finally:
        ap.chmod(mode)
    assert ap.read_bytes() == data and ap.stat().st_mode & 0o777 == mode


def test_allowed_output(ws):
    home, proj, ap = ws
    real = os.path.realpath(str(proj))
    rc, out = doc(home, "allowed", "--project", proj)
    assert rc == 0 and out == "\n".join((
        "허락 기록: 없음 — ~/.devkit-grow/block/allow.md", "견준 뿌리: ~/proj", "- test: 없음", "- no-test: 없음", "- run: 없음",
        "깨진 줄: 없음", SWITCH_NONE)) + "\n"
    ap.parent.mkdir(parents=True)
    text = "\n".join(("# c", "- test | %s | 2026-12-01 | 30 | %s" % (real, CMD), "- no-test | %s | 2026-12-02 | |" % real,
                      "- run | %s | 2026-12-03 | |" % real, "- run | /home/devkit-test/example-org | 2026-12-03 | |", ""))
    ap.write_text(text, encoding="utf-8")
    rc, out = doc(home, "allowed", "--project", proj)
    size = os.path.getsize(str(ap))
    assert rc == 0 and out == "\n".join((
        "허락 기록: ~/.devkit-grow/block/allow.md — 줄 4 · 깨진 줄 0 · %d/32768바이트" % size, "견준 뿌리: ~/proj",
        "- test: `%s` · 상한 30초 · 적은 날 2026-12-01" % CMD, "- no-test: 있음 · 적은 날 2026-12-02", "- run: 있음 · 적은 날 2026-12-03",
        "깨진 줄: 없음", SWITCH_NONE)) + "\n"
    ap.write_text(text.replace("# c\n", "# c\n- 깨짐\n") + "또 깨짐\n", encoding="utf-8")
    rc, out = doc(home, "allowed", "--project", proj)
    size = os.path.getsize(str(ap))
    lines = out.splitlines()
    assert rc == 1 and lines[0] == "허락 기록: ~/.devkit-grow/block/allow.md — 줄 4 · 깨진 줄 2 · %d/32768바이트" % size
    assert lines[-2] == "깨진 줄: 2 · 7" and lines[2] == "- test: `%s` · 상한 30초 · 적은 날 2026-12-01" % CMD
    rc, out = doc(home, "allowed", "--project", proj, extra_env={"DEVKIT_BOUNCE": "off", "DEVKIT_CHANGE_SCAN": "no"})
    assert out.splitlines()[-1] == "끄는 스위치(이 명령의 환경에서): DEVKIT_BOUNCE=off · DEVKIT_CHANGE_SCAN=no"
    ap.write_bytes(b"x" * 32769)
    rc, out = doc(home, "allowed", "--project", proj)
    assert rc == 1 and out == "\n".join((
        "허락 기록: 읽지 못함 — ~/.devkit-grow/block/allow.md (32768바이트를 넘습니다)", "견준 뿌리: ~/proj", SWITCH_NONE)) + "\n"


def test_allow_korean_quote_cmd(ws):
    home, proj, ap = ws
    cmd = "examplectl test '한글 이름'"
    rc, out = doc(home, "allow", "test", "--project", proj, "--cmd", cmd)
    assert rc == 0
    row = BN.parse_row(ap.read_text(encoding="utf-8").strip())
    assert row is not None and row.cmd == cmd


def test_doctor_allow_no_pycache(ws):
    home, proj, ap = ws
    doc(home, "allow", "run", "--project", proj)
    doc(home, "allowed", "--project", proj)
    doc(home, "allow", "drop", "run", "--project", proj)
    assert not (SCRIPTS / "__pycache__").exists()


# ---------- 묶음 ① 리뷰에서 나온 고침(Phase 4a) ----------

DOCTOR_NAMES = ("doctor", "conduct", "fence", "bounce")


@pytest.fixture
def inproc(tmp_path, monkeypatch):
    """doctor를 이 프로세스로 불러온다. sys.path · sys.modules를 되돌리고 홈은 tmp 홈 하나만 가리킨다. (doctor 모듈, home, proj, allow 길)."""
    home = tmp_path / "home"
    proj = home / "proj"
    proj.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("USERPROFILE", raising=False)
    saved_path = list(sys.path)
    saved_mods = {k: sys.modules.get(k) for k in DOCTOR_NAMES}
    try:
        spec = importlib.util.spec_from_file_location("doctor_for_bounce_allow", str(DOCTOR))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod, home, proj, Path(BN.allow_path(home))
    finally:
        sys.path[:] = saved_path
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def test_read_allow_bom_first_row(tmp_path):
    home = tmp_path / "h"
    home.mkdir()
    _put(home, b"\xef\xbb\xbf" + ("- test | %s | %s | 30 | examplectl test\n" % (ROOT, DAY)).encode("utf-8"))
    state, rows, bad = BN.read_allow(home)
    assert state == "ok" and bad == []
    assert len(rows) == 1 and (rows[0].kind, rows[0].root, rows[0].secs, rows[0].cmd) == ("test", ROOT, 30, "examplectl test")


def test_check_rejects_unprintable():
    for c in ("\u2028", "\u009b", "\u202e", "\u00a0", "\u200b"):
        assert BN.check_cmd("examplectl" + c + "test") == "명령에 제어 글자가 들었습니다", repr(c)
    assert BN.check_root("/home/devkit-test/a\u0085b") == BAD_ROOT[1]
    assert BN.check_cmd("examplectl 시험 run") is None
    assert BN.check_root("/home/devkit-test/가 나") is None


def test_allow_refuses_when_changed_meanwhile(inproc, monkeypatch, capsys):
    doctor, home, proj, ap = inproc
    ap.parent.mkdir(parents=True)
    first = ("- run | /home/devkit-test/example-org | 2026-01-02 | |\n").encode("utf-8")
    ap.write_bytes(first)
    real_fsync = os.fsync
    state = []

    def fsync_once(fd):
        if not state:
            state.append(1)
            with open(str(ap), "ab") as f:
                f.write(b"# other\n")
        return real_fsync(fd)
    monkeypatch.setattr(os, "fsync", fsync_once)
    rc = doctor.main(["allow", "no-test", "--project", str(proj)])
    out = capsys.readouterr().out
    assert rc == 1 and out == "그사이 허락 기록이 바뀌어 쓰지 않았습니다 — 다시 돌립니다\n"
    assert ap.read_bytes() == first + b"# other\n"
    assert [q.name for q in ap.parent.iterdir() if q.name.startswith("allow.md.tmp-")] == []


def test_allow_cleans_tmp_when_replace_fails(inproc, monkeypatch, capsys):
    doctor, home, proj, ap = inproc
    ap.parent.mkdir(parents=True)
    first = ("- run | /home/devkit-test/example-org | 2026-01-02 | |\n").encode("utf-8")
    ap.write_bytes(first)

    def boom(src, dst):
        raise OSError("replace failed")
    monkeypatch.setattr(os, "replace", boom)
    rc = doctor.main(["allow", "no-test", "--project", str(proj)])
    out = capsys.readouterr().out
    assert rc == 1 and out.splitlines()[0] == FE.MSG_WRITE
    assert ap.read_bytes() == first
    assert [q.name for q in ap.parent.iterdir() if q.name.startswith("allow.md.tmp-")] == []


def test_allow_symlink_refused(ws):
    home, proj, ap = ws
    real = os.path.realpath(str(proj))
    target = home / "elsewhere.md"
    body = ("- test | %s | 2026-01-01 | 30 | %s\n" % (real, CMD)).encode("utf-8")
    target.write_bytes(body)
    ap.parent.mkdir(parents=True)
    try:
        ap.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("심볼릭 링크를 만들 수 없다")
    rc, out = doc(home, "allow", "no-test", "--project", proj)
    assert (rc, out) == (1, "허락 기록이 심볼릭 링크라 쓰지 않았습니다\n")
    assert ap.is_symlink() and target.read_bytes() == body
    rc, out = doc(home, "allowed", "--project", proj)
    assert rc == 0 and "- test: `%s` · 상한 30초 · 적은 날 2026-01-01" % CMD in out
