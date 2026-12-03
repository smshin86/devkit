"""대화 시작 덩이(`python3 grown.py` — 인자 없음 · 훅 셋째 항목) 시험.

모두 `python3 -B <grown.py>`를 가짜 홈 env · stdin `{"cwd": <프로젝트>}`로 돌린다 — 진짜 홈 · 진짜 claude · 망에 닿지 않는다.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import grownkit
from grownkit import row_cells, tool_cells, world

sys.dont_write_bytecode = True

KIT = grownkit.KIT
GROWN = grownkit.GROWN
NAME = "example-notes"
OTHER = "example-other"
DRAFT = "example-draft"
HEAD = "이 PC에서 자란 줄(자란 줄 파일에서 꼴이 맞는 줄만 실었다 — 2–4번 줄의 도구와 줄이 없던 일의 도구만 바꾼다):"
KINDS5 = ("살펴보기", "글", "조사", "설계", "그 밖")


@pytest.fixture
def G():
    with grownkit.loaded() as mod:
        yield mod


def want(*lines):
    return HEAD + "\n" + "".join(l + "\n" for l in lines)


def call(name):
    return "Skill `%s:%s`" % (name, name)


# ---------- 상태를 손으로 만드는 도우미 ----------

def shelf_skill(w, name, made=False):
    base = Path(w["home"]) / ".devkit-grow" / "shelf"
    return (base / "made" if made else base / "found" / name) / "skills" / name


def put_skill(w, name=NAME, made=False, text="본문 하나\n", big=0):
    """선반에 스킬 폴더를 쓰고 지문을 돌려준다. big > 0이면 230 KiB 파일을 그만큼 더한다."""
    G = grownkit.load_grown()
    skill = shelf_skill(w, name, made)
    files = {"SKILL.md": "---\nname: %s\ndescription: 지어낸 설명\n---\n%s" % (name, text)}
    for i in range(big):
        files["ref/part%d.md" % i] = b"x" * (230 * 1024)
    grownkit.write_skill(skill, files)
    return G.fingerprint(G.disk_entries(str(skill))[0])


def append_line(w, which, cells):
    p = Path(w["home"]) / ".devkit-grow" / "tools" / which
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(str(p), "a", encoding="utf-8") as f:
        f.write("- " + " | ".join(cells) + "\n")


def add_tool(w, name=NAME, made=False, state="씀", when="2026-12-01 09:00:00Z", on_shelf=True, big=0, sha=None):
    fp = put_skill(w, name, made, big=big) if on_shelf else "e" * 64
    append_line(w, "tools.md", tool_cells(name=name, when=when, sort="만든 스킬" if made else "찾은 스킬", sha=sha or fp, state=state))
    return fp


def add_row(w, tool=NAME, at="줄 2", state="씀", why="-", when="2026-12-01 09:00:00Z"):
    append_line(w, "rows.md", row_cells(when=when, at=at, tool=tool, state=state, why=why))


def enable(w, key=NAME + "@devkit-shelf", value=True):
    f = Path(w["proj"]) / ".claude" / "settings.local.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    data.setdefault("enabledPlugins", {})[key] = value
    f.write_text(json.dumps(data), encoding="utf-8")


def put_results(w, lines):
    p = Path(w["home"]) / ".devkit-grow" / "results" / "results.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(l + "\n" for l in lines), encoding="utf-8")


def rline(day, tool=NAME, word="답 없음", row="3", kind="글"):
    return "- 2026-11-%02d 09:00:00Z | %s | %s | %s | %s | -" % (day, kind, row, tool, word)


def session(w, stdin=None, code=None):
    """→ (종료 코드, stdout 바이트 글). 기본 stdin은 `{"cwd": <프로젝트>}`."""
    if stdin is None:
        stdin = json.dumps({"cwd": str(w["proj"])}).encode("utf-8")
    argv = [sys.executable, "-B", str(GROWN)] if code is None else [sys.executable, "-B", "-c", code]
    p = subprocess.run(argv, env=w["env"], cwd=str(w["proj"]), input=stdin, capture_output=True, timeout=60)
    assert p.stderr == b""
    return p.returncode, p.stdout.decode("utf-8")


def project_arg(G, w):
    return G._project_arg(str(w["proj"]), w["home"])


# ---------- 빈 출력 · 고장 ----------

def test_session_no_files_empty(tmp_path):
    w = world(tmp_path)
    rc, out = session(w)
    assert rc == 0 and out == ""
    assert not (Path(w["home"]) / ".devkit-grow").exists()


def test_session_broken_rows_empty(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    enable(w)
    (Path(w["home"]) / ".devkit-grow" / "tools" / "rows.md").mkdir()
    rc, out = session(w)
    assert rc == 0 and out == ""


def test_session_broken_tools_empty(tmp_path):
    w = world(tmp_path)
    add_row(w)
    p = Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md"
    p.write_bytes(b"\xff\xfe\x00")
    rc, out = session(w)
    assert rc == 0 and out == ""


@pytest.mark.parametrize("stdin", [b"{not json", b"", b"\xff\xfe", b"[]", b'{"cwd": 3}'])
def test_session_bad_stdin_zero(tmp_path, stdin):
    w = world(tmp_path)
    rc, out = session(w, stdin=stdin)
    assert rc == 0 and out == ""


def test_session_header_text_and_nothing_written(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w)
    enable(w)
    root = Path(w["home"])
    snap = sorted((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file())
    proj_snap = sorted(str(p) for p in Path(w["proj"]).rglob("*"))
    rc, out = session(w)
    assert rc == 0 and out.splitlines()[0] == HEAD and out.endswith("\n") and not out.endswith("\n\n")
    assert sorted((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()) == snap
    assert sorted(str(p) for p in Path(w["proj"]).rglob("*")) == proj_snap


# ---------- 줄 ----------

def test_session_use_line(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w, why="셋째 주")
    enable(w)
    rc, out = session(w)
    assert rc == 0
    assert out == want("- 2번 줄 — %s 를 먼저 쓴다: 셋째 주" % call(NAME))


def test_session_use_line_without_when(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w)
    enable(w)
    assert session(w)[1] == want("- 2번 줄 — %s 를 먼저 쓴다" % call(NAME))


def test_session_trial_line(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w, state="시험 중", why="이번 달")
    enable(w)
    assert session(w)[1] == want("- 2번 줄 — 시험 중(세 건을 본다): %s 를 먼저 쓴다: 이번 달" % call(NAME))


def test_session_pack_tool_line(tmp_path):
    ids = [t["id"] for t in json.loads((KIT / "tools.json").read_text(encoding="utf-8"))["tools"] if t.get("use") is True]
    assert ids
    w = world(tmp_path)
    add_row(w, tool=ids[0], at="줄 3")
    rc, out = session(w)
    assert rc == 0 and out == want("- 3번 줄 — %s 를 먼저 쓴다" % ids[0])


def test_session_made_use_line(tmp_path):
    w = world(tmp_path)
    add_tool(w, DRAFT, made=True)
    add_row(w, tool="made:" + DRAFT, at="종류 조사")
    enable(w, "made@devkit-shelf")
    assert session(w)[1] == want("- 종류 「조사」 — Skill `made:%s` 를 먼저 쓴다" % DRAFT)


def test_session_order_by_place_then_state(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_tool(w, OTHER)
    enable(w)
    enable(w, OTHER + "@devkit-shelf")
    add_row(w, NAME, "종류 설계")
    add_row(w, OTHER, "종류 글")
    add_row(w, OTHER, "줄 4", "시험 중")
    add_row(w, NAME, "줄 4", "씀")
    add_row(w, NAME, "줄 2", "씀")
    lines = session(w)[1].splitlines()[1:]
    assert [l.split(" — ")[0] for l in lines] == ["- 2번 줄", "- 4번 줄", "- 4번 줄", "- 종류 「글」", "- 종류 「설계」"]
    assert call(NAME) in lines[1] and "시험 중" not in lines[1] and "시험 중" in lines[2]       # 같은 자리 안에서는 씀이 앞


def test_session_disabled_shows_on(G, tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w)
    rc, out = session(w)
    assert rc == 0
    assert out == want("- 2번 줄 — %s 는 이 프로젝트에 꺼져 있다. 쓰려면 켜는 줄을 사용자에게 보인다: grown.py on %s --project %s"
                       % (NAME, NAME, project_arg(G, w)))


def test_session_disabled_made_shows_on_made(G, tmp_path):
    w = world(tmp_path)
    add_tool(w, DRAFT, made=True)
    add_row(w, tool="made:" + DRAFT, at="줄 3")
    assert session(w)[1] == want("- 3번 줄 — made:%s 는 이 프로젝트에 꺼져 있다. 쓰려면 켜는 줄을 사용자에게 보인다: grown.py on made --project %s"
                                 % (DRAFT, project_arg(G, w)))


def test_session_disabled_without_row_hidden(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    assert session(w) == (0, "")
    add_row(w, state="그대로")            # 그대로 줄은 살아 있는 줄이 아니다
    assert session(w) == (0, "")


def test_session_print_differs_not_used(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w)
    enable(w)
    (shelf_skill(w, NAME) / "SKILL.md").write_text("---\nname: %s\ndescription: 바뀐 설명\n---\n바뀐 본문\n" % NAME, encoding="utf-8")
    rc, out = session(w)
    assert rc == 0
    assert out == want("쓰지 않는다: %s — 선반의 글이 적어 둔 것과 다르다(doctor로 본다)" % NAME)
    assert "먼저 쓴다" not in out


def test_session_print_differs_without_row(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    enable(w)
    (shelf_skill(w, NAME) / "SKILL.md").write_text("바뀜\n", encoding="utf-8")
    assert session(w)[1] == want("쓰지 않는다: %s — 선반의 글이 적어 둔 것과 다르다(doctor로 본다)" % NAME)


def test_session_missing_shelf_skill_not_used(tmp_path):
    w = world(tmp_path)
    add_tool(w, on_shelf=False)
    add_row(w)
    enable(w)
    rc, out = session(w)
    assert rc == 0 and "먼저 쓴다" not in out


def test_session_retired_enabled(G, tmp_path):
    w = world(tmp_path)
    add_tool(w, when="2026-11-01 09:00:00Z")
    add_tool(w, state="내려 둠", when="2026-12-01 09:00:00Z")
    enable(w)
    rc, out = session(w)
    assert rc == 0
    assert out == want("내려 둠인데 켜져 있다: %s — 끄는 줄을 사용자에게 보인다: grown.py drop %s --project %s" % (NAME, NAME, project_arg(G, w)))


def test_session_bad_line_skipped(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_tool(w, OTHER)
    enable(w)
    add_row(w, NAME, "줄 2")
    p = Path(w["home"]) / ".devkit-grow" / "tools" / "rows.md"
    with open(str(p), "a", encoding="utf-8") as f:
        f.write("- 2026-12-01 09:00:00Z | 줄 3 | %s | 몰라 | -\n" % OTHER)           # 상태가 틀린 줄
        f.write("이건 줄이 아니다 %s\n" % OTHER)
    rc, out = session(w)
    assert rc == 0
    assert out == want("- 2번 줄 — %s 를 먼저 쓴다" % call(NAME))
    assert OTHER not in out


def test_session_unlisted_tool_hidden(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w, "example-ghost", "줄 2")
    add_row(w, NAME, "줄 3", "내려 둠")
    enable(w)
    assert session(w) == (0, "")


def test_session_latest_row_wins(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    enable(w)
    add_row(w, NAME, "줄 2", "씀", when="2026-11-01 09:00:00Z")
    add_row(w, NAME, "줄 2", "내려 둠", when="2026-12-01 09:00:00Z")
    assert session(w) == (0, "")


# ---------- 신호 ----------

def test_session_signals_review2(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    put_results(w, [rline(d, word="같음") for d in (1, 2, 3, 4)])
    rc, out = session(w)
    assert rc == 0
    assert out == want("다시 볼 때: 3번 줄 · %s(「같음」이 세 번 이어졌다) — 그 줄의 일이 오면 devkit:seek" % NAME)


def test_session_signals_review1_and_full(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_tool(w, OTHER)
    enable(w, OTHER + "@devkit-shelf")
    add_row(w, OTHER, "줄 4", "시험 중", when="2026-10-01 09:00:00Z")
    put_results(w, [rline(d, OTHER, "덕", "4", "고치기") for d in (1, 2, 3)] + [rline(5, NAME, "탓", "2", "고치기")])
    rc, out = session(w)
    assert rc == 0
    assert out == want("- 4번 줄 — 시험 중(세 건을 본다): %s 를 먼저 쓴다" % call(OTHER),
                       "시험이 찼다: 4번 줄 · %s — 다음 끝 보고에서 바꿀지 · 내려 둘지 묻는다" % OTHER,
                       "다시 볼 때: 2번 줄 · %s(마지막 한마디가 「탓」이다) — 그 줄의 일이 오면 devkit:seek" % NAME)


def test_session_signal_masks_unknown_tool(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    put_results(w, [rline(1, "example-ghost", "탓", "2", "고치기")])
    rc, out = session(w)
    assert rc == 0 and "example-ghost" not in out
    assert out == want("다시 볼 때: 2번 줄 · 목록에 없는 도구(마지막 한마디가 「탓」이다) — 그 줄의 일이 오면 devkit:seek")


def test_session_no_results_read_when_nothing_grown(tmp_path):
    w = world(tmp_path)
    put_results(w, [rline(d, word="같음") for d in (1, 2, 3, 4)])
    assert session(w) == (0, "")                                   # 자란 줄도 도구 줄도 없으면 결과 줄도 읽지 않고 끝


# ---------- 판정 Y · Z — 그대로 줄은 상태를 바꾸지 않는다 · review2는 받는 이름만 ----------

def pack_id(use):
    tools = json.loads((KIT / "tools.json").read_text(encoding="utf-8"))["tools"]
    ids = [t["id"] for t in tools if t.get("use") is use]
    assert ids
    return ids[0]


def test_session_use_line_stays_after_keep(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    enable(w)
    add_row(w, NAME, "줄 3", "씀", when="2026-11-20 09:00:00Z")
    add_row(w, NAME, "줄 3", "그대로", when="2026-12-01 09:00:00Z")
    put_results(w, [rline(d, word="같음") for d in (1, 2, 3)])
    rc, out = session(w)
    assert rc == 0
    assert out == want("- 3번 줄 — %s 를 먼저 쓴다" % call(NAME))              # 줄은 남고 review2만 꺼진다


def test_session_trial_and_full_stay_after_keep(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    enable(w)
    add_row(w, NAME, "줄 4", "시험 중", when="2026-10-01 09:00:00Z")
    add_row(w, NAME, "줄 4", "그대로", when="2026-12-01 09:00:00Z")
    put_results(w, [rline(d, NAME, "덕", "4", "고치기") for d in (1, 2, 3)])
    rc, out = session(w)
    assert rc == 0
    assert out == want("- 4번 줄 — 시험 중(세 건을 본다): %s 를 먼저 쓴다" % call(NAME),
                       "시험이 찼다: 4번 줄 · %s — 다음 끝 보고에서 바꿀지 · 내려 둘지 묻는다" % NAME)


def test_session_retired_then_keep_not_revived(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    enable(w)
    add_row(w, NAME, "줄 2", "씀", when="2026-11-01 09:00:00Z")
    add_row(w, NAME, "줄 2", "내려 둠", when="2026-11-10 09:00:00Z")
    add_row(w, NAME, "줄 2", "그대로", when="2026-12-01 09:00:00Z")
    assert session(w) == (0, "")


def test_session_review2_only_usable_names(tmp_path):
    w = world(tmp_path)
    add_tool(w)

    def same(tool, row):
        return [rline(d, tool, "같음", row) for d in (1, 2, 3)]
    put_results(w, same("Example.Tool", "3") + same(pack_id(False), "4") + same("example-ghost", "3") + same(NAME, "2"))
    rc, out = session(w)
    assert rc == 0
    assert out == want("다시 볼 때: 2번 줄 · %s(「같음」이 세 번 이어졌다) — 그 줄의 일이 오면 devkit:seek" % NAME)


# ---------- 크기 ----------

def test_session_over_2000(tmp_path):
    w = world(tmp_path)
    names = (NAME, OTHER, "example-third")
    for n in names:
        add_tool(w, n)                                             # 켜지 않는다 — 꺼져 있다 줄이 길다
    places = ("줄 2", "줄 3", "줄 4") + tuple("종류 " + k for k in KINDS5)
    for n in names:
        for p in places:
            add_row(w, n, p)
    rc, out = session(w)
    assert rc == 0
    assert len(out) <= 2000 and out.endswith("\n") and not out.endswith("\n\n")
    lines = out.splitlines()
    assert lines[0] == HEAD
    tail = lines[-1]
    assert tail.startswith("외 ") and tail.endswith("줄 — doctor로 본다")
    n_cut = int(tail[2:-len("줄 — doctor로 본다")])
    shown = lines[1:-1]
    assert n_cut >= 1 and len(shown) + n_cut == len(names) * len(places)
    assert shown[0].startswith("- 2번 줄 — ")                       # 뒤에서부터 덜어 낸다


def test_session_print_read_cap(tmp_path):
    w = world(tmp_path)
    names = ("example-aaa", "example-bbb", "example-ccc")           # 하나에 약 920 KiB — 둘까지 읽고 셋째는 한도를 넘는다
    for i, n in enumerate(names):
        add_tool(w, n, big=4)
        enable(w, n + "@devkit-shelf")
        add_row(w, n, "줄 %d" % (2 + i))
    rc, out = session(w)
    assert rc == 0
    lines = out.splitlines()
    assert lines[0] == HEAD
    assert "- 2번 줄 — %s 를 먼저 쓴다" % call("example-aaa") in lines
    assert "- 3번 줄 — %s 를 먼저 쓴다" % call("example-bbb") in lines
    assert not any("example-ccc" in l and "먼저 쓴다" in l for l in lines)
    assert lines.count("견주지 못했다 — doctor로 본다") == 1


# ---------- 다른 프로그램을 부르지 않는다 ----------

def test_session_no_subprocess(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    add_row(w, why="셋째 주")
    enable(w)
    put_results(w, [rline(d, word="같음") for d in (1, 2, 3)])
    rc, base = session(w)
    assert rc == 0 and "먼저 쓴다" in base and "다시 볼 때" in base
    code = ("import subprocess, sys, runpy\nsubprocess.run = None\nsubprocess.Popen = None\n"
            "sys.argv = [%r]\nrunpy.run_path(%r, run_name='__main__')\n" % (str(GROWN), str(GROWN)))
    rc2, out = session(w, code=code)
    assert rc2 == 0 and out == base
    src = GROWN.read_text(encoding="utf-8")
    body = src[src.index("# ---------- 대화 시작 덩이"):src.index('if __name__ == "__main__"')]
    assert "def session_main" in body and "subprocess" not in body and "run_claude" not in body and "run_git" not in body


def test_session_main_with_args_still_usage(tmp_path):
    w = world(tmp_path)
    p = subprocess.run([sys.executable, "-B", str(GROWN), "nope"], env=w["env"], cwd=str(w["proj"]), stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=60)
    assert p.returncode == 2 and p.stdout.decode("utf-8").startswith("grown nope: 거절")


def test_session_double_tool_cases_count_for_full(tmp_path):
    w = world(tmp_path)
    add_tool(w)
    enable(w)
    add_row(w, NAME, "줄 2", "시험 중", when="2026-10-01 09:00:00Z")
    put_results(w, [rline(d, NAME + ":" + NAME, w_, "2", "고치기") for d, w_ in ((1, "덕"), (2, "같음"), (3, "덕"))])
    rc, out = session(w)
    assert rc == 0
    assert out == want("- 2번 줄 — 시험 중(세 건을 본다): %s 를 먼저 쓴다" % call(NAME),
                       "시험이 찼다: 2번 줄 · %s — 다음 끝 보고에서 바꿀지 · 내려 둘지 묻는다" % NAME)
