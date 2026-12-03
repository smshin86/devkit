"""grown.py put · put --again · on · drop 시험. 원본은 tmp_path 아래의 시험용 git 저장소(file://) · claude는 가짜뿐이다 —
망 · 진짜 claude · 진짜 홈 · 진짜 설정 폴더에 닿지 않는다."""
import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

import grownkit
from grownkit import (claude_calls, claude_fail, claude_records, fake_claude, origin, origin_add, read_json_file, row_cells, run,
                      tool_cells, world)

sys.dont_write_bytecode = True

SOURCE = "example-org/example-skills"
SKILL_MD = "---\nname: example-notes\ndescription: 지어낸 설명\nlicense: MIT\n---\n본문 하나\n"
SKILL_DIR = "skills/example-notes"
KEY = "example-notes@devkit-shelf"
NOW = "2026-12-02 10:00:00Z"
NOW2 = "2026-12-03 10:00:00Z"
RELOAD = "이 대화에서 쓰려면 `/reload-plugins`를 친다"
LEFT_DECL = "- 남은 것: 이 프로젝트의 로컬 설정에 선반 선언 줄(마켓은 빼지 않는다)"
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


def tree(skill_md=SKILL_MD, extra=None):
    files = {SKILL_DIR + "/SKILL.md": skill_md}
    files.update(extra or {})
    return files


def fetch_sha(G, w, base, dir=SKILL_DIR, skill="example-notes", commit=None):
    argv = ["fetch", "--source", SOURCE, "--skill", skill, "--dir", dir]
    if commit:
        argv += ["--commit", commit]
    rc, out = run(G, argv, w, base_url=base)
    assert rc == 0, out
    return [l for l in out.splitlines() if l.startswith("- 지문: ")][0][len("- 지문: "):]


class Case(object):
    pass


def setup(G, tmp_path, fail=(), files=None, dir=SKILL_DIR):
    c = Case()
    c.tmp = tmp_path
    c.w = world(tmp_path)
    c.base, c.commit = origin(tmp_path, SOURCE, files or tree())
    c.sha = fetch_sha(G, c.w, c.base, dir=dir)
    c.claude = fake_claude(tmp_path, c.w, fail)
    c.G = G
    c.home = Path(c.w["home"])
    c.shelf = c.home / ".devkit-grow" / "shelf"
    c.tools = c.home / ".devkit-grow" / "tools" / "tools.md"
    c.rows = c.home / ".devkit-grow" / "tools" / "rows.md"
    c.proj = Path(c.w["proj"])
    return c


def put_argv(c, extra=(), project=None, commit=None, sha=None, installs="1200", dir=SKILL_DIR, name="example-notes"):
    argv = ["put", "--name", name, "--source", SOURCE, "--dir", dir, "--commit", commit or c.commit, "--sha", sha or c.sha,
            "--project", str(project or c.proj)]
    if installs is not None:
        argv += ["--installs", installs]
    return argv + list(extra)


def do(c, argv, now=NOW, **kw):
    return run(c.G, argv, c.w, base_url=c.base, claude=c.claude, now=now, **kw)


def put(c, extra=(), now=NOW, **kw):
    return do(c, put_argv(c, extra, **kw), now=now)


def other_project(c, name="other"):
    p = c.proj.parent / name
    p.mkdir(exist_ok=True)
    return p


def tool_lines(c):
    return [l for l in c.tools.read_text(encoding="utf-8").splitlines() if l.startswith("- ")]


def row_lines(c):
    return [l for l in c.rows.read_text(encoding="utf-8").splitlines() if l.startswith("- ")]


def cells_of(line):
    return tuple(line[2:].split(" | "))


def real(p):
    return os.path.realpath(str(p))


def new_version(c, text):
    """원본에 SKILL.md가 바뀐 커밋을 더하고 (커밋, 지문)을 돌려준다."""
    commit = origin_add(c.tmp, SOURCE, tree(skill_md=text))
    return commit, fetch_sha(c.G, c.w, c.base, commit=commit)


# ---------- put ----------

def test_put_ok_layout(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c)
    assert rc == 0, out
    assert out.splitlines()[0] == "grown put: 됨"
    found = c.shelf / "found" / "example-notes"
    assert (found / "skills" / "example-notes" / "SKILL.md").read_text(encoding="utf-8") == SKILL_MD
    entry = {"name": "example-notes", "source": "./found/example-notes", "description": "지어낸 설명"}
    want = json.dumps({"name": "devkit-shelf", "owner": {"name": "devkit"}, "plugins": [entry]}, ensure_ascii=False, indent=2) + "\n"
    assert (c.shelf / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8") == want
    pj = read_json_file(found / ".claude-plugin" / "plugin.json")
    assert pj == {"name": "example-notes", "version": "0.0.1", "description": "지어낸 설명"}
    for top, dirs, names in os.walk(str(c.shelf)):
        for d in dirs:
            assert stat.S_IMODE(os.lstat(os.path.join(top, d)).st_mode) == 0o700, os.path.join(top, d)
        for n in names:
            assert stat.S_IMODE(os.lstat(os.path.join(top, n)).st_mode) == 0o600, os.path.join(top, n)
    assert sorted(p.name for p in c.shelf.iterdir()) == [".claude-plugin", "found"]      # 잠금 · 임시 자리가 남지 않는다
    lines = out.splitlines()
    assert lines[1] == "- 깔았다: example-notes(찾은 스킬) · 출처 %s · 커밋 %s · 지문 %s" % (SOURCE, c.commit, c.sha)
    assert lines[2] == "- 이 프로젝트에 켰다(로컬 설정의 선반 선언 줄과 켜는 줄) · 부르는 이름: /example-notes:example-notes"
    assert lines[3] == "- 적었다: ~/.devkit-grow/tools/tools.md"
    assert str(c.home) not in out


def test_put_claude_calls(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c)
    assert rc == 0, out
    calls = claude_calls(tmp_path)
    assert [a for a, _d in calls] == [["plugin", "marketplace", "add", str(c.shelf), "--scope", "local"],
                                      ["plugin", "install", KEY, "--scope", "local"]]
    assert all(real(d) == real(c.proj) for _a, d in calls)
    settings = read_json_file(c.proj / ".claude" / "settings.local.json")
    assert settings["enabledPlugins"][KEY] is True and "devkit-shelf" in settings["extraKnownMarketplaces"]


def test_put_never_removes_market(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    commit, sha = new_version(c, SKILL_MD + "새 줄\n")
    assert put(c, ["--replace"], commit=commit, sha=sha)[0] == 0
    assert do(c, ["drop", "example-notes", "--project", str(c.proj)])[0] == 0
    assert do(c, ["on", "example-notes", "--project", str(c.proj)])[0] == 0
    assert claude_calls(tmp_path)
    assert all("remove" not in a for a, _d in claude_calls(tmp_path))
    assert "marketplace\", \"remove\"" not in Path(grownkit.GROWN).read_text(encoding="utf-8")


def test_put_line_last(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c)
    assert rc == 0, out
    assert [cells_of(l) for l in tool_lines(c)] == [tool_cells(when=NOW, source=SOURCE, folder=SKILL_DIR, commit=c.commit, sha=c.sha,
                                                               installs="1200", lic="LICENSE")]
    recs = claude_records(tmp_path)
    assert len(recs) == 2 and not any(r["tools_md"] for r in recs)        # 줄은 claude 부름이 다 끝난 뒤에 쓰인다


def test_put_reload_line(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c)
    assert rc == 0 and out.splitlines()[-1] == RELOAD


def test_put_sha_mismatch(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c, sha="b" * 64)
    assert rc == 1, out
    assert out.splitlines()[0] == "grown put: 거절 — 다시 받은 지문이 --sha와 다르다(읽은 것과 까는 것이 다르다)"
    assert not c.shelf.exists() and not c.tools.exists() and claude_calls(tmp_path) == []


def test_put_ignores_incoming(G, tmp_path):
    c = setup(G, tmp_path)
    inc = c.home / ".devkit-grow" / "incoming" / ("example-notes-" + c.commit[:12])
    (inc / "SKILL.md").write_text("바꾼 글\n", encoding="utf-8")
    rc, out = put(c)
    assert rc == 0, out
    assert (c.shelf / "found" / "example-notes" / "skills" / "example-notes" / "SKILL.md").read_text(encoding="utf-8") == SKILL_MD


def test_put_name_exists(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    before = (c.shelf / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
    rc, out = put(c, now=NOW2)
    assert rc == 1 and out.splitlines()[0].startswith("grown put: 거절"), out
    assert len(tool_lines(c)) == 1 and len(claude_calls(tmp_path)) == 2
    assert (c.shelf / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8") == before


def test_put_shelf_folder_exists_without_line(G, tmp_path):
    c = setup(G, tmp_path)
    (c.shelf / "found" / "example-notes").mkdir(parents=True)
    rc, out = put(c)
    assert rc == 1 and "선반에 같은 이름이 이미 있다(--replace일 때만 바꾼다)" in out.splitlines()[0], out
    assert claude_calls(tmp_path) == [] and not c.tools.exists() and (c.shelf / "found" / "example-notes").is_dir()
    assert not (c.shelf / ".lock").exists()


def test_put_replace_ok(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    new_md = SKILL_MD + "새 줄\n"
    commit, sha = new_version(c, new_md)
    rc, out = put(c, ["--replace"], now=NOW2, commit=commit, sha=sha)
    assert rc == 0, out
    found = c.shelf / "found" / "example-notes"
    assert read_json_file(found / ".claude-plugin" / "plugin.json")["version"] == "0.0.2"
    assert (found / "skills" / "example-notes" / "SKILL.md").read_text(encoding="utf-8") == new_md
    assert [a for a, _d in claude_calls(tmp_path)][-1] == ["plugin", "update", KEY, "--scope", "local"]
    assert [cells_of(l)[0] for l in tool_lines(c)] == [NOW, NOW2] and cells_of(tool_lines(c)[1])[5] == commit
    assert sorted(p.name for p in (c.shelf / "found").iterdir()) == ["example-notes"]          # 옛 폴더가 남지 않는다
    plugins = read_json_file(c.shelf / ".claude-plugin" / "marketplace.json")["plugins"]
    assert [p["name"] for p in plugins] == ["example-notes"]
    assert not any(l.startswith("- 켜 둔 다른 프로젝트") for l in out.splitlines())          # 이 프로젝트뿐


def test_put_replace_names_other_projects(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    commit, sha = new_version(c, SKILL_MD + "새 줄\n")
    b = other_project(c)
    rc, out = put(c, ["--replace"], now=NOW2, commit=commit, sha=sha, project=b)
    assert rc == 0, out
    line = [l for l in out.splitlines() if l.startswith("- 켜 둔 다른 프로젝트")]
    assert line == ["- 켜 둔 다른 프로젝트 1곳에도 바뀐다: " + str(c.proj)]


def test_put_lock_exists(G, tmp_path):
    c = setup(G, tmp_path)
    c.shelf.mkdir(parents=True)
    (c.shelf / ".lock").write_text("남의 잠금", encoding="utf-8")
    rc, out = put(c)
    assert rc == 1, out
    assert out.splitlines()[0] == ("grown put: 멈춤 — 선반이 잠겨 있다(~/.devkit-grow/shelf/.lock) — "
                                   "다른 grown 명령이 돌고 있지 않으면 사람이 지운다")
    assert (c.shelf / ".lock").read_text(encoding="utf-8") == "남의 잠금"
    assert claude_calls(tmp_path) == [] and not (c.shelf / "found").exists() and not c.tools.exists()
    assert sorted(p.name for p in c.shelf.iterdir()) == [".lock"]


def test_put_other_market(G, tmp_path):
    c = setup(G, tmp_path)
    other = c.proj.parent / "somebody-elses-market"
    other.mkdir()
    reg = c.w["cfg"] / "plugins" / "known_marketplaces.json"
    reg.parent.mkdir(parents=True)
    body = {"devkit-shelf": {"source": {"source": "directory", "path": str(other)}, "installLocation": str(other)}}
    reg.write_text(json.dumps(body), encoding="utf-8")
    rc, out = put(c)
    assert rc == 1, out
    assert "같은 이름의 마켓(devkit-shelf)이 다른 원본으로 이미 있다 — 남의 마켓을 선반으로 믿지 않는다" in out.splitlines()[0]
    assert claude_calls(tmp_path) == [] and json.loads(reg.read_text(encoding="utf-8")) == body
    assert not (c.shelf / "found").exists() and not c.tools.exists() and not (c.shelf / ".lock").exists()


def test_put_rollback_install_fail(G, tmp_path):
    c = setup(G, tmp_path, fail=("install",))
    rc, out = put(c)
    assert rc == 1, out
    assert out.splitlines()[0].startswith("grown put: 멈춤 — plugin install이 실패했다")
    assert not (c.shelf / "found" / "example-notes").exists()
    mk = c.shelf / ".claude-plugin" / "marketplace.json"
    assert not mk.exists() or read_json_file(mk)["plugins"] == []
    assert LEFT_DECL in out.splitlines()
    assert not c.tools.exists() and not (c.shelf / ".lock").exists()


def test_put_rollback_add_fail(G, tmp_path):
    c = setup(G, tmp_path, fail=("marketplace add",))
    rc, out = put(c)
    assert rc == 1, out
    assert out.splitlines()[0].startswith("grown put: 멈춤 — plugin marketplace add가 실패했다")
    assert not (c.shelf / "found" / "example-notes").exists() and not c.tools.exists()
    assert "남은 것" not in out                       # 가짜가 아무것도 쓰지 않았다 — 남은 것이 없다
    assert [a[:2] for a, _d in claude_calls(tmp_path)] == [["plugin", "marketplace"]]


def test_put_rollback_after_enable(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    mk = c.shelf / ".claude-plugin" / "marketplace.json"
    before_list = mk.read_bytes()
    commit, sha = new_version(c, SKILL_MD + "새 줄\n")
    claude_fail(c.claude, ("update",))
    b = other_project(c)
    rc, out = put(c, ["--replace"], now=NOW2, commit=commit, sha=sha, project=b)
    assert rc == 1, out
    assert out.splitlines()[0].startswith("grown put: 멈춤 — plugin update가 실패했다")
    calls = claude_calls(tmp_path)
    assert calls[-1][0] == ["plugin", "disable", KEY, "-s", "local"] and real(calls[-1][1]) == real(b)
    found = c.shelf / "found" / "example-notes"
    assert (found / "skills" / "example-notes" / "SKILL.md").read_text(encoding="utf-8") == SKILL_MD
    assert read_json_file(found / ".claude-plugin" / "plugin.json")["version"] == "0.0.1"
    assert mk.read_bytes() == before_list
    assert sorted(p.name for p in (c.shelf / "found").iterdir()) == ["example-notes"] and len(tool_lines(c)) == 1
    assert read_json_file(b / ".claude" / "settings.local.json")["enabledPlugins"][KEY] is False


def test_put_rollback_fail_exit3(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    commit, sha = new_version(c, SKILL_MD + "새 줄\n")
    claude_fail(c.claude, ("update", "disable"))
    b = other_project(c)
    rc, out = put(c, ["--replace"], now=NOW2, commit=commit, sha=sha, project=b)
    assert rc == 3, out
    assert out.splitlines()[0].startswith("grown put: 멈춤 — 되돌리지 못한 것이 있다(")
    assert any(l.startswith("- 남은 것: 이 프로젝트에 켜진 example-notes") for l in out.splitlines())
    assert len(tool_lines(c)) == 1


def test_put_rows_fail_exit3(G, tmp_path):
    c = setup(G, tmp_path)
    c.rows.mkdir(parents=True)                         # rows.md 자리를 폴더로 막는다
    rc, out = put(c, ["--trial", "줄 2"])
    assert rc == 3, out
    assert out.splitlines()[0] == "grown put: 멈춤 — 시험 중 줄을 적지 못했다 — row로 다시 적는다"
    assert "- 깐 것은 그대로다" in out.splitlines()
    assert len(tool_lines(c)) == 1 and (c.shelf / "found" / "example-notes").is_dir()
    assert [a[1] for a, _d in claude_calls(tmp_path)] == ["marketplace", "install"]


def test_put_trial_row(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c, ["--trial", "줄 2"])
    assert rc == 0, out
    assert [cells_of(l) for l in row_lines(c)] == [row_cells(when=NOW, at="줄 2", tool="example-notes", state="시험 중")]
    assert "- 시험 중으로 적었다: 줄 2 · example-notes" in out.splitlines()


def test_put_unknown_999_refused(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c, installs="999")
    assert rc == 1, out
    assert any("1,000에 못 미친다" in l for l in out.splitlines())
    assert not c.shelf.exists() and not c.tools.exists() and claude_calls(tmp_path) == []


def test_put_project_missing(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = put(c, project=c.proj.parent / "no-such-folder")
    assert rc == 1 and out.splitlines()[0] == "grown put: 거절 — --project 폴더가 없다", out
    assert not c.shelf.exists() and claude_calls(tmp_path) == []


def test_put_header_name_differs(G, tmp_path):
    c = setup(G, tmp_path, files=tree(skill_md=SKILL_MD.replace("name: example-notes", "name: example-other")))
    rc, out = put(c)
    assert rc == 1 and "머리말의 name이 폴더 이름과 다르다" in out.splitlines()[0], out
    assert not c.shelf.exists()


def test_put_form_usage(G, tmp_path):
    c = setup(G, tmp_path)
    for argv in (["put"], ["put", "--again", "example-notes", "--project", str(c.proj), "--replace"],
                 ["put", "--again", "--project", str(c.proj)], ["on", "--project", str(c.proj)], ["drop", "example-notes"]):
        rc, out = do(c, argv)
        assert rc == 2 and out.splitlines()[-1].startswith(USAGE_HEAD), (argv, out)
    assert not c.shelf.exists() and claude_calls(tmp_path) == []


# ---------- 줄로 적을 수 없는 값 · 남은 것과 상태의 일치 ----------

def test_put_round_trip_refused(G, tmp_path):
    odd = "skills/a | b/example-notes"
    c = setup(G, tmp_path, files={odd + "/SKILL.md": SKILL_MD}, dir=odd)
    rc, out = put(c, dir=odd)
    assert rc == 1, out
    assert out.splitlines()[0] == "grown put: 거절 — 줄로 적을 수 없는 값이 있다"
    assert not c.shelf.exists() and not c.tools.exists() and claude_calls(tmp_path) == []


def declared(proj):
    p = Path(proj) / ".claude" / "settings.local.json"
    return p.exists() and "devkit-shelf" in read_json_file(p).get("extraKnownMarketplaces", {})


def registered(c):
    p = c.w["cfg"] / "plugins" / "known_marketplaces.json"
    return p.exists() and "devkit-shelf" in read_json_file(p)


def test_put_rollback_leftovers_match_state(G, tmp_path):
    """되돌린 뒤 남은 것 줄이 등록 파일 · 로컬 설정과 어긋나지 않는다 — 이번 부름이 처음 더한 것만 적는다."""
    c = setup(G, tmp_path, fail=("install",))
    assert not declared(c.proj) and not registered(c)
    rc, out = put(c)
    assert rc == 1, out
    left = [l for l in out.splitlines() if l.startswith("- 남은 것")]
    assert declared(c.proj) and registered(c)
    assert left == [LEFT_DECL, "- 남은 것: 이 PC의 마켓 등록(devkit-shelf — 마켓은 빼지 않는다)"]
    # 이제 등록은 전부터 있다 — 다른 프로젝트에서 또 실패하면 선언 줄만 적는다
    b = other_project(c)
    assert not declared(b) and registered(c)
    rc, out = put(c, project=b)
    left = [l for l in out.splitlines() if l.startswith("- 남은 것")]
    assert rc == 1 and declared(b) and left == [LEFT_DECL], out
    # 이미 선언된 프로젝트에서 또 실패하면 적을 것이 없다
    rc, out = put(c, project=b)
    assert rc == 1 and not [l for l in out.splitlines() if l.startswith("- 남은 것")], out


# ---------- put --again ----------

def test_again_ok(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    shutil.rmtree(str(c.shelf / "found" / "example-notes"))
    rc, out = do(c, ["put", "--again", "example-notes", "--project", str(c.proj)], now=NOW2)
    assert rc == 0, out
    assert (c.shelf / "found" / "example-notes" / "skills" / "example-notes" / "SKILL.md").read_text(encoding="utf-8") == SKILL_MD
    lines = [cells_of(l) for l in tool_lines(c)]
    assert len(lines) == 2 and lines[1][0] == NOW2 and lines[1][1:] == lines[0][1:]
    assert out.splitlines()[-1] == RELOAD


def test_again_shelf_folder_exists(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    rc, out = do(c, ["put", "--again", "example-notes", "--project", str(c.proj)], now=NOW2)
    assert rc == 1 and out.splitlines()[0] == "grown put: 거절 — 선반에 이미 있다 — on을 쓴다", out
    assert len(tool_lines(c)) == 1


ASK = "적어 둔 판을 얻을 수 없다. 지금의 머리를 받아 새로 읽어 볼까요"


def test_again_commit_gone(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    shutil.rmtree(str(c.shelf / "found" / "example-notes"))
    shutil.rmtree(str(Path(tmp_path) / "origins"))
    rc, out = do(c, ["put", "--again", "example-notes", "--project", str(c.proj)], now=NOW2)
    assert rc == 1, out
    lines = out.splitlines()
    assert lines[0] == "grown put: 거절 — 적어 둔 판을 얻을 수 없다" and lines[1].startswith("- 까닭: 받지 못했다(git ")
    assert lines[-1] == ASK
    assert len(tool_lines(c)) == 1 and not (c.shelf / "found" / "example-notes").exists()


def test_again_print_differs(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    shutil.rmtree(str(c.shelf / "found" / "example-notes"))
    c.tools.write_text(c.tools.read_text(encoding="utf-8").replace(c.sha, "b" * 64), encoding="utf-8")
    rc, out = do(c, ["put", "--again", "example-notes", "--project", str(c.proj)], now=NOW2)
    assert rc == 1, out
    lines = out.splitlines()
    assert lines[1] == "- 까닭: 같은 커밋인데 받은 것의 지문이 적어 둔 것과 다르다(%s → %s)" % ("b" * 12, c.sha[:12])
    assert "- 받은 파일: SKILL.md" in lines and lines[-1] == ASK
    assert len(tool_lines(c)) == 1 and not (c.shelf / "found" / "example-notes").exists()


# ---------- on ----------

def test_on_ok_second_project(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    b = other_project(c)
    rc, out = do(c, ["on", "example-notes", "--project", str(b)])
    assert rc == 0, out
    lines = out.splitlines()
    assert lines[0] == "grown on: 됨" and lines[-1] == RELOAD
    assert "부르는 이름: /example-notes:example-notes" in lines[1]
    calls = claude_calls(tmp_path)
    assert [a[:3] for a, _d in calls[2:]] == [["plugin", "marketplace", "add"], ["plugin", "install", KEY]]
    assert all(real(d) == real(b) for _a, d in calls[2:])
    sa = read_json_file(c.proj / ".claude" / "settings.local.json")
    sb = read_json_file(b / ".claude" / "settings.local.json")
    assert sa["enabledPlugins"][KEY] is True and sb["enabledPlugins"][KEY] is True
    assert len(tool_lines(c)) == 1                                    # on은 줄을 적지 않는다
    assert not (c.shelf / ".lock").exists()


def test_on_enables_when_installed(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    assert do(c, ["drop", "example-notes", "--project", str(c.proj)])[0] == 0
    rc, out = do(c, ["on", "example-notes", "--project", str(c.proj)])
    assert rc == 0, out
    assert claude_calls(tmp_path)[-1][0] == ["plugin", "enable", KEY, "-s", "local"]


def test_on_print_differs(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    (c.shelf / "found" / "example-notes" / "skills" / "example-notes" / "SKILL.md").write_text("바뀐 글\n", encoding="utf-8")
    n = len(claude_calls(tmp_path))
    rc, out = do(c, ["on", "example-notes", "--project", str(other_project(c))])
    assert rc == 1 and out.splitlines()[0] == "grown on: 거절 — 선반의 글이 적어 둔 것과 다르다(doctor의 「바뀜」)", out
    assert len(claude_calls(tmp_path)) == n


def test_on_not_live_and_missing(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = do(c, ["on", "example-notes", "--project", str(c.proj)])
    assert rc == 1 and out.splitlines()[0] == "grown on: 거절 — 쓰는 자란 도구가 아니다", out
    assert put(c)[0] == 0
    shutil.rmtree(str(c.shelf / "found" / "example-notes"))
    rc, out = do(c, ["on", "example-notes", "--project", str(c.proj)])
    assert rc == 1 and out.splitlines()[0] == "grown on: 거절 — 선반에 없다 — put --again으로 되살린다", out


# ---------- drop ----------

def test_drop_retire_rows(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c, ["--trial", "줄 2"])[0] == 0
    rc, out = do(c, ["drop", "example-notes", "--project", str(c.proj), "--retire"], now=NOW2)
    assert rc == 0, out
    assert "- 껐다: example-notes(이 프로젝트) · 마켓과 선반의 글은 그대로다" in out.splitlines()
    lines = [cells_of(l) for l in tool_lines(c)]
    assert len(lines) == 2 and lines[1][9] == "내려 둠" and lines[1][0] == NOW2 and lines[1][1:9] == lines[0][1:9]
    assert [cells_of(l) for l in row_lines(c)][1:] == [row_cells(when=NOW2, at="줄 2", tool="example-notes", state="내려 둠")]
    assert claude_calls(tmp_path)[-1][0] == ["plugin", "disable", KEY, "-s", "local"]
    assert (c.shelf / "found" / "example-notes").is_dir()              # 선반의 글 · 마켓은 그대로


def test_drop_retire_rows_through_keep(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c, ["--trial", "줄 2"])[0] == 0
    keep = row_cells(when="2026-12-02 12:00:00Z", at="줄 2", tool="example-notes", state="그대로")
    with open(str(c.rows), "a", encoding="utf-8") as f:
        f.write("- " + " | ".join(keep) + "\n")                        # 시험 중 뒤의 그대로 — 살아 있는 줄은 그대로 시험 중이다
    rc, out = do(c, ["drop", "example-notes", "--project", str(c.proj), "--retire"], now=NOW2)
    assert rc == 0, out
    assert [cells_of(l) for l in row_lines(c)][-1] == row_cells(when=NOW2, at="줄 2", tool="example-notes", state="내려 둠")
    assert "- 내려 둠으로 적었다: 줄 2 · example-notes" in out.splitlines()


def test_put_trial_limit_counts_through_keep(G, tmp_path):
    c = setup(G, tmp_path)
    places = ("줄 3", "줄 4", "종류 글", "종류 조사", "종류 설계")
    rows = [row_cells(when="2026-12-01 09:00:00Z", at=p, tool=t, state="씀") for p in places for t in ("example-notes", "example-other")]
    rows.append(row_cells(when="2026-12-01 10:00:00Z", at="줄 3", tool="example-notes", state="그대로"))
    c.rows.parent.mkdir(parents=True, exist_ok=True)
    c.rows.write_text("".join("- " + " | ".join(r) + "\n" for r in rows), encoding="utf-8")
    before = c.rows.read_bytes()
    rc, out = put(c, ["--trial", "줄 2"])
    assert rc == 1, out
    assert out.splitlines()[0] == "grown put: 거절 — 살아 있는 자란 줄이 열 개다 — 내려 둘 줄을 먼저 고른다", out
    assert c.rows.read_bytes() == before and not c.tools.exists()


def test_drop_plain_writes_nothing(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    before = c.tools.read_text(encoding="utf-8")
    rc, out = do(c, ["drop", "example-notes", "--project", str(c.proj)])
    assert rc == 0 and c.tools.read_text(encoding="utf-8") == before, out
    assert read_json_file(c.proj / ".claude" / "settings.local.json")["enabledPlugins"][KEY] is False


def test_drop_disable_fails(G, tmp_path):
    c = setup(G, tmp_path)
    assert put(c)[0] == 0
    claude_fail(c.claude, ("disable",))
    rc, out = do(c, ["drop", "example-notes", "--project", str(c.proj), "--retire"], now=NOW2)
    assert rc == 1 and out.splitlines()[0].startswith("grown drop: 멈춤 — plugin disable가 실패했다"), out
    assert len(tool_lines(c)) == 1


def test_drop_retire_made_usage(G, tmp_path):
    c = setup(G, tmp_path)
    rc, out = do(c, ["drop", "made", "--project", str(c.proj), "--retire"])
    lines = out.splitlines()
    assert rc == 2, out
    assert lines[0] == "grown drop: 거절 — 쓰는 법이 틀렸다" and lines[1] == "- --retire는 made에 쓰지 않는다"
    assert lines[-1].startswith(USAGE_HEAD) and claude_calls(tmp_path) == []


# ---------- 머리말의 줄 가르는 글자로 거절(묶음 ② 판정 I) ----------

def test_put_refuses_front_bare_cr(G, tmp_path):
    md = ("---\nname: example-notes\ndescription: a\rb\nlicense: MIT\n---\n본문 하나\n").encode("utf-8")
    c = setup(G, tmp_path, files=tree(skill_md=md))
    rc, out = put(c)
    assert rc == 1, out
    assert out.splitlines()[0].startswith("grown put: 거절"), out
    assert not c.shelf.exists() and not c.tools.exists() and claude_calls(tmp_path) == []
    assert claude_records(tmp_path) == []


# ---------- 쓴 뒤 자기 검사(묶음 ② 판정 N) ----------

def test_put_self_check_catches_different_text(G, tmp_path, monkeypatch):
    c = setup(G, tmp_path)
    real_write = G._write_private_tree

    def writes_other_text(dest, files):
        return real_write(dest, [(rel, data + b"\xed\x8b\x80\xeb\xa6\xb0 \xea\xb8\x80\n" if rel == "SKILL.md" else data, x) for rel, data, x in files])
    monkeypatch.setattr(G, "_write_private_tree", writes_other_text)
    rc, out = put(c)
    assert rc == 1, out
    assert out.splitlines()[0] == "grown put: 멈춤 — 선반에 쓴 글의 지문이 --sha와 다르다", out
    assert not (c.shelf / "found" / "example-notes").exists()
    mk = c.shelf / ".claude-plugin" / "marketplace.json"
    assert not mk.exists() or read_json_file(mk)["plugins"] == []
    assert not c.tools.exists()
    assert claude_calls(tmp_path) == []
