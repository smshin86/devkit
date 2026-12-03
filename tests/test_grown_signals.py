"""신호 여섯(`grown.signals` · `grown.result_signals`) · `row` · results.py의 신호 길 시험.

모두 가짜 홈 · 가짜 프로젝트 아래에서 돈다 — 진짜 홈 · `~/.devkit-grow` · claude · 망에 닿지 않는다.
"""
import datetime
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
SCRIPTS = grownkit.SCRIPTS
RESULTS = SCRIPTS / "results.py"
NOW = "2026-12-03 10:00:00Z"
FORM = "%Y-%m-%d %H:%M:%SZ"
NOTES = "example-notes"
OTHER = "example-other"
DRAFT = "example-draft"
SEEK = "`devkit:seek`"


def before(days, base=NOW):
    return (datetime.datetime.strptime(base, FORM) - datetime.timedelta(days=days)).strftime(FORM)


@pytest.fixture
def G():
    with grownkit.loaded() as mod:
        yield mod


# ---------- 가짜 홈에 줄을 쓰는 도우미 ----------

def tline(name=NOTES, when=None, state="씀", made=False):
    return "- " + " | ".join(tool_cells(name=name, when=when or before(5), sort="만든 스킬" if made else "찾은 스킬", state=state))


def rwline(at="줄 2", tool=NOTES, state="씀", when=None, why="-"):
    return "- " + " | ".join(row_cells(when=when or before(5), at=at, tool=tool, state=state, why=why))


def rline(when, kind="조사", row="2", tool=NOTES, word="답 없음", why="-"):
    return "- " + " | ".join((when, kind, row, tool, word, why))


def put_results(w, lines):
    p = Path(w["home"]) / ".devkit-grow" / "results" / "results.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(l + "\n" for l in lines), encoding="utf-8")
    return p


def rows_path(w):
    return Path(w["home"]) / ".devkit-grow" / "tools" / "rows.md"


def make_world(tmp_path, results=(), rows=(), tools=None):
    w = world(tmp_path)
    grownkit.put_list(w, "tools.md", [tline()] if tools is None else list(tools))
    if rows:
        grownkit.put_list(w, "rows.md", list(rows))
    put_results(w, list(results))
    return w


def listed(G, w):
    """`list`의 `## 신호` 절 → 글 목록(`- ` 뗌 · `없음`이면 빈 목록)."""
    rc, out = grownkit.run(G, ["list", "--project", str(w["proj"])], w, now=NOW)
    assert rc == 0, out
    lines = out.splitlines()
    i = lines.index("## 신호") + 1
    got = []
    while i < len(lines) and not lines[i].startswith("## "):
        got.append(lines[i][2:])
        i += 1
    return [] if got == ["없음"] else got


def review1_text(at="2번 줄", tool=NOTES):
    return "다시 볼 때: %s · %s — 마지막 한마디가 「탓」이다. 이 줄에 걸리는 다음 일에서 %s으로 다른 도구를 찾아본다" % (at, tool, SEEK)


def review2_text(at="3번 줄", tool=NOTES):
    return ("다시 볼 때: %s · %s — 「같음」이 세 번 이어졌다. 이 줄에 걸리는 다음 일에서 %s으로 다른 도구를 찾아본다"
            "(바꾸지 않기로 하면 `그대로` 줄로 끈다)" % (at, tool, SEEK))


def full_text(at="2번 줄", tool=NOTES):
    return ("시험이 찼다: %s · %s — 시험 중 줄 뒤에 답한 건이 세 건이다. 새 도구와 옛 도구의 한마디를 나란히 보이고 바꿀지 · 내려 둘지 묻는다" % (at, tool))


def raise_text(c, kind="조사", tool=NOTES):
    return "줄을 올릴 때: 종류 「%s」 · %s — 「덕」이 %d번이다. 「%s에는 %s를 먼저 쓴다」를 줄로 올릴지 묻는다" % (kind, tool, c, kind, tool)


def make_text(first_time, why, kind="조사"):
    return ("만들지 물을 때: 종류 「%s」 — 도구 없이 한 건이 90일 안에 둘이다(앞 건: %s · 「%s」). "
            "끝 보고의 한마디 물음 바로 뒤에 한 줄로 「스킬로 만들어 둘까요」를 묻는다" % (kind, first_time, why))


# ---------- review1: 마지막 한마디가 「탓」 ----------

def test_review1_on_blame(G, tmp_path):
    w = make_world(tmp_path, [rline(before(3), "고치기", "2", NOTES, "탓", "낡았다")])
    assert listed(G, w) == [review1_text()]


def test_review1_not_for_tool_none(G, tmp_path):
    w = make_world(tmp_path, [rline(before(3), "고치기", "2", "없음", "탓", "도구가 없었다")])
    assert listed(G, w) == []


def test_review1_off_next_case_no_answer(G, tmp_path):
    w = make_world(tmp_path, [rline(before(3), "고치기", "2", NOTES, "탓", "낡았다"), rline(before(2), "글", "2", NOTES, "답 없음")])
    assert listed(G, w) == []


def test_review1_off_keep_row(G, tmp_path):
    lines = [rline(before(3), "고치기", "2", NOTES, "탓", "낡았다")]
    w = make_world(tmp_path, lines, rows=[rwline("줄 2", NOTES, "그대로", before(1))])
    assert listed(G, w) == []
    w2 = make_world(tmp_path / "b", lines, rows=[rwline("줄 2", NOTES, "그대로", before(4))])      # 건보다 앞선 줄은 끄지 못한다
    assert listed(G, w2) == [review1_text()]


# ---------- review2: 「같음」이 세 번 ----------

def same_cases(n, row="3"):
    return [rline(before(10 - i), "글", row, NOTES, "같음") for i in range(n)]


def test_review2_at_three(G, tmp_path):
    assert listed(G, make_world(tmp_path / "a", same_cases(2))) == []
    assert listed(G, make_world(tmp_path / "b", same_cases(3))) == [review2_text()]


def test_review2_stays_at_four_in_session(G, tmp_path):
    w4 = make_world(tmp_path / "four", same_cases(4))
    assert listed(G, w4) == [review2_text()]                                  # list(조건이 맞는 동안)
    cells4 = ("%s" % before(7), "글", "3", NOTES, "같음", "-")
    assert G.result_signals("answer", w4["home"], cells4, NOW, None) == []   # 답한 직후에는 꼭 셋일 때만
    w3 = make_world(tmp_path / "three", same_cases(3))
    cells3 = (before(8), "글", "3", NOTES, "같음", "-")
    assert G.result_signals("answer", w3["home"], cells3, NOW, None) == [review2_text()]


def test_review2_off_keep_row(G, tmp_path):
    w = make_world(tmp_path / "a", same_cases(3), rows=[rwline("줄 3", NOTES, "그대로", before(1))])
    assert listed(G, w) == []
    w2 = make_world(tmp_path / "b", same_cases(3), rows=[rwline("줄 3", NOTES, "씀", before(11))])    # 이어짐 첫 건보다 앞선 줄
    assert listed(G, w2) == [review2_text()]


def test_review2_breaks_on_other_word(G, tmp_path):
    a = [rline(before(10), "글", "3", NOTES, "같음"), rline(before(9), "글", "3", NOTES, "같음"), rline(before(8), "글", "3", NOTES, "덕"),
         rline(before(7), "글", "3", NOTES, "같음"), rline(before(6), "글", "3", NOTES, "같음")]
    assert listed(G, make_world(tmp_path / "a", a)) == []
    b = same_cases(3) + [rline(before(2), "글", "3", NOTES, "덕")]
    assert listed(G, make_world(tmp_path / "b", b)) == []


def test_review2_not_for_tool_none(G, tmp_path):
    lines = [rline(before(10 - i), "글", "3", "없음", "같음") for i in range(3)]
    assert listed(G, make_world(tmp_path, lines)) == []


# ---------- 답한 건 · 차례 ----------

def test_no_answer_not_counted(G, tmp_path):
    lines = [rline(before(10), "글", "3", NOTES, "같음"), rline(before(9), "글", "3", NOTES, "같음"),
             rline(before(8), "글", "3", NOTES, "답 없음"), rline(before(7), "글", "3", NOTES, "같음")]
    assert listed(G, make_world(tmp_path / "a", lines)) == [review2_text()]          # 답 없음은 건너뛰고 셋
    assert listed(G, make_world(tmp_path / "b", lines[:2] + lines[2:3])) == []        # 답한 건은 둘뿐


def test_order_by_first_time(G, tmp_path):
    # 파일에 늦게 나온 건도 차례는 처음 적은 시각이다 — 가장 늦은 건은 B(덕)
    a = [rline(before(2), "고치기", "2", NOTES, "덕"), rline(before(4), "고치기", "2", NOTES, "탓", "낡았다")]
    assert listed(G, make_world(tmp_path / "a", a)) == []
    # 한마디가 뒤에 적혀도(같은 시각 · 같은 건) 차례는 그대로다 — 가장 늦은 건은 B(답 없음)
    b = [rline(before(4), "고치기", "2", NOTES, "답 없음"), rline(before(2), "고치기", "2", NOTES, "답 없음"),
         rline(before(4), "고치기", "2", NOTES, "탓", "낡았다")]
    assert listed(G, make_world(tmp_path / "b", b)) == []
    # 늦은 건이 탓이면 뜬다
    c = [rline(before(2), "고치기", "2", NOTES, "탓", "낡았다"), rline(before(4), "고치기", "2", NOTES, "덕")]
    assert listed(G, make_world(tmp_path / "c", c)) == [review1_text()]


# ---------- full ----------

def full_world(tmp_path, answered, extra_rows=(), words=("덕", "같음", "덕", "같음")):
    lines = [rline(before(5 - i), "글", "2", NOTES, words[i % len(words)]) for i in range(answered)]
    return make_world(tmp_path, lines, rows=[rwline("줄 2", NOTES, "시험 중", before(6))] + list(extra_rows))


def test_full_at_three(G, tmp_path):
    assert listed(G, full_world(tmp_path / "a", 2)) == []
    assert listed(G, full_world(tmp_path / "b", 3, words=("덕", "같음", "덕"))) == [full_text()]
    early = [rline(before(8), "글", "2", NOTES, "덕"), rline(before(5), "글", "2", NOTES, "덕"), rline(before(4), "글", "2", NOTES, "덕")]
    w = make_world(tmp_path / "c", early, rows=[rwline("줄 2", NOTES, "시험 중", before(6))])        # 시험 중 줄 앞의 건은 세지 않는다
    assert listed(G, w) == []
    noans = [rline(before(5), "글", "2", NOTES, "덕"), rline(before(4), "글", "2", NOTES, "덕"), rline(before(3), "글", "2", NOTES, "답 없음")]
    w2 = make_world(tmp_path / "d", noans, rows=[rwline("줄 2", NOTES, "시험 중", before(6))])
    assert listed(G, w2) == []


def test_full_off_when_resolved(G, tmp_path):
    for i, state in enumerate(("씀", "내려 둠")):
        w = full_world(tmp_path / str(i), 3, extra_rows=[rwline("줄 2", NOTES, state, before(1))], words=("덕", "같음", "덕"))
        assert listed(G, w) == [], state
    # `그대로` 줄은 시험 중 줄을 풀지 않는다(판정 Y) — 시험이 찬 채로 남는다
    w = full_world(tmp_path / "keep", 3, extra_rows=[rwline("줄 2", NOTES, "그대로", before(1))], words=("덕", "같음", "덕"))
    assert listed(G, w) == [full_text()]


# ---------- raise ----------

def duk_cases(n, kind="조사", row="5", tool=NOTES):
    return [rline(before(20 - i), kind, row, tool, "덕") for i in range(n)]


def test_raise_at_3_and_6_only(G, tmp_path):
    for n in range(1, 8):
        got = listed(G, make_world(tmp_path / str(n), duk_cases(n)))
        want = [raise_text(n)] if n in (3, 6) else []
        assert got == want, n


def test_raise_none_when_row_exists(G, tmp_path):
    assert listed(G, make_world(tmp_path / "a", duk_cases(3), rows=[rwline("종류 조사", NOTES, "그대로", before(1))])) == []
    assert listed(G, make_world(tmp_path / "b", duk_cases(3), rows=[rwline("종류 조사", NOTES, "내려 둠", before(30))])) == []
    assert listed(G, make_world(tmp_path / "c", duk_cases(3), rows=[rwline("종류 글", NOTES, "씀", before(1))])) == [raise_text(3)]
    # row가 받는 이름이 아니면(목록에 줄이 없거나 내려 둠) 올리지 않는다
    assert listed(G, make_world(tmp_path / "d", duk_cases(3, tool=OTHER))) == []
    assert listed(G, make_world(tmp_path / "e", duk_cases(3), tools=[tline(when=before(9)), tline(when=before(3), state="내려 둠")])) == []


# ---------- make ----------

def test_make_exactly_two(G, tmp_path):
    lines = [rline(before(30), "조사", "5", "없음", "탓", "도구가 없었다"), rline(before(2), "조사", "5", "없음", "답 없음")]
    w = make_world(tmp_path, lines)
    assert listed(G, w) == [make_text(before(30), "도구가 없었다")]
    cells = (before(2), "조사", "5", "없음", "답 없음", "-")
    assert G.result_signals("add", w["home"], cells, before(2), None) == [make_text(before(30), "도구가 없었다")]


def test_make_not_three(G, tmp_path):
    lines = [rline(before(30), "조사", "5", "없음"), rline(before(20), "조사", "5", "없음"), rline(before(2), "조사", "5", "없음")]
    w = make_world(tmp_path, lines)
    assert listed(G, w) == []
    assert G.result_signals("add", w["home"], (before(2), "조사", "5", "없음", "답 없음", "-"), before(2), None) == []


def test_make_91_days_not_counted(G, tmp_path):
    # 90일은 지금(now)부터 센다(판정 AA) — 앞 건이 지금보다 90일을 넘게 앞서면 세지 않는다
    lines = [rline(before(93), "조사", "5", "없음"), rline(before(2), "조사", "5", "없음")]
    assert listed(G, make_world(tmp_path / "a", lines)) == []
    lines = [rline(before(91), "조사", "5", "없음"), rline(before(2), "조사", "5", "없음")]
    assert listed(G, make_world(tmp_path / "c", lines)) == []
    lines = [rline(before(90), "조사", "5", "없음"), rline(before(2), "조사", "5", "없음")]
    assert listed(G, make_world(tmp_path / "b", lines)) == [make_text(before(90), "-")]       # 꼭 90일 앞은 센다


def test_make_other_tool_or_kind_not_counted(G, tmp_path):
    lines = [rline(before(30), "조사", "5", NOTES), rline(before(2), "조사", "5", "없음")]
    assert listed(G, make_world(tmp_path / "a", lines)) == []
    lines = [rline(before(30), "설계", "5", "없음"), rline(before(2), "조사", "5", "없음")]
    assert listed(G, make_world(tmp_path / "b", lines)) == []


# ---------- 자리 ----------

def test_place_of_and_text(G):
    def case(kind, row):
        return ("2026-12-01 09:00:00Z", kind, row, NOTES, "덕", "-")
    assert G.place_of(case("고치기", "2")) == "줄 2"
    assert G.place_of(case("글", "4")) == "줄 4"
    assert G.place_of(case("조사", "5")) == "종류 조사"
    assert G.place_of(case("그 밖", "없음")) == "종류 그 밖"
    assert G.place_of(case("글", "1")) is None
    assert G.place_text("줄 2") == "2번 줄"
    assert G.place_text("종류 조사") == "종류 「조사」"


def test_code_kind_row5_no_place(G, tmp_path):
    def case(kind, row):
        return ("2026-12-01 09:00:00Z", kind, row, "없음", "답 없음", "-")
    for kind in ("고치기", "새로 만들기", "다듬기"):
        for row in ("5", "없음"):
            assert G.place_of(case(kind, row)) is None, (kind, row)
    lines = [rline(before(30), "새로 만들기", "없음", "없음"), rline(before(2), "새로 만들기", "5", "없음")]
    assert listed(G, make_world(tmp_path, lines)) == []                       # 코드 종류는 자리가 없어 만들지 신호도 없다


def test_row_none_counts_as_kind(G, tmp_path):
    lines = [rline(before(30), "설계", "없음", "없음", "탓", "도구가 없었다"), rline(before(2), "설계", "5", "없음")]
    assert listed(G, make_world(tmp_path, lines)) == [make_text(before(30), "도구가 없었다", "설계")]


def test_unknown_tool_masked(G, tmp_path):
    w = make_world(tmp_path, [rline(before(3), "고치기", "2", "example-ghost", "탓", "낡았다")])
    got = listed(G, w)
    assert got == [review1_text(tool="목록에 없는 도구")]
    assert "example-ghost" not in "\n".join(got)


def test_made_tool_known(G, tmp_path):
    w = make_world(tmp_path, [rline(before(3), "고치기", "2", "made:" + DRAFT, "탓", "낡았다")], tools=[tline(DRAFT, made=True)])
    assert listed(G, w) == [review1_text(tool="made:" + DRAFT)]


# ---------- stale ----------

def test_stale_in_list_and_doctor_state(G, tmp_path):
    w = make_world(tmp_path, tools=[tline(when=before(100))])
    want = "다시 볼 때: %s — 확인한 지 90일이 넘었다(마지막 확인 %s)" % (NOTES, before(100)[:10])
    assert listed(G, w) == [want]
    state = G.doctor_state(w["home"], w["cfg"], w["proj"], NOW, KIT)
    assert state["signals"] == [want[len("다시 볼 때: "):]]                       # doctor가 「다시 볼 때:」를 앞에 붙인다
    w2 = make_world(tmp_path / "b", rows=[rwline("줄 2", NOTES, "그대로", before(10))], tools=[tline(when=before(100))])
    assert listed(G, w2) == []                                                  # 그 도구를 적은 줄이 확인한 날을 늦춘다
    w3 = make_world(tmp_path / "c", tools=[tline(when=before(100), state="내려 둠")])
    assert listed(G, w3) == []


def test_list_shows_signals_in_order(G, tmp_path):
    lines = [rline(before(3), "고치기", "2", NOTES, "탓", "낡았다")] + duk_cases(3, "글", "5", OTHER)
    w = make_world(tmp_path, lines, tools=[tline(when=before(100)), tline(OTHER, when=before(2))])
    got = listed(G, w)
    heads = [g.split(":")[0] for g in got]
    assert heads == ["줄을 올릴 때", "다시 볼 때", "다시 볼 때"]
    assert "마지막 한마디" in got[1] and "확인한 지" in got[2]


# ---------- results.py: 결과 줄 끝의 신호 ----------

def results_run(tmp_path, w, *args, now=NOW):
    env = dict(w["env"])
    env["DEVKIT_RESULTS_NOW"] = now
    p = subprocess.run([sys.executable, "-B", str(RESULTS), *args], env=env, cwd=str(w["proj"]), stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=60)
    return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


def test_add_prints_make_signal(G, tmp_path):
    w = make_world(tmp_path, [rline(before(10), "조사", "5", "없음")])
    rc, out, err = results_run(tmp_path, w, "add", "--kind", "조사", "--row", "5", "--tool", "없음", now=NOW)
    assert rc == 0 and err == ""
    lines = out.splitlines()
    assert lines[0] == "적었습니다: - %s | 조사 | 5 | 없음 | 답 없음 | -" % NOW
    assert lines[1:] == [make_text(before(10), "-")]
    rc, out, _ = results_run(tmp_path, w, "add", "--kind", "조사", "--row", "5", "--tool", "없음", now=before(-1))      # 셋째는 신호 없음
    assert rc == 0 and out.count("\n") == 1


def test_add_other_tool_prints_only_line(G, tmp_path):
    w = make_world(tmp_path, [rline(before(10), "조사", "5", "없음")])
    rc, out, _ = results_run(tmp_path, w, "add", "--kind", "조사", "--row", "5", "--tool", NOTES, now=NOW)
    assert rc == 0 and out.count("\n") == 1


def test_add_ok_when_signals_break(G, tmp_path):
    w = make_world(tmp_path, [rline(before(10), "조사", "5", "없음")])
    code = ("import sys\nsys.path.insert(0, %r)\nimport grown\n"
            "def boom(*a, **k):\n    raise RuntimeError('x')\n"
            "grown.result_signals = boom\nimport results\n"
            "sys.exit(results.main(['add', '--kind', '조사', '--row', '5', '--tool', '없음']))\n" % str(SCRIPTS))
    env = dict(w["env"])
    env["DEVKIT_RESULTS_NOW"] = NOW
    p = subprocess.run([sys.executable, "-B", "-c", code], env=env, cwd=str(w["proj"]), stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    out = p.stdout.decode("utf-8")
    assert p.returncode == 0, p.stderr
    lines = out.splitlines()
    assert lines[0].startswith("적었습니다: ") and lines[-1] == "신호를 세지 못했다 — doctor로 본다" and len(lines) == 2
    assert (Path(w["home"]) / ".devkit-grow" / "results" / "results.md").read_text(encoding="utf-8").count("\n") == 2


def test_add_ok_when_tools_file_broken(G, tmp_path):
    w = make_world(tmp_path, [rline(before(10), "조사", "5", "없음")])
    (Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md").write_bytes(b"\xff\xfe")
    rc, out, _ = results_run(tmp_path, w, "add", "--kind", "조사", "--row", "5", "--tool", "없음", now=NOW)
    assert rc == 0 and out.splitlines()[-1].startswith("만들지 물을 때:")          # add는 목록 파일을 읽지 않는다
    rc, out, _ = results_run(tmp_path, w, "answer", "--at", NOW, "--word", "덕", now=NOW)
    assert rc == 0 and out.splitlines()[-1] == "신호를 세지 못했다 — doctor로 본다"


def answer_world(tmp_path, answered_words, third_row="2", rows=None, kind="조사", row="2"):
    """답한 건 둘(앞서) + 답 없는 건 하나(NOW 직전). 시험 중 줄이 (자리 · NOTES)에 있다."""
    lines = [rline(before(5 - i), kind, row, NOTES, word) for i, word in enumerate(answered_words)]
    lines.append(rline(before(2), kind, row, NOTES, "답 없음"))
    at = "줄 2" if row == "2" else "종류 " + kind
    return make_world(tmp_path, lines, rows=rows if rows is not None else [rwline(at, NOTES, "시험 중", before(8))])


def test_answer_prints_full_first(G, tmp_path):
    # full(종류 자리 · 덕 셋). 같은 자리에 줄이 있으니 줄을 올릴 때는 뜨지 않는다
    w = answer_world(tmp_path / "a", ["덕", "덕"], kind="조사", row="5")
    rc, out, _ = results_run(tmp_path, w, "answer", "--at", before(2), "--word", "덕", now=NOW)
    assert rc == 0, out
    assert out.splitlines()[1:] == [full_text("종류 「조사」")]
    # raise(줄이 없는 종류 자리 · 덕 셋)
    w = answer_world(tmp_path / "a2", ["덕", "덕"], kind="조사", row="5", rows=[])
    rc, out, _ = results_run(tmp_path, w, "answer", "--at", before(2), "--word", "덕", now=NOW)
    assert rc == 0, out
    assert out.splitlines()[1:] == [raise_text(3)]
    # full + review1(이번 답이 탓)
    w = answer_world(tmp_path / "b", ["덕", "같음"])
    rc, out, _ = results_run(tmp_path, w, "answer", "--at", before(2), "--word", "탓", "--why", "낡았다", now=NOW)
    assert rc == 0, out
    assert out.splitlines()[1:] == [full_text(), review1_text()]
    # full + review2(같음 셋)
    w = answer_world(tmp_path / "c", ["같음", "같음"])
    rc, out, _ = results_run(tmp_path, w, "answer", "--at", before(2), "--word", "같음", now=NOW)
    assert rc == 0, out
    assert out.splitlines()[1:] == [full_text(), review2_text("2번 줄")]


def test_answer_without_signal_prints_only_line(G, tmp_path):
    w = answer_world(tmp_path, ["덕"], rows=[])
    rc, out, _ = results_run(tmp_path, w, "answer", "--at", before(2), "--word", "덕", now=NOW)
    assert rc == 0 and out == "적었습니다: - %s | 조사 | 2 | %s | 덕 | -\n" % (before(2), NOTES)


# ---------- row ----------

def row_run(G, w, *args, now=NOW):
    return grownkit.run(G, ["row"] + list(args), w, now=now)


def rows_lines(w):
    return rows_path(w).read_text(encoding="utf-8").splitlines()


def test_row_new_use_retires_old(G, tmp_path):
    w = make_world(tmp_path, tools=[tline(NOTES), tline(OTHER)], rows=[rwline("줄 2", NOTES, "씀", before(3)), rwline("줄 3", NOTES, "씀", before(3))])
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", OTHER, "--state", "씀")
    assert rc == 0, out
    lines = rows_lines(w)
    assert lines[-2:] == [rwline("줄 2", NOTES, "내려 둠", NOW), rwline("줄 2", OTHER, "씀", NOW)]
    assert lines[:2] == [rwline("줄 2", NOTES, "씀", before(3)), rwline("줄 3", NOTES, "씀", before(3))]
    assert out.splitlines() == ["grown row: 됨", "- 적었다: " + rwline("줄 2", NOTES, "내려 둠", NOW), "- 적었다: " + rwline("줄 2", OTHER, "씀", NOW)]
    items, bad = G.read_list(rows_path(w))
    live = sorted((c[1], c[2]) for c in G.latest(items, lambda c: (c[1], c[2])).values() if c[3] in G.LIVE)
    assert bad == [] and live == [("줄 2", OTHER), ("줄 3", NOTES)]
    assert not (Path(w["home"]) / ".devkit-grow" / "shelf").exists()          # 줄 파일 말고는 아무것도 쓰지 않는다


def test_row_trial_retires_only_trial(G, tmp_path):
    w = make_world(tmp_path, tools=[tline(NOTES), tline(OTHER), tline(DRAFT, made=True)],
                   rows=[rwline("줄 2", NOTES, "씀", before(3)), rwline("줄 2", OTHER, "시험 중", before(3))])
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", "made:" + DRAFT, "--state", "시험 중", "--when", "셋째 주")
    assert rc == 0, out
    assert rows_lines(w)[-2:] == [rwline("줄 2", OTHER, "내려 둠", NOW), rwline("줄 2", "made:" + DRAFT, "시험 중", NOW, "셋째 주")]


def test_row_eleventh_live_refused(G, tmp_path):
    places = ("줄 2", "줄 3", "줄 4", "종류 글", "종류 조사")
    rows = [rwline(p, NOTES, "씀", before(3)) for p in places] + [rwline(p, OTHER, "시험 중", before(3)) for p in places]
    w = make_world(tmp_path, tools=[tline(NOTES), tline(OTHER)], rows=rows)
    before_bytes = rows_path(w).read_bytes()
    rc, out = row_run(G, w, "--at", "종류 설계", "--tool", NOTES, "--state", "씀")
    assert rc == 1
    assert out.splitlines()[0] == "grown row: 거절 — 살아 있는 자란 줄이 열 개다 — 내려 둘 줄을 먼저 고른다"
    assert rows_path(w).read_bytes() == before_bytes
    rc, out = row_run(G, w, "--at", "종류 조사", "--tool", NOTES, "--state", "씀")        # 같은 자리를 바꾸면 수가 늘지 않는다
    assert rc == 0, out
    rc, out = row_run(G, w, "--at", "종류 설계", "--tool", NOTES, "--state", "내려 둠")
    assert rc == 0, out


def test_row_unknown_tool(G, tmp_path):
    w = make_world(tmp_path)
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", "example-ghost", "--state", "씀")
    assert rc == 1 and out.splitlines()[0] == "grown row: 거절 — 목록에 없는 도구다"
    assert not rows_path(w).exists()
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", "made:" + DRAFT, "--state", "씀")       # 만든 스킬 줄이 없다
    assert rc == 1
    w2 = make_world(tmp_path / "b", tools=[tline(NOTES, when=before(4)), tline(NOTES, when=before(2), state="내려 둠")])
    rc, out = row_run(G, w2, "--at", "줄 2", "--tool", NOTES, "--state", "씀")                # 최신이 내려 둠
    assert rc == 1 and not rows_path(w2).exists()


def test_row_pack_tool_id_accepted(G, tmp_path):
    ids = [t["id"] for t in json.loads((KIT / "tools.json").read_text(encoding="utf-8"))["tools"] if t.get("use") is True]
    assert ids
    w = make_world(tmp_path)
    rc, out = row_run(G, w, "--at", "줄 4", "--tool", ids[0], "--state", "씀")
    assert rc == 0, out
    assert rows_lines(w) == [rwline("줄 4", ids[0], "씀", NOW)]


def test_row_retire_accepts_live_tool(G, tmp_path):
    w = make_world(tmp_path, tools=[tline(NOTES, when=before(4)), tline(NOTES, when=before(2), state="내려 둠")],
                   rows=[rwline("줄 2", NOTES, "씀", before(3))])
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", NOTES, "--state", "내려 둠")
    assert rc == 0, out
    assert rows_lines(w)[-1] == rwline("줄 2", NOTES, "내려 둠", NOW)


def test_row_keep_needs_dash_when(G, tmp_path):
    w = make_world(tmp_path)
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", NOTES, "--state", "그대로", "--when", "가나다")
    assert rc == 1 and out.startswith("grown row: 거절")
    assert not rows_path(w).exists()
    rc, out = row_run(G, w, "--at", "-", "--tool", NOTES, "--state", "씀")
    assert rc == 1 and not rows_path(w).exists()
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", NOTES, "--state", "그대로")
    assert rc == 0, out
    rc, out = row_run(G, w, "--at", "-", "--tool", NOTES, "--state", "그대로")
    assert rc == 0, out
    assert rows_lines(w) == [rwline("줄 2", NOTES, "그대로", NOW), rwline("-", NOTES, "그대로", NOW)]


@pytest.mark.parametrize("args", [
    ("--at", "줄 5", "--tool", NOTES, "--state", "씀"),
    ("--at", "줄 2", "--tool", NOTES, "--state", "몰라"),
    ("--at", "줄 2", "--tool", NOTES, "--state", "씀", "--when", "a|b"),
    ("--at", "줄 2", "--tool", NOTES, "--state", "씀", "--when", "x" * 61),
    ("--at", "줄 2", "--tool", NOTES, "--state", "씀", "--when", "https://x"),
])
def test_row_bad_form_refused(G, tmp_path, args):
    w = make_world(tmp_path)
    rc, out = row_run(G, w, *args)
    assert rc == 1 and out.startswith("grown row: 거절"), out
    assert not rows_path(w).exists()


def test_row_usage(G, tmp_path):
    w = make_world(tmp_path)
    for args in ((), ("--at", "줄 2", "--tool", NOTES), ("--at", "줄 2", "--tool", NOTES, "--state", "씀", "extra")):
        rc, out = row_run(G, w, *args)
        assert rc == 2 and out.splitlines() == ["grown row: 거절 — 쓰는 법이 틀렸다", G.USAGE]
    assert not rows_path(w).exists()


def test_row_roundtrip_checked_before_write(G, tmp_path, monkeypatch):
    w = make_world(tmp_path)
    monkeypatch.setattr(G, "format_row_line", lambda cells: "- " + " | ".join(cells) + " | 덧")       # 읽으면 다른 꼴이 되는 쓰기
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", NOTES, "--state", "씀")
    assert rc == 1 and out.startswith("grown row: 거절")
    assert not rows_path(w).exists()


def test_row_writes_only_rows_file_and_runs_nothing(G, tmp_path, monkeypatch):
    w = make_world(tmp_path)
    tools_before = (Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md").read_bytes()
    results_before = (Path(w["home"]) / ".devkit-grow" / "results" / "results.md").read_bytes()
    monkeypatch.setattr(subprocess, "run", None)
    monkeypatch.setattr(subprocess, "Popen", None)
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", NOTES, "--state", "씀")
    assert rc == 0, out
    root = Path(w["home"]) / ".devkit-grow"
    seen = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
    assert seen == ["results/results.md", "tools/rows.md", "tools/tools.md"]
    assert (root / "tools" / "tools.md").read_bytes() == tools_before and (root / "results" / "results.md").read_bytes() == results_before
    assert not (Path(w["cfg"]) / "plugins").exists() and not (Path(w["proj"]) / ".claude").exists()


# ---------- 묶음 ④ 앞쪽 리뷰의 고침(판정 Y · Z · AA) ----------

def pack_id(use):
    tools = json.loads((KIT / "tools.json").read_text(encoding="utf-8"))["tools"]
    ids = [t["id"] for t in tools if t.get("use") is use]
    assert ids
    return ids[0]


def listed_rows(G, w):
    """`list`의 `## 자란 줄` 절 → 글 목록(`- ` 뗌 · `없음`이면 빈 목록)."""
    rc, out = grownkit.run(G, ["list", "--project", str(w["proj"])], w, now=NOW)
    assert rc == 0, out
    lines = out.splitlines()
    i = lines.index("## 자란 줄") + 1
    got = []
    while i < len(lines) and not lines[i].startswith("## "):
        got.append(lines[i][2:])
        i += 1
    return [] if got == ["없음"] else got


def test_list_rows_keep_after_use_shows_both(G, tmp_path):
    w = make_world(tmp_path / "a", rows=[rwline("줄 2", NOTES, "씀", before(5)), rwline("줄 2", NOTES, "그대로", before(2))])
    assert listed_rows(G, w) == ["줄 2 | %s | 씀 | -" % NOTES, "줄 2 | %s | 그대로 | -" % NOTES]
    w = make_world(tmp_path / "b", rows=[rwline("줄 2", NOTES, "그대로", before(5)), rwline("줄 2", NOTES, "씀", before(2))])
    assert listed_rows(G, w) == ["줄 2 | %s | 그대로 | -" % NOTES, "줄 2 | %s | 씀 | -" % NOTES]
    w = make_world(tmp_path / "c", rows=[rwline("줄 2", NOTES, "씀", before(9)), rwline("줄 2", NOTES, "그대로", before(5)),
                                         rwline("줄 2", NOTES, "그대로", before(2))])
    assert listed_rows(G, w) == ["줄 2 | %s | 씀 | -" % NOTES, "줄 2 | %s | 그대로 | -" % NOTES]       # 그대로는 열쇠마다 최신 하나


def test_list_rows_retired_then_keep_not_revived(G, tmp_path):
    w = make_world(tmp_path, rows=[rwline("줄 2", NOTES, "씀", before(9)), rwline("줄 2", NOTES, "내려 둠", before(5)),
                                   rwline("줄 2", NOTES, "그대로", before(2))])
    assert listed_rows(G, w) == ["줄 2 | %s | 그대로 | -" % NOTES]


def test_row_new_use_retires_old_through_keep(G, tmp_path):
    w = make_world(tmp_path, tools=[tline(NOTES), tline(OTHER)],
                   rows=[rwline("줄 2", NOTES, "씀", before(5)), rwline("줄 2", NOTES, "그대로", before(3))])
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", OTHER, "--state", "씀")
    assert rc == 0, out
    assert rows_lines(w)[-2:] == [rwline("줄 2", NOTES, "내려 둠", NOW), rwline("줄 2", OTHER, "씀", NOW)]


def test_row_eleventh_refused_through_keep(G, tmp_path):
    places = ("줄 2", "줄 3", "줄 4", "종류 글", "종류 조사")
    rows = [rwline(p, NOTES, "씀", before(3)) for p in places] + [rwline(p, OTHER, "시험 중", before(3)) for p in places]
    rows.append(rwline("줄 2", NOTES, "그대로", before(1)))                  # 그대로가 끼어도 살아 있는 줄은 열 개다
    w = make_world(tmp_path, tools=[tline(NOTES), tline(OTHER)], rows=rows)
    before_bytes = rows_path(w).read_bytes()
    rc, out = row_run(G, w, "--at", "종류 설계", "--tool", NOTES, "--state", "씀")
    assert rc == 1 and out.splitlines()[0] == "grown row: 거절 — 살아 있는 자란 줄이 열 개다 — 내려 둘 줄을 먼저 고른다"
    assert rows_path(w).read_bytes() == before_bytes


def test_row_retire_accepts_tool_with_keep(G, tmp_path):
    w = make_world(tmp_path, tools=[tline(NOTES, when=before(4)), tline(NOTES, when=before(2), state="내려 둠")],
                   rows=[rwline("줄 2", NOTES, "씀", before(3)), rwline("줄 2", NOTES, "그대로", before(1))])
    rc, out = row_run(G, w, "--at", "줄 2", "--tool", NOTES, "--state", "내려 둠")
    assert rc == 0, out
    assert rows_lines(w)[-1] == rwline("줄 2", NOTES, "내려 둠", NOW)


def test_review2_only_for_usable_names(G, tmp_path):
    def same(tool, row):
        return [rline(before(10 - i), "글", row, tool, "같음") for i in range(3)]
    ghosts = same("Example.Tool", "3") + same(pack_id(False), "4") + same("example-ghost", "2")
    w = make_world(tmp_path / "a", ghosts)
    assert listed(G, w) == []
    cells = (before(8), "글", "3", "Example.Tool", "같음", "-")
    assert G.result_signals("answer", w["home"], cells, NOW, None) == []
    # 받는 이름(목록의 도구 · use: true인 꾸러미 id)이면 지금처럼 낸다
    w = make_world(tmp_path / "b", ghosts + same(NOTES, "2"))
    assert listed(G, w) == [review2_text("2번 줄")]
    use_id = pack_id(True)
    w = make_world(tmp_path / "c", ghosts + same(use_id, "4"))
    assert listed(G, w) == [review2_text("4번 줄", use_id)]


def test_make_old_pair_not_listed_but_added_fresh(G, tmp_path):
    old = [rline(before(270), "조사", "5", "없음"), rline(before(266), "조사", "5", "없음")]
    w = make_world(tmp_path, old)
    assert listed(G, w) == []                                               # 지금 90일 안이 아니다
    cells = (before(266), "조사", "5", "없음", "답 없음", "-")
    assert G.result_signals("add", w["home"], cells, before(266), None) == [make_text(before(270), "-")]


# ---------- results.py look ----------

def test_look_tools_none_count(G, tmp_path):
    w = make_world(tmp_path, [rline(before(5), "조사", "5", "없음"), rline(before(4), "글", "2", NOTES, "덕"), rline(before(3), "설계", "없음", "없음")])
    rc, out, _ = results_run(tmp_path, w, "look")
    assert rc == 0
    lines = out.splitlines()
    i = [k for k, l in enumerate(lines) if l.startswith("전체 ")][0]
    assert lines[i - 1] == "도구 없이 2건" and i == len(lines) - 1
    rc, out, _ = results_run(tmp_path, w, "look", "--kind", "글")
    lines = out.splitlines()
    assert "도구 없이 0건" in lines and lines.index("도구 없이 0건") == len(lines) - 2


# ---------- 선반 스킬의 `<이름>:<이름>` 도구 칸은 `<이름>`으로 접어 읽는다(판정 AG ②) ----------

DOUBLE = NOTES + ":" + NOTES


def test_fold_tool_cell_shapes(G):
    cells = (NOTES, "조사", "2", DOUBLE, "덕", "-")
    assert G._fold_tool_cell(cells) == (NOTES, "조사", "2", NOTES, "덕", "-")
    for tool in ("made:" + NOTES, NOTES + ":" + OTHER, DOUBLE + ":" + NOTES, NOTES, "없음", ":", NOTES + ":", ":" + NOTES):
        same = (NOTES, "조사", "2", tool, "덕", "-")
        assert G._fold_tool_cell(same) == same, tool


def double_world(tmp_path, tool=DOUBLE, words=("덕", "같음", "덕")):
    lines = [rline(before(5 - i), "글", "2", tool, words[i % len(words)]) for i in range(len(words))]
    return make_world(tmp_path, lines, rows=[rwline("줄 2", NOTES, "시험 중", before(6))])


def test_double_tool_cases_count_for_full(G, tmp_path):
    assert listed(G, double_world(tmp_path / "a")) == [full_text()]
    # 접히지 않는 꼴은 세지 않는다
    for i, tool in enumerate(("made:" + NOTES, NOTES + ":" + OTHER, DOUBLE + ":" + NOTES)):
        assert listed(G, double_world(tmp_path / ("n%d" % i), tool)) == [], tool


def test_double_tool_answer_prints_full(G, tmp_path):
    lines = [rline(before(5), "조사", "2", DOUBLE, "덕"), rline(before(4), "조사", "2", DOUBLE, "같음"), rline(before(2), "조사", "2", DOUBLE, "답 없음")]
    w = make_world(tmp_path, lines, rows=[rwline("줄 2", NOTES, "시험 중", before(8))])
    rc, out, _ = results_run(tmp_path, w, "answer", "--at", before(2), "--word", "덕", now=NOW)
    assert rc == 0, out
    assert out.splitlines()[1:] == [full_text()]
    assert out.splitlines()[0] == "적었습니다: - %s | 조사 | 2 | %s | 덕 | -" % (before(2), DOUBLE)       # 결과 줄 파일의 글자는 그대로다


# ---------- list: 내려 둔 열쇠의 앞선 `그대로`는 보이지 않는다(판정 AI) ----------

def test_list_rows_keep_before_retired_hidden(G, tmp_path):
    w = make_world(tmp_path / "a", rows=[rwline("줄 2", NOTES, "씀", before(9)), rwline("줄 2", NOTES, "그대로", before(5)),
                                         rwline("줄 2", NOTES, "내려 둠", before(2))])
    assert listed_rows(G, w) == []
    # 같은 시각이면 파일에서 뒤에 적힌 쪽이 이긴다
    w = make_world(tmp_path / "b", rows=[rwline("줄 2", NOTES, "씀", before(9)), rwline("줄 2", NOTES, "그대로", before(2)),
                                         rwline("줄 2", NOTES, "내려 둠", before(2))])
    assert listed_rows(G, w) == []
    w = make_world(tmp_path / "c", rows=[rwline("줄 2", NOTES, "씀", before(9)), rwline("줄 2", NOTES, "내려 둠", before(2)),
                                         rwline("줄 2", NOTES, "그대로", before(2))])
    assert listed_rows(G, w) == ["줄 2 | %s | 그대로 | -" % NOTES]


def test_list_rows_keep_after_retired_or_alone_shown(G, tmp_path):
    w = make_world(tmp_path / "a", rows=[rwline("줄 2", NOTES, "내려 둠", before(9)), rwline("줄 2", NOTES, "그대로", before(2))])
    assert listed_rows(G, w) == ["줄 2 | %s | 그대로 | -" % NOTES]
    w = make_world(tmp_path / "b", rows=[rwline("줄 2", NOTES, "그대로", before(2))])               # 상태 줄 없는 그대로
    assert listed_rows(G, w) == ["줄 2 | %s | 그대로 | -" % NOTES]
    w = make_world(tmp_path / "c", rows=[rwline("줄 2", NOTES, "그대로", before(5)), rwline("줄 2", NOTES, "씀", before(2))])
    assert listed_rows(G, w) == ["줄 2 | %s | 그대로 | -" % NOTES, "줄 2 | %s | 씀 | -" % NOTES]      # 살아 있는 줄 곁의 그대로


def test_list_rows_keep_hidden_only_for_its_own_key(G, tmp_path):
    w = make_world(tmp_path, rows=[rwline("줄 2", NOTES, "씀", before(9)), rwline("줄 2", NOTES, "그대로", before(5)),
                                   rwline("줄 2", NOTES, "내려 둠", before(2)), rwline("줄 3", NOTES, "그대로", before(4)),
                                   rwline("줄 2", OTHER, "그대로", before(4))])
    assert listed_rows(G, w) == ["줄 2 | %s | 그대로 | -" % OTHER, "줄 3 | %s | 그대로 | -" % NOTES]
