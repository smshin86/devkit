"""grown.py make 시험. 초안은 tmp_path 아래(프로젝트 폴더 밖) · claude는 가짜뿐이다 —
망 · 진짜 claude · 진짜 홈 · 진짜 설정 폴더에 닿지 않는다."""
import os
import stat
import sys
from pathlib import Path

import pytest

import grownkit
from grownkit import claude_calls, claude_fail, fake_claude, read_json_file, run, tool_cells, world, write_skill

sys.dont_write_bytecode = True

NAME = "example-draft"
KEY = "made@devkit-shelf"
MADE_DESC = "이 PC에서 만든 스킬"
HEAD = "---\nname: example-draft\ndescription: 지어낸 설명\n---\n"
DRAFT_MD = HEAD + "본문 하나\n"
NOW = "2026-12-02 10:00:00Z"
NOW2 = "2026-12-03 10:00:00Z"
RELOAD = "이 대화에서 쓰려면 `/reload-plugins`를 친다"
LEFT_DECL = "- 남은 것: 이 프로젝트의 로컬 설정에 선반 선언 줄(마켓은 빼지 않는다)"
LEFT_MARKET = "- 남은 것: 이 PC의 마켓 등록(devkit-shelf — 마켓은 빼지 않는다)"
LEFT_DRAFT = "- 초안 폴더에 다른 것이 남아 지우지 않았다"
USAGE_HEAD = "쓰는 법: grown.py"


@pytest.fixture
def G():
    with grownkit.loaded() as mod:
        yield mod


@pytest.fixture(autouse=True)
def never_remove(tmp_path):
    """모든 시험의 끝에서: 가짜 claude의 기록에 `remove`가 없다(마켓을 빼는 길은 어디에도 없다)."""
    yield
    for args, _cwd in claude_calls(tmp_path):
        assert "remove" not in args, args


class Case(object):
    pass


def sha_of(G, folder):
    return G.fingerprint(G.disk_entries(folder)[0])


def setup(G, tmp_path, files=None, name=NAME, fail=()):
    c = Case()
    c.G = G
    c.tmp = tmp_path
    c.w = world(tmp_path)
    c.claude = fake_claude(tmp_path, c.w, fail)
    c.home = Path(c.w["home"])
    c.proj = Path(c.w["proj"])
    c.shelf = c.home / ".devkit-grow" / "shelf"
    c.tools = c.home / ".devkit-grow" / "tools" / "tools.md"
    c.draft = tmp_path / "drafts" / name
    write_skill(c.draft, files if files is not None else {"SKILL.md": DRAFT_MD})
    c.sha = sha_of(G, c.draft)
    return c


def make_argv(c, where="shelf", extra=(), name=NAME, sha=None, src=None, project=None):
    return ["make", "--from", str(src or c.draft), "--name", name, "--sha", sha or c.sha, "--where", where,
            "--project", str(project or c.proj)] + list(extra)


def make(c, where="shelf", extra=(), now=NOW, **kw):
    return run(c.G, make_argv(c, where, extra, **kw), c.w, claude=c.claude, now=now)


def tool_lines(c):
    return [l for l in c.tools.read_text(encoding="utf-8").splitlines() if l.startswith("- ")]


def cells_of(line):
    return tuple(line[2:].split(" | "))


def project_skill(c, name=NAME):
    return c.proj / ".claude" / "skills" / name


def with_lines(n):
    """머리말을 넣어 파일 전체가 n줄인 SKILL.md."""
    body = "".join("줄 %d\n" % i for i in range(n - 4))
    text = HEAD + body
    assert len(text.split("\n")) - 1 == n
    return text


def untouched(c):
    assert c.draft.is_dir() and (c.draft / "SKILL.md").is_file()
    assert not c.shelf.exists() and not c.tools.exists() and claude_calls(c.tmp) == []
    assert not (c.proj / ".claude").exists()


# ---------- 됨 ----------

def test_make_shelf_ok(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = make(c)
    assert rc == 0, out
    lines = out.splitlines()
    assert lines[0] == "grown make: 됨"
    assert lines[1] == "- 만들었다: example-draft(선반의 made)"
    assert lines[2] == "- 부르는 이름: /made:example-draft"
    assert lines[-1] == RELOAD and str(c.home) not in out
    assert (c.shelf / "made" / "skills" / NAME / "SKILL.md").read_text(encoding="utf-8") == DRAFT_MD
    entry = {"name": "made", "source": "./made", "description": MADE_DESC}
    assert read_json_file(c.shelf / ".claude-plugin" / "marketplace.json") == {"name": "devkit-shelf", "owner": {"name": "devkit"}, "plugins": [entry]}
    assert read_json_file(c.shelf / "made" / ".claude-plugin" / "plugin.json") == {"name": "made", "version": "0.0.1", "description": MADE_DESC}
    assert [cells_of(l) for l in tool_lines(c)] == [tool_cells(when=NOW, name=NAME, sort="만든 스킬", sha=c.sha)]
    ip = read_json_file(c.home / ".claude" / "plugins" / "installed_plugins.json")
    assert [r["scope"] for r in ip["plugins"][KEY]] == ["local"]
    assert [a[:2] for a, _d in claude_calls(tmp_path)] == [["plugin", "marketplace"], ["plugin", "install"]]
    assert not c.draft.exists()                                         # 초안은 성공했을 때 지운다
    assert sorted(p.name for p in c.shelf.iterdir()) == [".claude-plugin", "made"]       # 잠금 · 옛 폴더가 남지 않는다
    for top, dirs, names in os.walk(str(c.shelf)):
        for d in dirs:
            assert stat.S_IMODE(os.lstat(os.path.join(top, d)).st_mode) == 0o700, os.path.join(top, d)
        for n in names:
            assert stat.S_IMODE(os.lstat(os.path.join(top, n)).st_mode) == 0o600, os.path.join(top, n)


def test_make_project_ok(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = make(c, "project")
    assert rc == 0, out
    lines = out.splitlines()
    assert lines[0] == "grown make: 됨"
    assert lines[1] == "- 만들었다: example-draft(이 프로젝트의 .claude/skills)"
    assert lines[2] == "- 부르는 이름: /example-draft"
    assert RELOAD not in out
    assert (project_skill(c) / "SKILL.md").read_text(encoding="utf-8") == DRAFT_MD
    assert not c.tools.exists() and not c.shelf.exists() and claude_calls(tmp_path) == []
    assert [p.name for p in c.proj.iterdir()] == [".claude"]            # 쓰는 자리는 .claude/skills/<이름>/뿐이다
    assert stat.S_IMODE(os.lstat(str(c.proj / ".claude")).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(str(c.proj / ".claude" / "skills")).st_mode) == 0o700
    assert not c.draft.exists()


# ---------- 한도 ----------

def test_make_120_ok(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": with_lines(120)})
    rc, out = make(c, "project")
    assert rc == 0, out
    assert (project_skill(c) / "SKILL.md").is_file()


def test_make_121_refused(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": with_lines(121)})
    rc, out = make(c, "project")
    assert rc == 1, out
    assert out.splitlines()[0] == "grown make: 거절 — 만든 스킬의 꼴이 아니다"
    assert "- SKILL.md가 120줄을 넘는다(121줄)" in out.splitlines()
    untouched(c)


def test_make_five_ok(G, tmp_path):
    files = {"SKILL.md": DRAFT_MD}
    files.update(("ref%d.md" % i, "참고 %d\n" % i) for i in range(4))
    c = setup(G, tmp_path, files=files)
    rc, out = make(c, "project")
    assert rc == 0, out
    assert sorted(p.name for p in project_skill(c).iterdir()) == sorted(files)


def test_make_six_refused(G, tmp_path):
    files = {"SKILL.md": DRAFT_MD}
    files.update(("ref%d.md" % i, "참고 %d\n" % i) for i in range(5))
    c = setup(G, tmp_path, files=files)
    rc, out = make(c, "project")
    assert rc == 1, out
    assert "- 파일이 5개를 넘는다" in out.splitlines()
    untouched(c)


# ---------- 거절 ----------

def test_make_non_md(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": DRAFT_MD, "notes.txt": "글\n"})
    rc, out = make(c, "project")
    assert rc == 1, out
    assert "- .md가 아닌 파일: notes.txt" in out.splitlines()
    untouched(c)


def test_make_third_front(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": HEAD.replace("\n---\n", "\nlicense: MIT\n---\n") + "본문\n"})
    rc, out = make(c, "project")
    assert rc == 1, out
    assert any("머리말 칸 「license」은 받지 않는다" in l for l in out.splitlines())
    untouched(c)


def test_make_name_mismatch(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": DRAFT_MD.replace("name: example-draft", "name: example-other")})
    rc, out = make(c, "project")
    assert rc == 1, out
    assert "- 머리말의 name이 --name과 다르다" in out.splitlines()
    untouched(c)


def test_make_no_description(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": "---\nname: example-draft\n---\n본문\n"})
    rc, out = make(c, "project")
    assert rc == 1, out
    assert "- 머리말에 description이 없다" in out.splitlines()
    untouched(c)


def test_make_from_inside_project(G, tmp_path):
    c = setup(G, tmp_path)
    inside = c.proj / "drafts" / NAME
    write_skill(inside, {"SKILL.md": DRAFT_MD})
    for src in (inside, c.proj):
        rc, out = make(c, "project", src=src)
        assert rc == 1 and out.splitlines()[0] == "grown make: 거절 — 초안이 프로젝트 폴더 안에 있다", out
    assert (inside / "SKILL.md").is_file() and not (c.proj / ".claude").exists() and claude_calls(tmp_path) == []


def test_make_draft_is_symlink(G, tmp_path):
    c = setup(G, tmp_path)
    link = tmp_path / "linked-draft"
    os.symlink(str(c.draft), str(link))
    rc, out = make(c, "project", src=link)
    assert rc == 1 and out.splitlines()[0] == "grown make: 거절 — 초안이 심볼릭 링크다", out
    untouched(c)


def test_make_sha_differs(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = make(c, "shelf", sha="b" * 64)
    assert rc == 1, out
    assert out.splitlines()[0] == "grown make: 거절 — 초안의 지문이 --sha와 다르다(보인 뒤에 바뀌었다)"
    untouched(c)


def test_make_bang_refused(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": DRAFT_MD + "!`examplectl status`\n"})
    rc, out = make(c, "shelf")
    assert rc == 1, out
    assert any("셸 주입(!`)" in l for l in out.splitlines())
    untouched(c)


def test_make_refuses_front_bare_cr(G, tmp_path):
    raw = "---\nname: example-draft\ndescription: 지어낸\r설명\n---\n본문\n".encode("utf-8")
    c = setup(G, tmp_path, files={"SKILL.md": raw})
    rc, out = make(c, "shelf")
    assert rc == 1, out
    assert out.splitlines()[0] == "grown make: 거절 — 만든 스킬의 꼴이 아니다"
    assert "- SKILL.md:3 머리말에 줄을 가르는 글자나 제어 글자가 있다" in out.splitlines()
    assert (c.draft / "SKILL.md").read_bytes() == raw                    # 초안은 그대로다
    untouched(c)


def test_make_name_taken(G, tmp_path):
    c = setup(G, tmp_path)
    assert make(c)[0] == 0
    write_skill(c.draft, {"SKILL.md": DRAFT_MD})
    rc, out = make(c, "project")
    assert rc == 1 and out.splitlines()[0] == "grown make: 거절 — 이미 있는 자란 도구의 이름이다", out
    assert (c.draft / "SKILL.md").is_file() and not (c.proj / ".claude" / "skills").exists()


def test_make_form_usage(G, tmp_path):
    c = setup(G, tmp_path)
    good = make_argv(c, "project")
    bad = [["make"], good[:-2], [a for a in good if a != "project"], good + ["--replace", "--replace"],
           make_argv(c, "elsewhere"), good + ["stray"]]
    for argv in bad:
        rc, out = run(c.G, argv, c.w, claude=c.claude, now=NOW)
        assert rc == 2 and out.splitlines()[-1].startswith(USAGE_HEAD), (argv, out)
    untouched(c)


# ---------- --replace ----------

def test_make_replace_shelf(G, tmp_path):
    c = setup(G, tmp_path)
    assert make(c)[0] == 0
    other = tmp_path / "other"
    other.mkdir()
    assert run(G, ["on", "made", "--project", str(other)], c.w, claude=c.claude, now=NOW)[0] == 0
    n_calls = len(claude_calls(tmp_path))
    new_md = HEAD + "새 본문\n"
    write_skill(c.draft, {"SKILL.md": new_md})
    sha2 = sha_of(G, c.draft)
    rc, out = make(c, "shelf", ["--replace"], now=NOW2, sha=sha2)
    assert rc == 0, out
    assert "- made를 켜 둔 다른 프로젝트 1곳에도 바뀐다" in out.splitlines()
    assert (c.shelf / "made" / "skills" / NAME / "SKILL.md").read_text(encoding="utf-8") == new_md      # 옛 글이 사라졌다
    assert read_json_file(c.shelf / "made" / ".claude-plugin" / "plugin.json")["version"] == "0.0.2"
    assert [cells_of(l) for l in tool_lines(c)] == [tool_cells(when=NOW, name=NAME, sort="만든 스킬", sha=sha_of_old(c, tmp_path)),
                                                    tool_cells(when=NOW2, name=NAME, sort="만든 스킬", sha=sha2)]
    assert [p["name"] for p in read_json_file(c.shelf / ".claude-plugin" / "marketplace.json")["plugins"]] == ["made"]
    assert sorted(p.name for p in c.shelf.iterdir()) == [".claude-plugin", "made"]
    assert sorted(p.name for p in (c.shelf / "made" / "skills").iterdir()) == [NAME]
    assert len(claude_calls(tmp_path)) == n_calls                          # made가 이 프로젝트에 켜져 있다 — claude를 부르지 않는다
    assert not c.draft.exists()


def sha_of_old(c, tmp_path):
    """첫 번째 줄에 적힌 지문(처음 만든 초안의 것)."""
    return cells_of(tool_lines(c)[0])[6]


def test_make_replace_needed_when_exists(G, tmp_path):
    c = setup(G, tmp_path)
    assert make(c)[0] == 0
    skill = c.shelf / "made" / "skills" / NAME
    # 줄 없이 폴더만 남은 자리 — --replace가 아니면 거절한다
    (c.tools).unlink()
    write_skill(c.draft, {"SKILL.md": DRAFT_MD + "다른 본문\n"})
    sha2 = sha_of(G, c.draft)
    rc, out = make(c, "shelf", sha=sha2)
    assert rc == 1 and out.splitlines()[0] == "grown make: 거절 — 선반에 같은 이름이 이미 있다(--replace일 때만 바꾼다)", out
    assert skill.joinpath("SKILL.md").read_text(encoding="utf-8") == DRAFT_MD
    assert (c.draft / "SKILL.md").is_file() and not (c.shelf / ".lock").exists()


def test_make_replace_project(G, tmp_path):
    c = setup(G, tmp_path)
    assert make(c, "project")[0] == 0
    write_skill(c.draft, {"SKILL.md": HEAD + "새 본문\n", "extra.md": "참고\n"})
    sha2 = sha_of(G, c.draft)
    rc, out = make(c, "project", sha=sha2)
    assert rc == 1 and ".claude/skills/example-draft/이 이미 있다(--replace일 때만 바꾼다)" in out.splitlines()[0], out
    assert (c.draft / "SKILL.md").is_file()
    rc, out = make(c, "project", ["--replace"], sha=sha2)
    assert rc == 0, out
    assert sorted(p.name for p in project_skill(c).iterdir()) == ["SKILL.md", "extra.md"]
    assert (project_skill(c) / "SKILL.md").read_text(encoding="utf-8") == HEAD + "새 본문\n"
    assert sorted(p.name for p in (c.proj / ".claude" / "skills").iterdir()) == [NAME]      # 옮겨 둔 옛 폴더가 남지 않는다
    assert not c.draft.exists()


# ---------- made가 이미 켜져 있을 때 · 초안에 남은 것 · 되돌림 ----------

def test_make_made_already_on_no_claude(G, tmp_path):
    c = setup(G, tmp_path)
    assert make(c)[0] == 0
    n_calls = len(claude_calls(tmp_path))
    assert n_calls == 2
    write_skill(c.draft, {"SKILL.md": DRAFT_MD.replace("example-draft", "example-notes")})
    rc, out = make(c, "shelf", now=NOW2, name="example-notes", sha=sha_of(G, c.draft))
    assert rc == 0, out
    assert len(claude_calls(tmp_path)) == n_calls                         # made가 켜져 있다 — claude 기록이 늘지 않는다
    assert sorted(p.name for p in (c.shelf / "made" / "skills").iterdir()) == [NAME, "example-notes"]
    assert read_json_file(c.shelf / "made" / ".claude-plugin" / "plugin.json")["version"] == "0.0.2"
    assert len(read_json_file(c.shelf / ".claude-plugin" / "marketplace.json")["plugins"]) == 1
    assert [cells_of(l)[1] for l in tool_lines(c)] == [NAME, "example-notes"]
    assert out.splitlines()[-1] == RELOAD


def test_make_leaves_other_files(G, tmp_path, monkeypatch):
    c = setup(G, tmp_path)
    real_append = G.append_list

    def append_and_drop(path, lines):
        (c.draft / "later.md").write_text("다른 곳이 더한 글\n", encoding="utf-8")       # make가 읽은 뒤에 생긴 파일
        return real_append(path, lines)
    monkeypatch.setattr(G, "append_list", append_and_drop)
    rc, out = make(c)
    assert rc == 0, out
    assert sorted(p.name for p in c.draft.iterdir()) == ["later.md"]       # 읽은 파일만 지웠다
    lines = out.splitlines()
    assert LEFT_DRAFT in lines and lines[-1] == RELOAD


def test_make_removes_only_read_files_and_empty_dirs(G, tmp_path):
    c = setup(G, tmp_path, files={"SKILL.md": DRAFT_MD, "ref/one.md": "하나\n"})
    (c.draft / "empty-dir").mkdir()
    sha = sha_of(G, c.draft)
    assert sha == c.sha
    rc, out = make(c, "project")
    assert rc == 0, out
    assert LEFT_DRAFT not in out.splitlines()
    assert not c.draft.exists()


def test_make_rollback_keeps_draft(G, tmp_path):
    c = setup(G, tmp_path, fail=("install",))
    rc, out = make(c)
    assert rc == 1, out
    assert out.splitlines()[0].startswith("grown make: 멈춤 — plugin install이 실패했다")
    lines = out.splitlines()
    assert LEFT_DECL in lines and LEFT_MARKET in lines
    assert (c.draft / "SKILL.md").read_text(encoding="utf-8") == DRAFT_MD       # 되돌렸으면 초안은 그대로다
    assert not (c.shelf / "made").exists() and not c.tools.exists() and not (c.shelf / ".lock").exists()
    mk = c.shelf / ".claude-plugin" / "marketplace.json"
    assert not mk.exists() or read_json_file(mk)["plugins"] == []


def test_make_rollback_restores_replaced_folder(G, tmp_path, monkeypatch):
    c = setup(G, tmp_path)
    assert make(c)[0] == 0
    skill = c.shelf / "made" / "skills" / NAME / "SKILL.md"
    pj = c.shelf / "made" / ".claude-plugin" / "plugin.json"
    mk = c.shelf / ".claude-plugin" / "marketplace.json"
    before = (skill.read_bytes(), pj.read_bytes(), mk.read_bytes(), c.tools.read_bytes())
    write_skill(c.draft, {"SKILL.md": HEAD + "새 본문\n"})
    sha2 = sha_of(G, c.draft)

    def cannot_append(path, lines):
        raise G.GrownError("쓰지 못했다")
    monkeypatch.setattr(G, "append_list", cannot_append)                  # 마지막 걸음(줄 적기)에서 멈춘다
    rc, out = make(c, "shelf", ["--replace"], now=NOW2, sha=sha2)
    assert rc == 1, out
    assert out.splitlines()[0] == "grown make: 멈춤 — tools.md를 적지 못했다"
    assert (skill.read_bytes(), pj.read_bytes(), mk.read_bytes(), c.tools.read_bytes()) == before
    assert sorted(p.name for p in c.shelf.iterdir()) == [".claude-plugin", "made"] and not (c.shelf / ".lock").exists()
    assert sorted(p.name for p in (c.shelf / "made" / "skills").iterdir()) == [NAME]
    assert (c.draft / "SKILL.md").read_text(encoding="utf-8") == HEAD + "새 본문\n"      # 되돌렸으면 초안은 그대로다
