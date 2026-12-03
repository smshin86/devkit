"""doctor의 「자란 도구」 절(grown.doctor_state · diag_data · diag_text)과 010(바뀐 것 셈을 그 꾸러미 폴더로 좁힘) 시험.

상태는 가짜 홈 · 가짜 설정 폴더 · 가짜 프로젝트 아래에 손으로 만든다 — 진짜 홈 · 진짜 claude · 망에 닿지 않는다.
"""
import datetime
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

import grownkit
import test_doctor as td
import test_doctor_git as tg
from grownkit import row_cells, tool_cells

sys.dont_write_bytecode = True

DOCTOR = td.DOCTOR
KIT = td.KIT
NAME = "example-notes"
KEY = NAME + "@devkit-shelf"
NOW = "2026-12-03 10:00:00Z"
FORM = "%Y-%m-%d %H:%M:%SZ"


def before(days, base=NOW):
    t = datetime.datetime.strptime(base, FORM) - datetime.timedelta(days=days)
    return t.strftime(FORM)


def ago(days):
    """진짜 시계 기준(diag는 지금 시각으로 센다)."""
    t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    return t.strftime(FORM)


@pytest.fixture
def G():
    with grownkit.loaded() as mod:
        yield mod


@pytest.fixture
def doctor():
    saved_path = list(sys.path)
    saved_mods = {k: sys.modules.get(k) for k in ("doctor", "conduct", "grown", "grow")}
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


# ---------- 상태를 손으로 만드는 도우미 ----------

def shelf_dir(w, name, made=False):
    base = Path(w["home"]) / ".devkit-grow" / "shelf"
    return base / "made" if made else base / "found" / name


def put_skill(w, name=NAME, made=False, text="본문 하나\n", version="0.0.1"):
    """선반에 그 스킬 폴더와 꾸러미 머리말을 쓴다. 지문을 돌려준다."""
    G = grownkit.load_grown()
    pack = shelf_dir(w, name, made)
    skill = pack / "skills" / name
    grownkit.write_skill(skill, {"SKILL.md": "---\nname: %s\ndescription: 지어낸 설명\n---\n%s" % (name, text)})
    grownkit.write_skill(pack, {".claude-plugin/plugin.json": json.dumps({"name": "made" if made else name, "version": version})})
    return G.fingerprint(G.disk_entries(str(skill))[0])


def add_tool(w, name=NAME, made=False, state="씀", when=None, sha=None, on_shelf=True, version="0.0.1", text="본문 하나\n"):
    """선반(on_shelf)과 tools.md 줄을 만든다. 줄은 덧붙인다."""
    fp = put_skill(w, name, made, text, version) if on_shelf else "e" * 64
    cells = tool_cells(name=name, when=when or before(1), sort="만든 스킬" if made else "찾은 스킬", sha=sha or fp, state=state)
    append_line(w, "tools.md", cells)
    return fp


def add_row(w, tool=NAME, state="씀", when=None, at="줄 2", why="-"):
    append_line(w, "rows.md", row_cells(when=when or before(1), at=at, tool=tool, state=state, why=why))


def append_line(w, which, cells):
    p = Path(w["home"]) / ".devkit-grow" / "tools" / which
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(str(p), "a", encoding="utf-8") as f:
        f.write("- " + " | ".join(cells) + "\n")


def enable(w, key=KEY, value=True):
    f = Path(w["proj"]) / ".claude" / "settings.local.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    data.setdefault("enabledPlugins", {})[key] = value
    f.write_text(json.dumps(data), encoding="utf-8")


def record(w, key=KEY, version="0.0.1", project=None):
    td.write_records(w, key, [{"scope": "local", "projectPath": str(project or w["proj"]), "version": version,
                               "installPath": str(Path(w["cfg"]) / "plugins" / "cache" / "devkit-shelf" / key / version)}])


def state_of(G, w, now=NOW):
    return G.doctor_state(Path(w["home"]), Path(w["cfg"]), Path(w["proj"]), now, KIT)


def one(st, name=NAME):
    rows = [t for t in st["tools"] if t["name"] == name]
    assert len(rows) == 1, st
    return rows[0]


def gw(tmp_path, sub=None):
    base = tmp_path
    if sub is not None:
        base = tmp_path / sub
        base.mkdir()
    return td.fake_world(base)


def project_arg(w):
    return str(w["proj"])


# ---------- 일곱 상태 ----------

def test_state_retired_enabled(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w, state="내려 둠")
    enable(w); record(w)
    st = state_of(G, w)
    t = one(st)
    assert t["state"] == "내려 둠인데 켜져 있음"
    assert t["cmd"] == "grown.py drop %s --project %s" % (NAME, project_arg(w))
    assert st["asks"] == 1


def test_state_retired(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w, state="내려 둠")
    t = one(state_of(G, w))
    assert (t["state"], t["cmd"]) == ("내려 둠", None)


def test_state_not_on_shelf(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w, on_shelf=False)
    t = one(state_of(G, w))
    assert t["state"] == "선반에 없음"
    assert t["cmd"] == "grown.py put --again %s --project %s" % (NAME, project_arg(w))
    w2 = gw(tmp_path, "second")
    add_tool(w2, name="made-notes", made=True, on_shelf=False)
    t2 = one(state_of(G, w2), "made-notes")
    assert t2["state"] == "선반에 없음"
    assert t2["cmd"] == "— 사본과 맞추기는 이 판에 없다"


def test_state_changed(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w, sha="f" * 64)          # 선반의 지문이 줄의 지문과 다르다
    enable(w); record(w)
    st = state_of(G, w)
    t = one(st)
    assert t["state"] == "바뀜"
    assert "grown.py put --again %s --project %s" % (NAME, project_arg(w)) in t["cmd"]
    assert "grown.py fetch %s" % NAME in t["cmd"]
    assert st["asks"] == 1


def test_state_behind(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w, version="0.0.3")
    enable(w); record(w, version="0.0.1")
    t = one(state_of(G, w))
    assert t["state"] == "뒤처짐"
    assert t["cmd"] == "claude plugin update %s --scope local" % KEY


def test_state_off(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w)
    t = one(state_of(G, w))
    assert t["state"] == "없음"


def test_state_installed(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w)
    enable(w); record(w)
    t = one(state_of(G, w))
    assert (t["state"], t["cmd"]) == ("깔림", None)


def test_state_off_with_row_suggests_on(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w)
    add_row(w)
    st = state_of(G, w)
    t = one(st)
    assert t["state"] == "없음"
    assert t["cmd"] == "grown.py on %s --project %s" % (NAME, project_arg(w))
    assert st["asks"] == 1


def test_state_off_with_row_then_keep_still_suggests_on(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w)
    add_row(w, when=before(3))
    add_row(w, state="그대로", when=before(1))                 # 그대로 줄은 살아 있는 줄을 지우지 않는다(판정 Y)
    t = one(state_of(G, w))
    assert t["state"] == "없음"
    assert t["cmd"] == "grown.py on %s --project %s" % (NAME, project_arg(w))


def test_state_off_without_row_no_cmd(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w)
    add_row(w, state="내려 둠")        # 살아 있는 줄이 아니다
    st = state_of(G, w)
    t = one(st)
    assert (t["state"], t["cmd"]) == ("없음", None)
    assert st["asks"] == 0


# ---------- 줄 없이 켜져 있음 · 깔린 기록이 없음 ----------

def test_unlisted_enabled(G, tmp_path):
    w = gw(tmp_path)
    enable(w, "stray-one@devkit-shelf")
    enable(w, "off-one@devkit-shelf", False)            # 값이 False면 켜진 것이 아니다
    enable(w, "someone@elsewhere")                      # 다른 마켓은 아니다
    st = state_of(G, w)
    assert st["unlisted"] == [{"name": "stray-one", "cmd": "grown.py drop stray-one --project %s" % project_arg(w)}]
    assert st["asks"] == 1


def test_norecord_enabled(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w)
    enable(w)                                           # 켜는 줄은 있는데 깔린 기록이 없다
    st = state_of(G, w)
    assert st["norecord"] == [{"name": NAME, "cmd": "grown.py on %s --project %s" % (NAME, project_arg(w))}]
    assert st["unlisted"] == []
    assert st["asks"] == 1
    record(w, project=tmp_path / "elsewhere")           # 다른 프로젝트의 기록은 이 프로젝트의 기록이 아니다
    assert state_of(G, w)["norecord"] != []
    record(w)
    assert state_of(G, w)["norecord"] == []


# ---------- 딱지 ----------

def test_stale_tag_90(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w, when=before(91))
    t = one(state_of(G, w))
    assert t["stale"] is True
    w2 = gw(tmp_path, "second")
    add_tool(w2, when=before(89))
    assert one(state_of(G, w2))["stale"] is False


def test_keep_row_refreshes_check_date(G, tmp_path):
    w = gw(tmp_path)
    add_tool(w, when=before(120))
    assert one(state_of(G, w))["stale"] is True
    add_row(w, state="그대로", at="-", when=before(2))
    assert one(state_of(G, w))["stale"] is False


# ---------- diag_data · diag_text ----------

def diag(doctor, tmp_path):
    w, repo = td.world_with_repo(tmp_path)
    return w, repo


def grown_section(text):
    lines = text.splitlines()
    i = lines.index("## 자란 도구")
    j = next((k for k in range(i + 1, len(lines)) if lines[k] == ""), len(lines))
    return lines[i:j]


def test_diag_text_grown_section_place(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    add_tool(w, when=ago(1))
    enable(w); record(w)
    text = doctor.diag_text(td.dd(doctor, w, repo))
    lines = text.splitlines()
    assert lines.index("## 자라는 목록") < lines.index("## 자란 도구") < lines.index("## 할 일")
    i = lines.index("## 자라는 목록")
    assert lines[i + 5] == ""                              # 자라는 목록 다음 다섯째 줄은 빈 줄(있던 단언 그대로)
    assert lines[lines.index("## 자란 도구") - 1] == ""
    assert grown_section(text) == ["## 자란 도구", "- %s(찾은 스킬): 깔림" % NAME]


def test_diag_text_grown_empty(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    text = doctor.diag_text(td.dd(doctor, w, repo))
    assert grown_section(text) == ["## 자란 도구", "- 없음"]


def test_diag_text_grown_lines(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    add_tool(w, when=ago(120))
    add_tool(w, name="example-other", state="내려 둠", when=ago(1))
    enable(w); record(w)
    enable(w, "stray-one@devkit-shelf")
    enable(w, "lost-one@devkit-shelf")
    add_tool(w, name="lost-one", when=ago(1))
    section = grown_section(doctor.diag_text(td.dd(doctor, w, repo)))
    assert "- %s(찾은 스킬): 깔림 · 확인한 지 90일 넘음" % NAME in section
    assert "- example-other(찾은 스킬): 내려 둠" in section
    assert "- 줄 없이 켜져 있음: stray-one → grown.py drop stray-one --project %s" % project_arg(w) in section
    assert "- 켜져 있는데 깔린 기록이 없음: lost-one → grown.py on lost-one --project %s" % project_arg(w) in section


def test_diag_todo_ask_count(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    enable(w, "stray-one@devkit-shelf")
    add_tool(w, state="내려 둠", when=ago(1))
    enable(w); record(w)                                   # 내려 둠인데 켜져 있음 하나 · 줄 없이 켜져 있음 하나
    data = td.dd(doctor, w, repo)
    assert data["grown"]["asks"] == 2
    asks = [t for t in data["todo"] if t["what"].startswith("자란 도구 절의 물을 것")]
    assert asks == [{"ask": True, "what": "자란 도구 절의 물을 것 2개 — 절에 보인 줄을 하나씩 묻는다", "cmd": None}]
    text = doctor.diag_text(data)
    assert "- [승인] 자란 도구 절의 물을 것 2개 — 절에 보인 줄을 하나씩 묻는다" in text.splitlines()


def test_diag_todo_no_ask_when_none(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    data = td.dd(doctor, w, repo)
    assert data["grown"]["asks"] == 0
    assert not [t for t in data["todo"] if "자란 도구 절" in t["what"]]


def test_diag_grown_error_isolated(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    (Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md").mkdir(parents=True)     # 파일이어야 할 자리에 폴더
    data = td.dd(doctor, w, repo)
    assert "error" in data["grown"]
    text = doctor.diag_text(data)
    assert [l for l in grown_section(text) if l.startswith("- 읽지 못함(")]
    assert "## 할 일" in text.splitlines()
    r = subprocess.run([sys.executable, str(repo / "kit" / "scripts" / "doctor.py"), "diag", "--project", str(w["proj"]), "--no-fetch"],
                       env=w["env"], capture_output=True, timeout=60, cwd=str(w["proj"]))
    assert r.returncode == 0, r.stderr
    assert "- 읽지 못함(" in r.stdout.decode("utf-8")


# ---------- 010: 바뀐 것 셈을 그 꾸러미 폴더로 좁힘 ----------

def _mk010(tmp_path, market_json, files_old, files_new):
    """tg.world 아래 마켓 저장소를 만들고(두 커밋) pstack을 깔린 것으로 한다. (w, 출력 글)."""
    w = tg.world(tmp_path)
    mkt = tmp_path / "mkt"
    mkt.mkdir()
    tg.git(w, mkt, "init", "-q", "-b", "main")

    def write(files):
        for rel, body in files.items():
            f = mkt / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body, encoding="utf-8")
    write(files_old)
    if market_json is not None:
        write({".claude-plugin/marketplace.json": json.dumps(market_json[0])})
    tg.git(w, mkt, "add", "-A"); tg.git(w, mkt, "commit", "-q", "-m", "a")
    old = tg.git(w, mkt, "rev-parse", "HEAD").strip()
    write(files_new)
    if market_json is not None:
        write({".claude-plugin/marketplace.json": json.dumps(market_json[1])})
    tg.git(w, mkt, "add", "-A"); tg.git(w, mkt, "commit", "-q", "-m", "b")
    new = tg.git(w, mkt, "rev-parse", "HEAD").strip()
    data = json.loads(tg.tools_bytes(w).decode("utf-8"))
    tg.tool_of(data, "pstack")["checked_commit"] = old
    tg.tools_path(w).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tg.set_market(w, extra={"cursor-plugins": {"source": {"source": "github", "repo": "zz/plugins"}, "installLocation": str(mkt)}})
    tg.install(w, "pstack", version="1.0.0", sha=new)
    rc, out, err = tg.run(w, "read-diff", "pstack")
    assert rc == 2, out
    return w, out


BUG = "skills/poteto-mode/playbooks/bug-fix.md"
NOTE_FULL = "- 저장소 전체를 셌다(마켓 목록 파일에서 이 꾸러미의 폴더를 읽지 못함)"


def _two(source_pstack="./plugins/pstack"):
    plugins = [{"name": "pstack", "source": source_pstack}, {"name": "other", "source": "./plugins/other"}]
    return {"name": "cursor-plugins", "plugins": plugins}


def test_010_two_plugins(tmp_path):
    old = {"plugins/pstack/" + BUG: "one\n", "plugins/other/" + BUG: "one\n"}
    new = {"plugins/other/" + BUG: "one\ntwo\n", "plugins/other/hooks/h.json": "{}\n"}      # 남의 꾸러미 폴더만 바뀜
    w, out = _mk010(tmp_path, (_two(), _two()), old, new)
    lines = out.splitlines()
    assert "- 바뀐 파일 수: 0" in lines
    assert "- 절차 파일에서 바뀐 줄 수: 0" in lines
    assert "- hooks/ 아래 바뀐 것: 없음" in lines
    i = lines.index("- hooks/ 아래 바뀐 것: 없음")
    assert lines[i + 1] == "- 마켓 목록 파일(.claude-plugin/marketplace.json) 바뀜: 없음"
    assert NOTE_FULL not in lines


def test_010_own_folder_counted(tmp_path):
    old = {"plugins/pstack/" + BUG: "one\n", "plugins/other/" + BUG: "one\n"}
    new = {"plugins/pstack/" + BUG: "one\ntwo\n", "plugins/pstack/hooks/h.json": "{}\n", "plugins/other/" + BUG: "one\ntwo\n"}
    w, out = _mk010(tmp_path, (_two(), _two()), old, new)
    lines = out.splitlines()
    assert "- 바뀐 파일 수: 2" in lines
    assert "- 절차 파일에서 바뀐 줄 수: 1" in lines
    assert "- hooks/ 아래 바뀐 것: 있음" in lines
    assert "- 마켓 목록 파일(.claude-plugin/marketplace.json) 바뀜: 없음" in lines


def test_010_manifest_only(tmp_path):
    old = {"plugins/pstack/" + BUG: "one\n", "plugins/other/" + BUG: "one\n"}
    changed = _two()
    changed["plugins"].append({"name": "third", "source": "./plugins/third"})
    w, out = _mk010(tmp_path, (_two(), changed), old, {})            # 목록 파일만 바뀜
    lines = out.splitlines()
    assert "- 바뀐 파일 수: 0" in lines
    assert "- 마켓 목록 파일(.claude-plugin/marketplace.json) 바뀜: 있음" in lines


def test_010_not_relative(tmp_path):
    old = {BUG: "one\n"}
    new = {BUG: "one\ntwo\n"}
    obj = {"name": "cursor-plugins", "plugins": [{"name": "pstack", "source": {"source": "github", "repo": "zz/plugins"}}]}
    w, out = _mk010(tmp_path, (obj, obj), old, new)
    lines = out.splitlines()
    assert "- 바뀐 파일 수: 1" in lines                                  # 저장소 전체를 센다
    assert NOTE_FULL in lines
    assert not [l for l in lines if l.startswith("- 마켓 목록 파일(")]


def test_010_no_list_file_counts_whole_repo(tmp_path):
    w, out = _mk010(tmp_path, None, {BUG: "one\n"}, {BUG: "one\ntwo\n"})
    lines = out.splitlines()
    assert "- 바뀐 파일 수: 1" in lines
    assert NOTE_FULL in lines
    assert lines.index(NOTE_FULL) == lines.index("- hooks/ 아래 바뀐 것: 없음") + 1


# ---------- 묶음 ② 판정 J — _pack_root가 이상한 길이면 저장소 전체를 센다 ----------

@pytest.mark.parametrize("source", ["./.", "./a/./b", "./a//b", "./a\\b"])
def test_010_odd_source_counts_whole_repo(tmp_path, source):
    old = {BUG: "one\n"}
    new = {BUG: "one\ntwo\n"}
    w, out = _mk010(tmp_path, (_two(source), _two(source)), old, new)
    lines = out.splitlines()
    assert "- 바뀐 파일 수: 1" in lines                                  # 저장소 전체를 센다
    assert NOTE_FULL in lines
    assert not [l for l in lines if l.startswith("- 마켓 목록 파일(")]


def test_010_trailing_slash_narrows(tmp_path):
    old = {"a/" + BUG: "one\n", "plugins/other/" + BUG: "one\n"}
    new = {"a/" + BUG: "one\ntwo\n", "plugins/other/" + BUG: "one\ntwo\n"}
    w, out = _mk010(tmp_path, (_two("./a/"), _two("./a/")), old, new)
    lines = out.splitlines()
    assert "- 바뀐 파일 수: 1" in lines
    assert "- 마켓 목록 파일(.claude-plugin/marketplace.json) 바뀜: 없음" in lines
    assert NOTE_FULL not in lines


# ---------- 묶음 ② 판정 K — 절에 남의 글을 싣지 않는다 ----------

ODD_KEY = "x\n## 할 일\n- examplectl stop-all;@devkit-shelf"
ODD_LINE = "- 줄 없이 켜져 있음: 이름의 꼴이 맞지 않는 열쇠 1개 — 이 프로젝트의 로컬 설정(.claude/settings.local.json)을 사람이 본다"
NOPROJ = "<이 프로젝트 폴더>"


def test_odd_key_counted_not_listed(G, tmp_path):
    w = gw(tmp_path)
    enable(w, ODD_KEY)
    st = state_of(G, w)
    assert st["unlisted"] == [] and st["norecord"] == []
    assert st["odd"] == 1
    assert st["asks"] == 1
    assert "examplectl" not in json.dumps(st, ensure_ascii=False)


def test_odd_key_none_when_shapes_fit(G, tmp_path):
    w = gw(tmp_path)
    enable(w, "stray-one@devkit-shelf")
    enable(w, "made@devkit-shelf")                                      # made는 꼴을 넘는다
    st = state_of(G, w)
    assert st["odd"] == 0
    assert [u["name"] for u in st["unlisted"]] == ["made", "stray-one"]


def test_odd_key_section_line_and_no_text(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    enable(w, ODD_KEY)
    data = td.dd(doctor, w, repo)
    assert data["grown"]["odd"] == 1 and data["grown"]["asks"] == 1
    text = doctor.diag_text(data)
    assert "examplectl" not in text and "stop-all" not in text
    assert text.splitlines().count("## 할 일") == 1
    section = grown_section(text)
    assert section == ["## 자란 도구", ODD_LINE]
    assert "- [승인] 자란 도구 절의 물을 것 1개 — 절에 보인 줄을 하나씩 묻는다" in text.splitlines()


def test_odd_key_line_follows_unlisted_lines(doctor, tmp_path):
    w, repo = diag(doctor, tmp_path)
    enable(w, "stray-one@devkit-shelf")
    enable(w, ODD_KEY)
    section = grown_section(doctor.diag_text(td.dd(doctor, w, repo)))
    assert section == ["## 자란 도구", "- 줄 없이 켜져 있음: stray-one → grown.py drop stray-one --project %s" % project_arg(w), ODD_LINE]


def _in(w, proj):
    out = dict(w)
    out["proj"] = proj
    return out


def _cmd_parts(cmd):
    import shlex
    return shlex.split(cmd)


def test_project_path_with_space_is_one_piece(G, tmp_path):
    w = gw(tmp_path)
    proj = tmp_path / "my proj"
    proj.mkdir()
    w2 = _in(w, proj)
    enable(w2, "stray-one@devkit-shelf")
    cmd = state_of(G, w2)["unlisted"][0]["cmd"]
    parts = _cmd_parts(cmd)
    assert parts[:3] == ["grown.py", "drop", "stray-one"] and parts[3] == "--project" and len(parts) == 5
    assert parts[4] == str(proj)


def test_project_path_with_space_under_home_keeps_tilde(G, tmp_path):
    w = gw(tmp_path)
    proj = Path(w["home"]) / "my proj"
    proj.mkdir()
    w2 = _in(w, proj)
    enable(w2, "stray-one@devkit-shelf")
    cmd = state_of(G, w2)["unlisted"][0]["cmd"]
    assert cmd.endswith("--project ~/'my proj'")
    parts = _cmd_parts(cmd)
    assert len(parts) == 5 and parts[4] == "~/my proj"


def test_project_path_with_quote_is_one_piece(G, tmp_path):
    w = gw(tmp_path)
    proj = tmp_path / "it's here"
    proj.mkdir()
    w2 = _in(w, proj)
    enable(w2, "stray-one@devkit-shelf")
    parts = _cmd_parts(state_of(G, w2)["unlisted"][0]["cmd"])
    assert len(parts) == 5 and parts[4] == str(proj)


def test_project_path_with_newline_is_placeholder(G, tmp_path):
    w = gw(tmp_path)
    proj = tmp_path / "a\nb"
    proj.mkdir()
    w2 = _in(w, proj)
    enable(w2, "stray-one@devkit-shelf")
    enable(w2, "lost-one@devkit-shelf")
    add_tool(w2, name="lost-one", when=before(1))
    st = state_of(G, w2)
    assert st["unlisted"][0]["cmd"] == "grown.py drop stray-one --project " + NOPROJ
    assert st["norecord"][0]["cmd"] == "grown.py on lost-one --project " + NOPROJ
    for cmd in (st["unlisted"][0]["cmd"], st["norecord"][0]["cmd"]):
        assert "\n" not in cmd


def test_project_path_placeholder_in_every_command_place(G, tmp_path):
    w = gw(tmp_path)
    proj = tmp_path / "a\nb"
    proj.mkdir()
    w2 = _in(w, proj)
    add_tool(w2, name="off-one", when=before(1))
    add_row(w2, tool="off-one")                                          # 꺼져 있고 쓴 줄이 있다 → on 명령
    add_tool(w2, name="gone-one", on_shelf=False, when=before(1))        # 선반에 없다 → put --again 명령
    add_tool(w2, name="retired-one", state="내려 둠", when=before(1))
    enable(w2, "retired-one@devkit-shelf")                               # 내려 둠인데 켜져 있다 → drop 명령
    add_tool(w2, name="chg-one", when=before(1))
    put_skill(w2, "chg-one", text="다른 글\n")                           # 적어 둔 지문과 다르다 → 바뀜 글
    st = state_of(G, w2)
    cmds = [t["cmd"] for t in st["tools"] if t["cmd"] is not None]
    assert len(cmds) == 4
    for cmd in cmds:
        assert "\n" not in cmd and NOPROJ in cmd and cmd.count("--project") == cmd.count(NOPROJ), cmd


def test_project_path_plain_unchanged(G, tmp_path):
    w = gw(tmp_path)
    enable(w, "stray-one@devkit-shelf")
    cmd = state_of(G, w)["unlisted"][0]["cmd"]
    assert cmd == "grown.py drop stray-one --project %s" % w["proj"]
