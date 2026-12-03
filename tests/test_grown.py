import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import grownkit
from grownkit import COMMIT_A, SHA_A, put_list, row_cells, run, tool_cells, world, write_skill

sys.dont_write_bytecode = True

KIT = grownkit.KIT
SCRIPTS = grownkit.SCRIPTS
SCRIPT = grownkit.GROWN

PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]
SRC = SCRIPT.read_text(encoding="utf-8")

FRONT_OK = "---\nname: example-notes\ndescription: 지어낸 설명\n---\n"
FRONT_FOUND = "---\nname: example-notes\ndescription: 지어낸 설명\nlicense: MIT\n---\n"


@pytest.fixture
def G():
    with grownkit.loaded() as mod:
        yield mod


def skill_files(body="본문\n", front=FRONT_OK, extra=None):
    files = [("SKILL.md", (front + body).encode("utf-8"), False)]
    for rel, data in (extra or {}).items():
        files.append((rel, data if isinstance(data, bytes) else data.encode("utf-8"), False))
    return files


def tool_line(G, **kw):
    return G.format_tool_line(tool_cells(**kw))


def row_line(G, **kw):
    return G.format_row_line(row_cells(**kw))


# ---------- 글자 · 꼴 ----------

def test_grown_py38():
    ast.parse(SRC, feature_version=(3, 8))
    for pat in PY39:
        assert re.search(pat, SRC, re.M) is None, pat


def test_grown_imports():
    tree = ast.parse(SRC)
    allowed = {"sys", "os", "re", "json", "hashlib", "datetime", "pathlib"}
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = set()
    for n in top:
        names |= {a.name for a in n.names} if isinstance(n, ast.Import) else {n.module}
    assert names <= allowed, names
    body = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant))]
    assert isinstance(body[0], ast.Import) and body[0].names[0].name == "sys"
    nxt = body[1]
    assert isinstance(nxt, ast.Assign) and len(nxt.targets) == 1
    tgt = nxt.targets[0]
    assert isinstance(tgt, ast.Attribute) and tgt.attr == "dont_write_bytecode"
    assert isinstance(tgt.value, ast.Name) and tgt.value.id == "sys"
    assert isinstance(nxt.value, ast.Constant) and nxt.value.value is True
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any(a.name == "subprocess" for a in n.names):
            assert n not in top


def test_grown_no_bytecode(tmp_path):
    w = world(tmp_path)
    cache = SCRIPTS / "__pycache__"
    assert not cache.exists()
    r = subprocess.run([sys.executable, "-B", str(SCRIPT), "list", "--project", str(w["proj"])], env=w["env"], cwd=str(w["proj"]),
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.decode("utf-8").startswith("grown list: 됨\n")
    assert not cache.exists()


def test_stale_days_same_as_doctor(G):
    saved_path, saved_mods = list(sys.path), {k: sys.modules.get(k) for k in ("doctor", "conduct")}
    try:
        sys.path.insert(0, str(SCRIPTS))
        import doctor
        assert G.STALE_DAYS == doctor.STALE_DAYS
    finally:
        sys.path[:] = saved_path
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


# ---------- 줄의 문법 ----------

def test_tool_line_roundtrip(G):
    text = tool_line(G)
    cells = G.parse_tool_line(text)
    assert cells is not None and len(cells) == 10
    assert G.format_tool_line(cells) == text
    assert G.parse_tool_line(text + "\r") == cells
    made = tool_line(G, name="example-draft", sort="만든 스킬")
    assert G.format_tool_line(G.parse_tool_line(made)) == made


def test_tool_line_cells_wrong(G):
    good = tool_cells()
    nine = "- " + " | ".join(good[:9])
    eleven = "- " + " | ".join(good + ("씀",))
    empty = "- " + " | ".join(good[:3] + ("",) + good[4:])
    lead = "- " + " | ".join(good[:1] + (" " + good[1],) + good[2:])
    trail = "- " + " | ".join(good[:1] + (good[1] + " ",) + good[2:])
    two_cr = G.format_tool_line(good) + "\r\r"
    for text in (nine, eleven, empty, lead, trail, two_cr, "", G.format_tool_line(good)[2:]):
        assert G.parse_tool_line(text) is None, text


def test_tool_line_sort_rules(G):
    bad_made = list(tool_cells(name="example-draft", sort="만든 스킬"))
    bad_made[3] = "example-org/example-notes"
    assert G.parse_tool_line(G.format_tool_line(bad_made)) is None
    bad_found = list(tool_cells())
    bad_found[8] = "-"
    assert G.parse_tool_line(G.format_tool_line(bad_found)) is None
    no_source = list(tool_cells())
    no_source[3] = "-"
    assert G.parse_tool_line(G.format_tool_line(no_source)) is None
    dot_folder = list(tool_cells())
    dot_folder[4] = "."
    assert G.parse_tool_line(G.format_tool_line(dot_folder)) is None
    dotdot = list(tool_cells())
    dotdot[4] = "a/../b"
    assert G.parse_tool_line(G.format_tool_line(dotdot)) is None
    from_front = list(tool_cells(lic="머리말", installs="-"))
    assert G.parse_tool_line(G.format_tool_line(from_front)) is not None


def test_row_line_bad_name(G):
    assert G.parse_row_line(row_line(G, tool="Example_Notes")) is None
    assert G.parse_row_line(row_line(G, tool="made:example-draft")) is not None
    assert G.parse_row_line(row_line(G, tool="made:Example")) is None
    assert G.parse_row_line(row_line(G, tool="a" * 24)) is None


def test_row_when_bad_char(G):
    for why in ("a|b", "a;b", "가" * 61, "a" * 61):
        assert G.parse_row_line(row_line(G, why=why)) is None, why
    assert G.parse_row_line(row_line(G, why="가" * 60)) is not None
    assert G.parse_row_line(row_line(G, why="두 번째 일 · 시험(첫 주)")) is not None


def test_row_at_rejects(G):
    for at in ("줄 1", "줄 5", "종류 고치기", "줄 23", "줄  2"):
        assert G.parse_row_line(row_line(G, at=at)) is None, at
    for at in ("줄 2", "줄 3", "줄 4", "종류 조사", "종류 그 밖", "종류 살펴보기"):
        assert G.parse_row_line(row_line(G, at=at)) is not None, at


def test_row_dash_only_keep(G):
    assert G.parse_row_line(row_line(G, at="-", state="씀")) is None
    assert G.parse_row_line(row_line(G, at="-", state="시험 중")) is None
    assert G.parse_row_line(row_line(G, at="-", state="내려 둠")) is None
    cells = G.parse_row_line(row_line(G, at="-", state="그대로", why="-"))
    assert cells is not None and cells[1] == "-"


def test_row_keep_when_dash(G):
    assert G.parse_row_line(row_line(G, state="그대로", why="바꾸지 않기로 함")) is None
    assert G.parse_row_line(row_line(G, state="그대로", why="-")) is not None


def test_latest_later_time_wins(G):
    a = tool_cells(when="2026-12-01 09:00:00Z", state="씀")
    b = tool_cells(when="2026-12-02 09:00:00Z", state="내려 둠")
    got = G.latest([(5, b), (1, a)], lambda c: c[1])
    assert got == {"example-notes": b}


def test_latest_same_time_later_line_wins(G):
    a = tool_cells(state="씀")
    b = tool_cells(state="내려 둠")
    got = G.latest([(1, a), (2, b)], lambda c: c[1])
    assert got["example-notes"] == b
    other = tool_cells(name="example-draft")
    got = G.latest([(1, a), (2, other), (3, b)], lambda c: c[1])
    assert set(got) == {"example-notes", "example-draft"}


def test_read_list_bad_lines_counted(G, tmp_path):
    w = world(tmp_path)
    good = tool_line(G)
    p = put_list(w, "tools.md", ["# 머리 글", good, "", "- 꼴이 다른 줄", good.replace("example-notes", "example-draft"), "x"])
    items, bad = G.read_list(p)
    assert [n for n, _ in items] == [2, 5]
    assert bad == [4, 6]
    rows = put_list(w, "rows.md", [row_line(G), "- 깨짐"])
    items, bad = G.read_list(rows)
    assert [n for n, _ in items] == [1] and bad == [2] and len(items[0][1]) == 5
    assert G.read_list(Path(w["home"]) / "none.md") == ([], [])


def test_read_list_too_big(G, tmp_path):
    p = tmp_path / "tools.md"
    p.write_bytes(b"#" * (256 * 1024 + 1))
    with pytest.raises(G.GrownError) as e:
        G.read_list(p)
    assert str(e.value) == "읽지 못함: tools.md"
    p.write_bytes(b"\xff\xfe")
    with pytest.raises(G.GrownError):
        G.read_list(p)
    d = tmp_path / "rows.md"
    d.mkdir()
    with pytest.raises(G.GrownError):
        G.read_list(d)


def test_append_list_newline_and_mode(G, tmp_path):
    w = world(tmp_path)
    p = Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md"
    G.append_list(p, [tool_line(G)])
    assert p.read_text(encoding="utf-8") == tool_line(G) + "\n"
    assert (p.stat().st_mode & 0o777) == 0o600 and (p.parent.stat().st_mode & 0o777) == 0o700
    p.write_text("# 끝 줄바꿈 없음", encoding="utf-8")
    G.append_list(p, [tool_line(G), tool_line(G, name="example-draft")])
    assert p.read_text(encoding="utf-8").split("\n")[0:1] == ["# 끝 줄바꿈 없음"]
    items, bad = G.read_list(p)
    assert len(items) == 2 and bad == []


# ---------- 이름 ----------

def _check(G, w, name, **kw):
    return G.check_name(name, w["home"], w["env"], str(w["proj"]), KIT, **kw)


def test_name_24(G, tmp_path):
    w = world(tmp_path)
    ok = "a" * 10 + "-" + "b" * 12
    assert len(ok) == 23 and _check(G, w, ok) is None
    why = _check(G, w, "a" * 10 + "-" + "b" * 13)
    assert why == "이름의 꼴이 아니다(소문자 · 숫자 · 붙임표 · 23자 · 조각 20자)"
    assert _check(G, w, "Example") == why and _check(G, w, "-x") == why and _check(G, w, "") == why


def test_name_part_21(G, tmp_path):
    w = world(tmp_path)
    assert _check(G, w, "a" * 20) is None
    assert _check(G, w, "a" * 21) == "이름의 꼴이 아니다(소문자 · 숫자 · 붙임표 · 23자 · 조각 20자)"


def test_name_guide(G, tmp_path):
    w = world(tmp_path)
    for name in ("seek", "make", "start", "check", "find", "doctor", "result"):
        assert _check(G, w, name) == "꾸러미의 안내 이름과 같다"


def test_name_made(G, tmp_path):
    w = world(tmp_path)
    for name in ("made", "found"):
        assert _check(G, w, name) == "선반이 쓰는 이름이다"


def test_name_tool_id(G, tmp_path):
    w = world(tmp_path)
    ids = [t["id"] for t in json.loads((KIT / "tools.json").read_text(encoding="utf-8"))["tools"]]
    assert ids
    for tid in ids:
        assert _check(G, w, tid) == "꾸러미의 도구 이름과 같다", tid


def test_name_existing(G, tmp_path):
    w = world(tmp_path)
    put_list(w, "tools.md", [tool_line(G, state="내려 둠")])
    assert _check(G, w, "example-notes") == "이미 있는 자란 도구의 이름이다"
    assert _check(G, w, "example-notes", replace=True) is None
    assert _check(G, w, "example-notes", replace=True, sort="만든 스킬") == "이미 있는 자란 도구의 이름이다"
    assert _check(G, w, "example-other") is None


def test_name_has_project_name(G, tmp_path):
    w = world(tmp_path)
    assert w["proj"].name == "workdir"
    assert _check(G, w, "workdir-notes") == "이 자리의 이름(홈 · 프로젝트 · 저장소)이 든다"
    assert _check(G, w, "example-fakehome") == "이 자리의 이름(홈 · 프로젝트 · 저장소)이 든다"
    assert _check(G, w, "example-notes") is None


# ---------- 폴더 지문 ----------

def test_print_symlink(G, tmp_path):
    d = write_skill(tmp_path / "d", {"SKILL.md": "x\n"})
    os.symlink(str(d / "SKILL.md"), str(d / "link.md"))
    with pytest.raises(G.GrownError) as e:
        G.disk_entries(d)
    assert str(e.value) == "심볼릭 링크가 있다: link.md"
    d2 = write_skill(tmp_path / "d2", {"SKILL.md": "x\n"})
    os.symlink(str(d), str(d2 / "sub"))
    with pytest.raises(G.GrownError) as e:
        G.disk_entries(d2)
    assert str(e.value) == "심볼릭 링크가 있다: sub"


def test_print_git_folder(G, tmp_path):
    d = write_skill(tmp_path / "d", {"SKILL.md": "x\n", "sub/.git/HEAD": "ref: x\n"})
    with pytest.raises(G.GrownError) as e:
        G.disk_entries(d)
    assert str(e.value) == "하위 저장소(.git)가 있다"
    d2 = write_skill(tmp_path / "d2", {"SKILL.md": "x\n", ".git": "gitdir: /x\n"})
    with pytest.raises(G.GrownError) as e:
        G.disk_entries(d2)
    assert str(e.value) == "하위 저장소(.git)가 있다"


def test_print_empty(G, tmp_path):
    d = tmp_path / "empty"
    d.mkdir()
    (d / "sub").mkdir()
    with pytest.raises(G.GrownError) as e:
        G.disk_entries(d)
    assert str(e.value) == "파일이 없다"


def test_print_bytes_order(G, tmp_path):
    d = write_skill(tmp_path / "d", {"a.md": "1\n", "B.md": "2\n"})
    entries, files = G.disk_entries(d)
    assert [p for p, _ in entries] != [] and G.fingerprint(entries) == G.fingerprint(list(reversed(entries)))
    assert sorted(p for p, _ in entries) == [b"B.md", b"a.md"]
    manual = __import__("hashlib").sha256()
    for p, dig in sorted(entries):
        manual.update(p + b"\0" + dig.encode("ascii") + b"\n")
    assert G.fingerprint(entries) == manual.hexdigest() and len(G.fingerprint(entries)) == 64


def test_print_line_endings_differ(G, tmp_path):
    a = write_skill(tmp_path / "a", {"SKILL.md": b"x\ny\n"})
    b = write_skill(tmp_path / "b", {"SKILL.md": b"x\r\ny\r\n"})
    assert G.fingerprint(G.disk_entries(a)[0]) != G.fingerprint(G.disk_entries(b)[0])


def test_print_exec_bit_same(G, tmp_path):
    a = write_skill(tmp_path / "a", {"SKILL.md": b"x\n", "run.md": b"y\n"})
    b = write_skill(tmp_path / "b", {"SKILL.md": b"x\n", "run.md": b"y\n"})
    os.chmod(str(b / "run.md"), 0o755)
    ea, fa = G.disk_entries(a)
    eb, fb = G.disk_entries(b)
    assert G.fingerprint(ea) == G.fingerprint(eb)
    assert {r: x for r, _d, x in fa}["run.md"] is False and {r: x for r, _d, x in fb}["run.md"] is True


def test_tree_and_disk_same_print(G, tmp_path):
    d = write_skill(tmp_path / "d", {"SKILL.md": "x\n", "sub/two.md": "둘\n"})
    entries, files = G.disk_entries(d)
    blobs = [(os.fsencode(rel), "100644", data) for rel, data, _x in files]
    assert G.fingerprint(G.tree_entries(blobs)) == G.fingerprint(entries)
    assert G.fingerprint(G.tree_entries([(r, "100755", dt) for r, _m, dt in blobs])) == G.fingerprint(entries)
    with pytest.raises(G.GrownError) as e:
        G.tree_entries([(b"l.md", "120000", b"x")])
    assert str(e.value) == "심볼릭 링크가 있다: l.md"
    with pytest.raises(G.GrownError) as e:
        G.tree_entries([(b"m", "160000", b"")])
    assert str(e.value) == "하위 모듈이 있다: m"


def test_path_ok_rejects(G):
    for raw in (b"../x", b"/x", b"a\\b", b"a\x01b", b"a\x7fb", b"\xff\xfe", b"a//b", b"a/./b", b"a/", b"", b".", b"a/.."):
        assert G.path_ok(raw) is not None, raw
    for raw in (b"SKILL.md", b"sub/a.md", "가/나.md".encode("utf-8"), b".hidden/x"):
        assert G.path_ok(raw) is None, raw


# ---------- 글만 ----------

def test_text_only_ok(G):
    ok, reasons = G.text_only(skill_files(), G.ALLOWED_MADE)
    assert ok is True and reasons == []
    ok, reasons = G.text_only(skill_files(front=FRONT_FOUND), G.ALLOWED_FOUND)
    assert ok is True and reasons == []
    ok, reasons = G.text_only(skill_files(front=FRONT_FOUND), G.ALLOWED_MADE)
    assert ok is False and any("license" in r for r in reasons)


@pytest.mark.parametrize("key", ["allowed-tools", "hooks", "model", "when_to_use", "argument-hint", "disable-model-invocation",
                                 "user-invocable", "compatibility", "metadata"])
def test_text_only_front_each(G, key):
    front = "---\nname: example-notes\ndescription: 지어낸 설명\n%s: x\n---\n" % key
    ok, reasons = G.text_only(skill_files(front=front), G.ALLOWED_FOUND)
    assert ok is False
    assert "SKILL.md:4 머리말 칸 「%s」은 받지 않는다" % key in reasons


def test_text_only_front_shapes(G):
    ok, reasons = G.text_only(skill_files(front="name: x\n"), G.ALLOWED_MADE)
    assert ok is False and "SKILL.md:1 머리말이 없다" in reasons
    ok, reasons = G.text_only(skill_files(front="---\nname: x\n"), G.ALLOWED_MADE)
    assert "SKILL.md:1 머리말이 닫히지 않았다" in reasons
    ok, reasons = G.text_only(skill_files(front="---\nname: x\n- 목록\n---\n"), G.ALLOWED_MADE)
    assert "SKILL.md:3 머리말 줄의 꼴을 모른다" in reasons
    ok, reasons = G.text_only([("a.md", b"x\n", False)], G.ALLOWED_MADE)
    assert "SKILL.md 없음" in reasons


def _front_check(G, front, allowed=None, body="본문\n"):
    return G.text_only(skill_files(front=front, body=body), allowed or G.ALLOWED_FOUND)


def test_text_only_front_all_indented(G):
    ok, reasons = G.text_only([("SKILL.md", b"---\n  name: x\n  allowed-tools: Bash\n  hooks: {}\n---\nbody\n", False)], G.ALLOWED_FOUND)
    assert ok is False
    for n in (2, 3, 4):
        assert "SKILL.md:%d 머리말 줄의 꼴을 모른다" % n in reasons


def test_text_only_front_tab_indented(G):
    ok, reasons = _front_check(G, "---\n\tname: x\n\thooks: {}\n---\n")
    assert ok is False and "SKILL.md:2 머리말 줄의 꼴을 모른다" in reasons and "SKILL.md:3 머리말 줄의 꼴을 모른다" in reasons


def test_text_only_front_indented_first(G):
    ok, reasons = _front_check(G, "---\n  hooks: {}\nname: example-notes\ndescription: 설명\n---\n")
    assert ok is False and reasons == ["SKILL.md:2 머리말 줄의 꼴을 모른다"]
    ok, reasons = _front_check(G, "---\n# 열 0 글\n  hooks: {}\nname: x\n---\n")
    assert ok is False and reasons == ["SKILL.md:3 머리말 줄의 꼴을 모른다"]


@pytest.mark.parametrize("mark", ["|", ">", ">-", "|+", "|2", ">-2", "|2-"])
def test_text_only_front_block_scalar_ok(G, mark):
    front = "---\nname: example-notes\ndescription: %s\n  첫 줄\n  allowed-tools: Bash\n\n  hooks: {}\n---\n" % mark
    ok, reasons = _front_check(G, front)
    assert ok is True and reasons == [], reasons


def test_text_only_front_empty_value_then_indented_ok(G):
    ok, reasons = _front_check(G, "---\nname: example-notes\ndescription:\n  설명이 아래로 이어진다\n  hooks: {}\n---\n")
    assert ok is True and reasons == []


def test_text_only_front_quoted_bar_is_not_block(G):
    ok, reasons = _front_check(G, '---\nname: example-notes\ndescription: "|"\n  hooks: {}\n---\n')
    assert ok is False and reasons == ["SKILL.md:4 머리말 줄의 꼴을 모른다"]


def test_text_only_front_continuation(G):
    ok, reasons = _front_check(G, "---\nname: example-notes\ndescription: 설명 http://example.org/x\n  이어 쓴 줄 https://example.org/y\n---\n")
    assert ok is True and reasons == []
    ok, reasons = _front_check(G, "---\nname: example-notes\ndescription: 설명\n  hooks: {}\n---\n")
    assert ok is False and reasons == ["SKILL.md:4 머리말 줄의 꼴을 모른다"]
    ok, reasons = _front_check(G, "---\nname: example-notes\ndescription: 설명\n  끝이 콜론:\n---\n")
    assert ok is False and reasons == ["SKILL.md:4 머리말 줄의 꼴을 모른다"]


def test_text_only_front_col0_still_checked(G):
    ok, reasons = _front_check(G, "---\nname: example-notes\n# 주석: 열 0\n  # 들여: 쓴 글\ndescription: |\n  hooks: {}\nmodel: x\n---\n")
    assert ok is False
    assert reasons == ["SKILL.md:4 머리말 줄의 꼴을 모른다", "SKILL.md:7 머리말 칸 「model」은 받지 않는다"]


def test_front_value_ignores_indented(G):
    text = "---\nname: example-notes\ndescription: |\n  name: other\n---\n"
    assert G.front_value(text, "name") == "example-notes"
    assert G.front_value("---\n  name: x\n---\n", "name") is None


@pytest.mark.parametrize("rel", ["sub/SKILL.md", "sub/skill.md", "a/b/Skill.MD", "skill.md"])
def test_text_only_skill_md_outside_root(G, rel):
    ok, reasons = G.text_only(skill_files(extra={rel: FRONT_OK + "x\n"}), G.ALLOWED_MADE)
    assert ok is False and "%s SKILL.md는 폴더 뿌리에 하나만 둔다" % rel in reasons


def test_text_only_skill_md_root_alone_ok(G):
    ok, reasons = G.text_only(skill_files(extra={"sub/notes.md": "x\n", "skills.md": "x\n"}), G.ALLOWED_MADE)
    assert ok is True and reasons == []


def test_text_only_bang_head(G):
    ok, reasons = G.text_only(skill_files(body="!`ls`\n"), G.ALLOWED_MADE)
    assert ok is False and "SKILL.md:5 셸 주입(!`)" in reasons


def test_text_only_bang_after_space(G):
    ok, reasons = G.text_only(skill_files(body="먼저 !`ls` 를\n"), G.ALLOWED_MADE)
    assert ok is False and any("셸 주입(!`)" in r for r in reasons)


def test_text_only_bang_fence(G):
    ok, reasons = G.text_only(skill_files(body="```!\nls\n```\n"), G.ALLOWED_MADE)
    assert ok is False and "SKILL.md:5 셸 주입 울타리" in reasons
    ok, reasons = G.text_only(skill_files(body="   ~~~!\nls\n~~~\n"), G.ALLOWED_MADE)
    assert ok is False and any("셸 주입 울타리" in r for r in reasons)


@pytest.mark.parametrize("body", ["    ```!\nls\n```\n", "- ```!\nls\n", "1. ~~~!\nls\n", "> ```!\nls\n", "~~~~!\nls\n",
                                  "````!\nls\n", "      ```!\nls\n", "\t```!\nls\n", "앞 글 ```!ls\n"])
def test_text_only_bang_fence_anywhere(G, body):
    ok, reasons = G.text_only(skill_files(body=body), G.ALLOWED_MADE)
    assert ok is False and "SKILL.md:5 셸 주입 울타리" in reasons, body


@pytest.mark.parametrize("body", ["문의 a!b.example\n", "``!`\n", "~~ ~!\n", "```\nls\n```\n", "좋다!\n"])
def test_text_only_bang_fence_not_over_caught(G, body):
    ok, reasons = G.text_only(skill_files(body=body), G.ALLOWED_MADE)
    assert not any("울타리" in r for r in reasons), body


def test_text_only_bang_after_letter(G):
    ok, reasons = G.text_only(skill_files(body="좋다!`x`\n놀랍다!\n"), G.ALLOWED_MADE)
    assert ok is True and reasons == []


def test_text_only_at_ref(G):
    ok, reasons = G.text_only(skill_files(body="@docs/x.md 를 본다\n"), G.ALLOWED_MADE)
    assert ok is False and "SKILL.md:5 @ 파일 참조" in reasons
    ok, reasons = G.text_only(skill_files(extra={"notes.txt": "see @~/x\n"}), G.ALLOWED_MADE)
    assert ok is False and "notes.txt:1 @ 파일 참조" in reasons


def test_text_only_mail(G):
    ok, reasons = G.text_only(skill_files(body="문의: a@b.example\n"), G.ALLOWED_MADE)
    assert ok is True and reasons == []


def test_text_only_script(G):
    ok, reasons = G.text_only(skill_files(extra={"run.py": "print(1)\n"}), G.ALLOWED_MADE)
    assert ok is False and "run.py 글 파일이 아니다" in reasons
    ok, reasons = G.text_only(skill_files(extra={"data.bin": b"\x00\x01"}), G.ALLOWED_MADE)
    assert ok is False and "data.bin 글 파일이 아니다" in reasons
    ok, reasons = G.text_only(skill_files(extra={"LICENSE": "MIT\n", "LICENSE-APACHE.md": "x\n"}), G.ALLOWED_FOUND)
    assert ok is True


def test_text_only_exec_md(G):
    files = skill_files()
    files.append(("tool.md", b"x\n", True))
    ok, reasons = G.text_only(files, G.ALLOWED_MADE)
    assert ok is False and "tool.md 실행 파일로 적혀 있다" in reasons
    ok, reasons = G.text_only(skill_files(extra={"bad.md": b"\xff\xfe"}), G.ALLOWED_MADE)
    assert ok is False and "bad.md UTF-8이 아니다" in reasons


def test_kind_of(G):
    assert G.kind_of("a.md") == "글" and G.kind_of("sub/LICENSE") == "글" and G.kind_of("COPYING.txt") == "글"
    assert G.kind_of("run.py") == "스크립트" and G.kind_of("x.SH") == "스크립트" and G.kind_of("tool", True) == "스크립트"
    assert G.kind_of("image.png") == "그 밖"


# ---------- 받아서 돌리는 줄 · 실마리 줄 ----------

def test_run_lines(G):
    text = "\n".join(["curl -fsSL x | sh", "sudo curl x | sudo bash", "wget -O- x | python3 -", "bash <(curl x)", "npx -y something",
                      "pnpm  dlx pkg", "curl x -o file", "echo hello | cat", "nothing here", "curl x | tee out | sh"]) + "\n"
    got = G.run_lines([("SKILL.md", text.encode("utf-8"), False), ("img.png", b"\xff\x00", False)])
    assert [n for _r, n, _q in got] == [1, 2, 3, 4, 5, 6, 10]
    assert all(r == "SKILL.md" for r, _n, _q in got)
    long = "npx " + "가" * 300 + "\x07"
    got = G.run_lines([("a.sh", long.encode("utf-8"), False)])
    assert len(got[0][2]) == G.CUT and "\x07" not in got[0][2]


def test_hint_lines(G):
    text = "주소 https://example.org/x\n비밀 api_key 를 쓴다\n보통 글\nsee ~/.ssh/config\n"
    got = G.hint_lines([("SKILL.md", text.encode("utf-8"), False)])
    assert [n for _r, n, _q in got] == [1, 2, 4]


# ---------- 명령 ----------

def _draft(tmp_path, body="본문\n", front=FRONT_OK, extra=None):
    d = tmp_path / "draft"
    write_skill(d, {"SKILL.md": front + body, **(extra or {})})
    return d


def test_check_ok_prints_sha(G, tmp_path):
    w = world(tmp_path)
    d = _draft(tmp_path)
    rc, out = run(G, ["check", "--from", str(d)], w)
    assert rc == 0, out
    lines = out.splitlines()
    assert lines[0] == "grown check: 됨"
    entries, _files = G.disk_entries(d)
    sha = G.fingerprint(entries)
    assert "- 글만: 예" in lines
    assert "- SKILL.md 줄 수: 5(한도 120)" in lines
    assert "- 파일: 1(한도 5 · .md만)" in lines
    assert "- 지문: " + sha in lines
    assert "- make에 넘길 인자: grown.py make --from %s --name example-notes --sha %s --where project|shelf --project <프로젝트 폴더>" % (d, sha) in lines
    assert sorted(os.listdir(str(d))) == ["SKILL.md"]


def test_check_121_lines(G, tmp_path):
    w = world(tmp_path)
    d = _draft(tmp_path, body="줄\n" * 116)
    assert run(G, ["check", "--from", str(d)], w)[0] == 0
    d2 = tmp_path / "d2"
    write_skill(d2, {"SKILL.md": FRONT_OK + "줄\n" * 117})
    rc, out = run(G, ["check", "--from", str(d2)], w)
    assert rc == 1
    assert out.splitlines()[0] == "grown check: 거절 — 만든 스킬의 꼴이 아니다"
    assert "- SKILL.md가 120줄을 넘는다(121줄)" in out.splitlines()


def test_check_six_files(G, tmp_path):
    w = world(tmp_path)
    d = _draft(tmp_path, extra={"n%d.md" % k: "x\n" for k in range(4)})
    assert run(G, ["check", "--from", str(d)], w)[0] == 0
    d2 = tmp_path / "six"
    write_skill(d2, {"SKILL.md": FRONT_OK + "x\n", **{"n%d.md" % k: "x\n" for k in range(5)}})
    rc, out = run(G, ["check", "--from", str(d2)], w)
    assert rc == 1 and "- 파일이 5개를 넘는다" in out.splitlines()
    d3 = _draft(tmp_path / "x", extra={"run.py": "x\n"})
    rc, out = run(G, ["check", "--from", str(d3)], w)
    assert rc == 1 and "- .md가 아닌 파일: run.py" in out.splitlines()


def test_check_third_front(G, tmp_path):
    w = world(tmp_path)
    d = _draft(tmp_path, front="---\nname: example-notes\ndescription: 설명\nlicense: MIT\n---\n")
    rc, out = run(G, ["check", "--from", str(d)], w)
    assert rc == 1 and any("머리말 칸 「license」은 받지 않는다" in l for l in out.splitlines())
    d2 = tmp_path / "nm"
    write_skill(d2, {"SKILL.md": "---\ndescription: 설명\n---\n본문\n"})
    rc, out = run(G, ["check", "--from", str(d2)], w)
    assert rc == 1 and "- 머리말에 name이 없다" in out.splitlines()


def test_check_usage_and_missing(G, tmp_path):
    w = world(tmp_path)
    rc, out = run(G, ["check"], w)
    assert rc == 2 and out.splitlines()[0] == "grown check: 거절 — 쓰는 법이 틀렸다" and out.splitlines()[1] == G.USAGE
    rc, out = run(G, ["check", "--from", str(tmp_path / "nope")], w)
    assert rc == 1 and out.splitlines()[0].startswith("grown check: 거절")


def _check_refusal(G, w, src):
    rc, out = run(G, ["check", "--from", str(src)], w)
    lines = out.splitlines()
    assert rc == 1, out
    assert lines[0] == "grown check: 거절 — 만든 스킬의 꼴이 아니다"
    assert len(lines) >= 2 and all(l.startswith("- ") for l in lines[1:])
    return lines


def test_check_refusal_shape_missing_folder(G, tmp_path):
    lines = _check_refusal(G, world(tmp_path), tmp_path / "nope")
    assert lines[1] == "- 초안 폴더가 없다"


def test_check_refusal_shape_symlink_draft(G, tmp_path):
    if not hasattr(os, "symlink"):
        pytest.skip("symlink 없음")
    d = _draft(tmp_path)
    link = tmp_path / "lnk"
    os.symlink(str(d), str(link))
    assert _check_refusal(G, world(tmp_path), link)[1] == "- 초안이 심볼릭 링크다"


def test_check_refusal_shape_big_file(G, tmp_path):
    d = _draft(tmp_path, extra={"big.md": "가" * (256 * 1024)})
    assert "- 256 KiB를 넘는 파일: big.md" in _check_refusal(G, world(tmp_path), d)


def test_check_refusal_shape_many_files(G, tmp_path):
    d = _draft(tmp_path, extra={"n%02d.md" % k: "x\n" for k in range(G.MAX_FILES)})
    assert "- 파일이 %d개를 넘는다" % G.MAX_FILES in _check_refusal(G, world(tmp_path), d)


def test_check_refusal_shape_empty_and_link_inside(G, tmp_path):
    d = tmp_path / "empty"
    d.mkdir()
    assert _check_refusal(G, world(tmp_path), d)[1] == "- 파일이 없다"
    if hasattr(os, "symlink"):
        d2 = _draft(tmp_path / "x")
        os.symlink("SKILL.md", str(d2 / "alias.md"))
        assert _check_refusal(G, world(tmp_path), d2)[1] == "- 심볼릭 링크가 있다: alias.md"


def test_check_refusal_shape_unreadable_file(G, tmp_path):
    d = _draft(tmp_path, extra={"locked.md": "x\n"})
    locked = d / "locked.md"
    os.chmod(str(locked), 0)
    try:
        try:
            locked.read_bytes()
        except OSError:
            pass
        else:
            pytest.skip("권한을 바꿔도 읽힌다(root 따위)")
        lines = _check_refusal(G, world(tmp_path), d)
        assert "- 읽을 수 없는 파일: locked.md" in lines
    finally:
        os.chmod(str(locked), 0o644)


def test_check_skill_md_below_root(G, tmp_path):
    d = _draft(tmp_path, extra={"sub/SKILL.md": FRONT_OK + "x\n"})
    assert "- sub/SKILL.md SKILL.md는 폴더 뿌리에 하나만 둔다" in _check_refusal(G, world(tmp_path), d)


def test_disk_entries_stops_when_too_many(G, tmp_path, monkeypatch):
    d = tmp_path / "wide"
    for k in range(3):
        for j in range(G.MAX_FILES):
            write_skill(d / ("d%d" % k), {"f%02d.md" % j: "x\n"})
    seen = []
    real = G.path_ok
    monkeypatch.setattr(G, "path_ok", lambda raw: seen.append(raw) or real(raw))
    with pytest.raises(G.GrownError) as e:
        G.disk_entries(d)
    assert str(e.value) == "파일이 %d개를 넘는다" % G.MAX_FILES
    assert len(seen) <= G.MAX_FILES + 1, len(seen)


def test_main_arg_rules(G, tmp_path):
    w = world(tmp_path)
    for argv in (["list", "--project"], ["list", "--project", "a", "--project", "b"], ["list", "--bogus", "x"], ["list", "x"],
                 ["zzz"], ["list", "--project", "--x"]):
        rc, out = run(G, argv, w)
        assert rc == 2, argv
        assert out.splitlines()[-1] == G.USAGE
    rc, out = run(G, ["list"], w, now="2026-13-40")
    assert rc == 2
    rc, out = run(G, ["list"], w, now="2026-12-03 09:00:00Z")
    assert rc == 0
    assert run(G, [], w) == (0, "")


@pytest.mark.parametrize("cmd", ["zzz", "fetch", "put", "on", "drop", "make", "row"])
def test_main_unknown_or_not_yet_command_line(G, tmp_path, cmd):
    rc, out = run(G, [cmd, "--name", "example-notes"], world(tmp_path))
    assert rc == 2
    assert out.splitlines() == ["grown %s: 거절 — 쓰는 법이 틀렸다" % cmd, G.USAGE]


def test_main_odd_first_word_has_no_name(G, tmp_path):
    for first in ("--help", "x" * 40, "a b", "가"):
        rc, out = run(G, [first], world(tmp_path))
        assert rc == 2 and out.splitlines() == ["grown: 거절 — 쓰는 법이 틀렸다", G.USAGE], first


def test_main_no_home(G, tmp_path):
    w = world(tmp_path)
    rc, out = run(G, ["list"], w, env={"PATH": "/usr/bin"})
    assert rc == 1 and out.splitlines()[0] == "grown list: 멈춤 — 홈 폴더를 찾지 못함"


def test_list_empty_world(G, tmp_path):
    w = world(tmp_path)
    rc, out = run(G, ["list", "--project", str(w["proj"])], w)
    assert rc == 0
    lines = out.splitlines()
    assert lines[0] == "grown list: 됨"
    assert lines[lines.index("## 자란 도구") + 1] == "- 없음"
    assert lines[lines.index("## 자란 줄") + 1] == "- 없음"
    assert lines[lines.index("## 신호") + 1] == "- 없음"
    assert lines[lines.index("## 꼴이 깨진 줄") + 1] == "- 없음"
    assert not (Path(w["home"]) / ".devkit-grow").exists()


def test_list_shows_tools_and_rows(G, tmp_path):
    w = world(tmp_path)
    put_list(w, "tools.md", [tool_line(G, when="2026-12-01 09:00:00Z"), tool_line(G, when="2026-12-02 09:00:00Z", state="내려 둠"),
                             tool_line(G, name="example-draft", sort="만든 스킬")])
    put_list(w, "rows.md", [row_line(G, state="시험 중"), row_line(G, at="줄 3", tool="example-draft", state="씀", when="2026-12-02 09:00:00Z"),
                            row_line(G, at="줄 3", tool="example-draft", state="내려 둠", when="2026-12-03 09:00:00Z"),
                            row_line(G, at="-", tool="example-draft", state="그대로", why="-")])
    rc, out = run(G, ["list", "--project", str(w["proj"])], w)
    assert rc == 0, out
    lines = out.splitlines()
    assert any(l.startswith("- example-notes | 찾은 스킬 | 내려 둠 | 이 프로젝트: ") for l in lines)
    assert any(l.startswith("- example-draft | 만든 스킬 | 씀 | 이 프로젝트: ") for l in lines)
    assert "- 줄 2 | example-notes | 시험 중 | -" in lines
    assert "- - | example-draft | 그대로 | -" in lines
    assert not any(l.startswith("- 줄 3 |") for l in lines)


def test_list_shows_bad_line(G, tmp_path):
    w = world(tmp_path)
    put_list(w, "tools.md", [tool_line(G), "- 깨진 줄", "# 주석", "", "또 깨짐"])
    put_list(w, "rows.md", ["- 깨짐"])
    rc, out = run(G, ["list", "--project", str(w["proj"])], w)
    assert rc == 0
    lines = out.splitlines()
    assert "- tools.md 2번째 줄" in lines and "- tools.md 5번째 줄" in lines and "- rows.md 1번째 줄" in lines
    assert not any("깨진 줄" in l and l.startswith("- 깨진") for l in lines)


def test_list_unreadable_file(G, tmp_path):
    w = world(tmp_path)
    p = put_list(w, "tools.md", [tool_line(G)])
    p.write_bytes(b"\xff\xfe\xfd")
    rc, out = run(G, ["list", "--project", str(w["proj"])], w)
    assert rc == 0
    lines = out.splitlines()
    assert lines[lines.index("## 자란 도구") + 1] == "- 읽지 못함(tools.md)"
    assert lines[lines.index("## 꼴이 깨진 줄") + 1] == "- 없음"


def test_lines_hold_no_path(G, tmp_path):
    w = world(tmp_path)
    for text in (tool_line(G), row_line(G)):
        assert str(w["home"]) not in text and "/" not in text.split(" | ")[0]


# ---------- 머리말 안의 줄을 가르는 글자 · 제어 글자(묶음 ② 판정 I) ----------

SPLIT_REASON = "SKILL.md:%d 머리말에 줄을 가르는 글자나 제어 글자가 있다"


def raw_md(raw):
    return [("SKILL.md", raw, False)]


BARE_FORMS = {
    "bare-cr": (b"---\nname: example-notes\ndescription: a\rb\n---\n\xeb\xb3\xb8\xeb\xac\xb8\n", 3),
    "bare-cr-in-block": (b"---\nname: example-notes\ndescription: |\n  one\r  two\n---\n\xeb\xb3\xb8\xeb\xac\xb8\n", 4),
    "nel": ("---\nname: example-notes\ndescription: a\u0085b\n---\n본문\n".encode("utf-8"), 3),
    "line-sep": ("---\nname: example-notes\ndescription: a b\n---\n본문\n".encode("utf-8"), 3),
    "form-feed": (b"---\nname: example-notes\ndescription: a\x0cb\n---\n\xeb\xb3\xb8\xeb\xac\xb8\n", 3),
}


@pytest.mark.parametrize("form", sorted(BARE_FORMS))
def test_text_only_front_split_chars_rejected(G, form):
    raw, n = BARE_FORMS[form]
    ok, reasons = G.text_only(raw_md(raw), G.ALLOWED_FOUND)
    assert ok is False
    assert SPLIT_REASON % n in reasons
    assert reasons.count(SPLIT_REASON % n) == 1


def test_text_only_front_split_chars_made_too(G):
    raw, n = BARE_FORMS["bare-cr"]
    ok, reasons = G.text_only(raw_md(raw), G.ALLOWED_MADE)
    assert ok is False and SPLIT_REASON % n in reasons


def test_text_only_front_split_chars_once_per_line_and_per_line_number(G):
    raw = b"---\nname: example-notes\ndescription: a\rb\x0cc\nlicense: m\x01\n---\nbody\n"
    ok, reasons = G.text_only(raw_md(raw), G.ALLOWED_FOUND)
    assert reasons.count(SPLIT_REASON % 3) == 1 and reasons.count(SPLIT_REASON % 4) == 1


def test_text_only_front_crlf_accepted(G):
    raw = b"---\r\nname: example-notes\r\ndescription: a\r\n---\r\n\xeb\xb3\xb8\xeb\xac\xb8\r\n"
    ok, reasons = G.text_only(raw_md(raw), G.ALLOWED_FOUND)
    assert ok is True and reasons == []


def test_text_only_front_tab_in_value_accepted(G):
    raw = b"---\nname: example-notes\ndescription: a\tb\n---\nbody\n"
    ok, reasons = G.text_only(raw_md(raw), G.ALLOWED_FOUND)
    assert ok is True and reasons == []


def test_text_only_body_bare_cr_not_this_reason(G):
    raw = b"---\nname: example-notes\ndescription: a\n---\nbody\rtwo\x0c\n"
    ok, reasons = G.text_only(raw_md(raw), G.ALLOWED_FOUND)
    assert ok is True and reasons == []


def test_text_only_split_chars_outside_front_not_flagged_in_other_files(G):
    files = raw_md(b"---\nname: example-notes\ndescription: a\n---\nbody\n") + [("notes.md", b"a\rb\n", False)]
    ok, reasons = G.text_only(files, G.ALLOWED_FOUND)
    assert ok is True and reasons == []


# ---------- append_list는 다 쓸 때까지 쓴다(묶음 ② 판정 O) ----------

def test_append_list_writes_until_done(G, tmp_path, monkeypatch):
    w = world(tmp_path)
    p = Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md"
    real_write = os.write
    calls = []

    def three_at_a_time(fd, data):
        calls.append(len(data))
        return real_write(fd, bytes(data)[:3])

    lines = [tool_line(G), tool_line(G, name="example-draft")]
    with monkeypatch.context() as m:
        m.setattr(G.os, "write", three_at_a_time)
        G.append_list(p, lines)
    assert len(calls) > 3
    assert p.read_text(encoding="utf-8") == "".join(l + "\n" for l in lines)
    items, bad = G.read_list(p)
    assert len(items) == 2 and bad == []


def test_append_list_zero_write_raises(G, tmp_path, monkeypatch):
    w = world(tmp_path)
    p = Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md"
    with monkeypatch.context() as m:
        m.setattr(G.os, "write", lambda fd, data: 0)
        with pytest.raises(OSError):
            G.append_list(p, [tool_line(G)])
