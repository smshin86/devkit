import sys
sys.dont_write_bytecode = True

import ast
import importlib.util
import re
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
BOUNCE = SCRIPTS / "bounce.py"

_spec = importlib.util.spec_from_file_location("devkit_bounce", BOUNCE)
BN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BN)
_bspec = importlib.util.spec_from_file_location("devkit_block_for_bounce", SCRIPTS / "block.py")
BL = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(BL)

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
    assert BN.BAD_CMD == (("|", "|"), (";", ";"), ("&", "&"), ("<", "<"), (">", ">"), ("`", "`"), ("$(", "$("), ("\n", "줄 바꿈"))


def test_check_cmd_ok():
    for cmd in ("examplectl test --quick", "python3 -m pytest -q", "examplectl test '한글 이름'"):
        assert BN.check_cmd(cmd) is None, cmd


def test_check_cmd_rejects_eight():
    assert len(BN.BAD_CMD) == 8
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
