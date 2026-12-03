import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
SCRIPT = SCRIPTS / "results.py"
sys.path.insert(0, str(SCRIPTS))
import results  # noqa: E402

PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]

EX1 = "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | -"
EX2 = "- 2026-12-02 07:40:05Z | 조사 | 5 | 없음 | 탓 | 고른 도구가 없어 헤맸다"
NOW = "2026-12-02 05:03:27Z"
LATE_OLD = "탓(낡음 · 가벼움)"
LATE_HEAVY = "탓(낡음 · 무거움)"


def line(when="2026-12-02 05:03:27Z", kind="고치기", row="2", tool="pstack", word="덕", reason="-"):
    return results.format_line((when, kind, row, tool, word, reason))


# ---------- 줄의 문법 ----------

def test_parse_line_examples():
    for text in (EX1, EX2):
        cells = results.parse_line(text)
        assert cells is not None and len(cells) == 6
        assert results.format_line(cells) == text
    assert results.parse_line(EX1) == ("2026-12-02 05:03:27Z", "고치기", "2", "pstack", "덕", "-")


BAD_LINES = [
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕",
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | - | -",
    "- 2026-02-30 05:03:27Z | 고치기 | 2 | pstack | 덕 | -",
    "- 2026-12-02 24:00:00Z | 고치기 | 2 | pstack | 덕 | -",
    "- 2026-12-02 05:03:27 | 고치기 | 2 | pstack | 덕 | -",
    "- 2026-12-02 05:03:27Z | 몰라요 | 2 | pstack | 덕 | -",
    "- 2026-12-02 05:03:27Z | 고치기 | 6 | pstack | 덕 | -",
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | -x | 덕 | -",
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | a" + "b" * 48 + " | 덕 | -",
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | a" + "1" * 21 + " | 덕 | -",
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 좋음 | -",
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | " + "가" * 61,
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | 앞 | 뒤",
    "- 2026-12-02 05:03:27Z |  고치기 | 2 | pstack | 덕 | -",
    "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 |  -",
    "-  2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | -",
    "",
]


@pytest.mark.parametrize("text", BAD_LINES)
def test_parse_line_rejects(text):
    assert results.parse_line(text) is None


def test_parse_line_strips_one_cr():
    assert results.parse_line(EX1 + "\r") is not None
    assert results.parse_line(EX1 + "\r\r") is None


@pytest.mark.parametrize("ch", [" ", "\x0b", "\x1c"])
def test_split_only_on_newline(ch):
    assert results.split_lines("a" + ch + "b\nc\n") == ["a" + ch + "b", "c"]
    assert results.split_lines("") == []
    assert results.split_lines("a\n\nb") == ["a", "", "b"]


@pytest.mark.parametrize("ch", ["Ａ", "‮", " ", "/", "@", "=", "\n", "|", "\\", "\x00"])
def test_reason_refused_chars(ch):
    value, err = results.check_reason("가" + ch + "나")
    assert err == "까닭에 받지 않는 글자가 있습니다: U+%04X" % ord(ch)
    assert results.parse_line("- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | 가" + ch + "나") is None


def test_reason_allowed_chars_pass():
    assert results.check_reason("고른 도구가 무거웠다 (v1.2, 둘·셋) a-b") == ("고른 도구가 무거웠다 (v1.2, 둘·셋) a-b", None)


def test_reason_length_and_run():
    assert results.check_reason("가" * 60) == ("가" * 60, None)
    assert results.check_reason("가" * 61)[1] == "까닭은 60자까지입니다"
    assert results.check_reason("abc-" + "x" * 18)[1] == "까닭에 20자 넘게 이어진 덩이가 있어 적지 않았습니다"
    assert results.check_reason("x" * 20)[1] is None
    assert results.check_reason("x" * 21)[1] is not None
    assert results.check_reason("  가나  ") == ("가나", None)
    assert results.check_reason("   ") == ("-", None)
    assert results.check_reason("") == ("-", None)


def test_tool_checks():
    assert results.check_tool("없음") is None
    assert results.check_tool("pstack") is None
    assert results.check_tool("a.b_c:d-e") is None
    assert results.check_tool("x" * 20) is None
    assert results.check_tool("x" * 21) == "쓴 도구에 20자 넘게 이어진 덩이가 있어 적지 않았습니다"
    assert results.check_tool("-x").startswith("쓴 도구는 영문자")
    assert results.check_tool("a" + "-" * 48).startswith("쓴 도구는 영문자")
    assert results.check_tool("").startswith("쓴 도구는 영문자")


def test_name_hit_rules():
    assert results.name_hit("demo-app 탓", ["demo-app"])
    assert results.name_hit("DEMO-APP", ["demo-app"])
    assert not results.name_hit("xdemo-app", ["demo-app"])
    assert not results.name_hit("demo-appx", ["demo-app"])
    assert not results.name_hit("abc 탓", ["abc"])
    assert not results.name_hit("main 고침", ["mainline"])
    assert results.name_hit("앞 demo-app.", ["demo-app"])


@pytest.mark.parametrize("text", ["demo-app에서 막힘", "demo-app이 느림", "demo-app을 고침", "고친 demo-app의 탓"])
def test_name_hit_catches_attached_korean_particle(text):
    assert results.name_hit(text, ["demo-app"])


@pytest.mark.parametrize("text", ["demo-apps가 느림", "mydemo-app", "가demo-app", "demo-app2에서", "demo-appx"])
def test_name_hit_latin_or_front_hangul_still_blocks(text):
    assert not results.name_hit(text, ["demo-app"])


def test_name_hit_three_char_name_still_passes_with_particle():
    assert not results.name_hit("abc에서 막힘", ["abc"])


def test_answer_refuses_name_with_attached_particle(tmp_path):
    cwd = tmp_path / "demo-app"
    run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "pstack", cwd=cwd)
    before = file_text(tmp_path)
    for why in ("demo-app에서 막힘", "demo-app이 느림"):
        rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "탓", "--why", why, cwd=cwd)
        assert (rc, out) == (1, "이름이 들어 있어 적지 않았습니다\n"), why
        assert file_text(tmp_path) == before


def test_names_here(tmp_path):
    env = {"HOME": str(tmp_path / "acct-name"), "CLAUDE_PROJECT_DIR": str(tmp_path / "proj-one")}
    assert results.names_here(env, str(tmp_path / "cwd-dir")) == ["acct-name", "proj-one", "cwd-dir"]
    assert results.names_here({}, "") == []


def test_names_here_adds_repo_top_folder_from_subfolder(tmp_path):
    top = tmp_path / "demo-shop"
    (top / ".git").mkdir(parents=True)
    (top / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    deep = top / "src" / "deep"
    deep.mkdir(parents=True)
    env = {"HOME": str(tmp_path / "acct-name")}
    names = results.names_here(env, str(deep))
    assert "demo-shop" in names and "deep" in names and "acct-name" in names


def test_names_here_outside_repo_unchanged(tmp_path):
    plain = tmp_path / "plain" / "sub"
    plain.mkdir(parents=True)
    env = {"HOME": str(tmp_path / "acct-name")}
    assert results.names_here(env, str(plain)) == ["acct-name", "sub"]


def test_answer_refuses_repo_top_name_from_subfolder_without_project_dir(tmp_path):
    top = tmp_path / "demo-shop"
    (top / ".git").mkdir(parents=True)
    (top / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    deep = top / "src" / "deep"
    deep.mkdir(parents=True)
    run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "pstack", cwd=deep)
    before = file_text(tmp_path)
    env = env_for(tmp_path)
    assert "CLAUDE_PROJECT_DIR" not in env
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "탓", "--why", "demo-shop에서 막힘", cwd=deep, env=env)
    assert (rc, out) == (1, "이름이 들어 있어 적지 않았습니다\n")
    assert "demo-shop" not in out
    assert file_text(tmp_path) == before
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "demo-shop", cwd=deep, env=env)
    assert (rc, out) == (1, "이름이 들어 있어 적지 않았습니다\n")


# ---------- 쓰기 · 읽기 · 접기 ----------

def mode(p):
    return os.stat(str(p)).st_mode & 0o777


def mkhome(tmp_path):
    h = tmp_path / "home"
    h.mkdir(exist_ok=True)
    return h


def put(home, text):
    p = results.place(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return p


def test_append_creates_folders_0700_file_0600(tmp_path):
    h = mkhome(tmp_path)
    assert results.append_lines(h, [EX1]) is None
    assert mode(h / ".devkit-grow") == 0o700
    assert mode(h / ".devkit-grow" / "results") == 0o700
    assert mode(results.place(h)) == 0o600
    assert results.place(h).read_text(encoding="utf-8") == EX1 + "\n"


def test_append_adds_newline_when_missing(tmp_path):
    h = mkhome(tmp_path)
    put(h, "x")
    assert results.append_lines(h, [EX1]) is None
    assert results.place(h).read_text(encoding="utf-8") == "x\n" + EX1 + "\n"
    assert results.append_lines(h, [EX2]) is None
    assert results.place(h).read_text(encoding="utf-8") == "x\n" + EX1 + "\n" + EX2 + "\n"


def test_append_one_write(tmp_path, monkeypatch):
    h = mkhome(tmp_path)
    real = os.write
    calls = []

    def counting(fd, data):
        calls.append(data)
        return real(fd, data)

    monkeypatch.setattr(os, "write", counting)
    assert results.append_lines(h, [EX1, EX2, EX1]) is None
    assert len(calls) == 1
    assert calls[0] == (EX1 + "\n" + EX2 + "\n" + EX1 + "\n").encode("utf-8")


@pytest.mark.parametrize("which", [".devkit-grow", "results", "results.md"])
def test_append_refuses_symlink_place(tmp_path, which):
    h = mkhome(tmp_path)
    away = tmp_path / "away"
    away.mkdir()
    if which == ".devkit-grow":
        os.symlink(str(away), str(h / ".devkit-grow"))
    elif which == "results":
        (h / ".devkit-grow").mkdir()
        os.symlink(str(away), str(h / ".devkit-grow" / "results"))
    else:
        (h / ".devkit-grow" / "results").mkdir(parents=True)
        os.symlink(str(away / "target.md"), str(h / ".devkit-grow" / "results" / "results.md"))
    assert results.append_lines(h, [EX1]) == ("심볼릭 링크", None)
    assert list(away.iterdir()) == []


def test_append_refuses_non_regular(tmp_path):
    h = mkhome(tmp_path)
    (h / ".devkit-grow" / "results" / "results.md").mkdir(parents=True)
    assert results.append_lines(h, [EX1]) == ("보통 파일이 아님", None)


def test_append_folder_missing_hint(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root는 권한 검사를 지나간다")
    h = mkhome(tmp_path)
    h.chmod(0o500)
    try:
        assert results.append_lines(h, [EX1]) == ("PermissionError", results.MSG_NO_FOLDER)
    finally:
        h.chmod(0o700)


def test_append_folder_exists_hint(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root는 권한 검사를 지나간다")
    h = mkhome(tmp_path)
    d = h / ".devkit-grow" / "results"
    d.mkdir(parents=True)
    d.chmod(0o500)
    try:
        assert results.append_lines(h, [EX1]) == ("PermissionError", results.MSG_SANDBOX)
    finally:
        d.chmod(0o700)


@pytest.mark.parametrize("which", [".devkit-grow", "results"])
def test_append_folder_place_is_file_no_hint(tmp_path, which):
    h = mkhome(tmp_path)
    if which == ".devkit-grow":
        (h / ".devkit-grow").write_text("파일", encoding="utf-8")
    else:
        (h / ".devkit-grow").mkdir()
        (h / ".devkit-grow" / "results").write_text("파일", encoding="utf-8")
    assert results.append_lines(h, [EX1]) == ("폴더 자리에 파일", None)


@pytest.mark.parametrize("which", [".devkit-grow", "results"])
def test_write_failure_folder_place_is_file_one_line(tmp_path, which):
    h = tmp_path / "home"
    h.mkdir()
    if which == ".devkit-grow":
        (h / ".devkit-grow").write_text("파일", encoding="utf-8")
    else:
        (h / ".devkit-grow").mkdir()
        (h / ".devkit-grow" / "results").write_text("파일", encoding="utf-8")
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    assert rc == 1
    assert out == "적지 못했습니다(폴더 자리에 파일) — 적으려던 줄: - 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 답 없음 | -\n"


def test_hint_texts_exact():
    assert results.MSG_NO_FOLDER == ("폴더가 없습니다 — 사용자가 터미널에서 mkdir -p ~/.devkit-grow/results 를 한 번 친다. "
                                     "샌드박스를 켠 프로젝트라면 그 뒤 설정의 sandbox.filesystem.allowWrite에 ~/.devkit-grow/results 를 넣는다(설정은 사용자가 고친다)")
    assert results.MSG_SANDBOX == ("샌드박스를 켠 프로젝트라면 설정의 sandbox.filesystem.allowWrite에 ~/.devkit-grow/results 를 넣어야 적힌다 — "
                                   "사용자에게 알린다(설정은 사용자가 고친다)")


def test_read_missing_file(tmp_path):
    assert results.read_lines(mkhome(tmp_path)) == ([], 0, False)


def test_read_zero_byte(tmp_path):
    h = mkhome(tmp_path)
    put(h, "")
    assert results.read_lines(h) == ([], 0, False)


def test_read_blank_lines_mixed(tmp_path):
    h = mkhome(tmp_path)
    put(h, "\n" + EX1 + "\n\r\n\n" + EX2 + "\n\n")
    cells, bad, cut = results.read_lines(h)
    assert len(cells) == 2 and bad == 0 and cut is False


def test_read_counts_bad_lines(tmp_path):
    h = mkhome(tmp_path)
    put(h, "아무 글\n" + EX1 + "\n- 2026-12-02 | x\n")
    cells, bad, cut = results.read_lines(h)
    assert len(cells) == 1 and bad == 2 and cut is False


def test_read_crlf_lines(tmp_path):
    h = mkhome(tmp_path)
    put(h, EX1 + "\r\n" + EX2 + "\r\n")
    cells, bad, cut = results.read_lines(h)
    assert [results.format_line(c) for c in cells] == [EX1, EX2] and bad == 0


def test_read_unicode_separators_are_not_lines(tmp_path):
    h = mkhome(tmp_path)
    put(h, EX1.replace("pstack", "pst ack") + "\n" + EX2 + "\n")
    cells, bad, cut = results.read_lines(h)
    assert len(cells) == 1 and bad == 1


def test_read_invalid_utf8_counts_as_bad(tmp_path):
    h = mkhome(tmp_path)
    put(h, EX1.encode("utf-8") + b"\n" + b"- \xff\xfe bad\n")
    cells, bad, cut = results.read_lines(h)
    assert len(cells) == 1 and bad == 1


def test_read_non_regular_raises(tmp_path):
    h = mkhome(tmp_path)
    (h / ".devkit-grow" / "results" / "results.md").mkdir(parents=True)
    with pytest.raises(OSError):
        results.read_lines(h)


def test_read_over_1mib(tmp_path):
    h = mkhome(tmp_path)
    one = (EX1 + "\n").encode("utf-8")
    n = results.LIMIT // len(one) + 50
    body = one * n
    assert len(body) > results.LIMIT
    off = (len(body) - results.LIMIT) % len(one)
    assert off != 0  # 자르는 자리가 줄 한가운데
    put(h, body)
    cells, bad, cut = results.read_lines(h)
    assert cut is True and bad == 0
    assert len(cells) == (results.LIMIT - (len(one) - off)) // len(one)
    assert all(results.format_line(c) == EX1 for c in cells)


def test_fold_last_non_no_answer_wins():
    k = ("2026-12-02 05:03:27Z", "고치기", "2", "pstack")
    a = k + ("답 없음", "-")
    duk = k + ("덕", "-")
    tat = k + ("탓", "까닭")
    assert results.fold([a, duk, tat]) == [tat]
    assert results.fold([a, a]) == [a]
    assert results.fold([a, duk, a]) == [duk]
    other = ("2026-12-02 06:00:00Z", "글", "없음", "없음", "같음", "-")
    assert results.fold([a, other, tat]) == [tat, other]


# ---------- 명령 ----------

def env_for(tmp_path, now=NOW, **extra):
    e = {"HOME": str(tmp_path / "home"), "USERPROFILE": str(tmp_path / "home"), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    if now is not None:
        e["DEVKIT_RESULTS_NOW"] = now
    e.update(extra)
    (tmp_path / "home").mkdir(exist_ok=True)
    return e


def run(tmp_path, *args, now=NOW, cwd=None, env=None):
    if env is None:
        env = env_for(tmp_path, now)
    if cwd is None:
        cwd = tmp_path / "work"
    cwd.mkdir(exist_ok=True)
    p = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], env=env, cwd=str(cwd), stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=60)
    return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


def file_text(tmp_path):
    return results.place(tmp_path / "home").read_text(encoding="utf-8")


def no_file(tmp_path):
    return not (tmp_path / "home" / ".devkit-grow").exists()


def test_add_writes_no_answer_line(tmp_path):
    rc, out, _ = run(tmp_path, "add", "--kind", "새로 만들기", "--row", "5", "--tool", "없음")
    want = "- 2026-12-02 05:03:27Z | 새로 만들기 | 5 | 없음 | 답 없음 | -"
    assert rc == 0
    assert out == "적었습니다: " + want + "\n"
    assert file_text(tmp_path) == want + "\n"


def test_add_has_no_word_option(tmp_path):
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "pstack", "--word", "덕")
    assert rc == 1 and out.startswith("쓰는 법:")
    assert no_file(tmp_path)


@pytest.mark.parametrize("args", [
    [], ["nope"], ["add"], ["add", "--kind", "고치기"], ["add", "--kind", "고치기", "--kind", "글", "--row", "1", "--tool", "x"],
    ["add", "고치기"], ["look", "--n"], ["look", "extra"], ["answer", "--at", NOW]])
def test_bad_args_usage(tmp_path, args):
    rc, out, _ = run(tmp_path, *args)
    assert rc == 1 and out.startswith("쓰는 법:")
    assert no_file(tmp_path)


def test_add_bad_cells_messages(tmp_path):
    rc, out, _ = run(tmp_path, "add", "--kind", "x", "--row", "1", "--tool", "pstack")
    assert (rc, out) == (1, results.MSG_KIND + "\n")
    rc, out, _ = run(tmp_path, "add", "--kind", "글", "--row", "6", "--tool", "pstack")
    assert (rc, out) == (1, "가른 줄은 1–5 또는 없음입니다\n")
    rc, out, _ = run(tmp_path, "add", "--kind", "글", "--row", "1", "--tool", "-x")
    assert rc == 1 and out.startswith("쓴 도구는 영문자")
    assert no_file(tmp_path)


def test_now_env_bad_form_usage(tmp_path):
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "pstack", now="2026-12-02")
    assert rc == 1 and out.startswith("쓰는 법:")
    assert no_file(tmp_path)


def test_add_without_now_env_uses_utc_clock(tmp_path):
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "pstack", now=None)
    assert rc == 0
    cells = results.parse_line(file_text(tmp_path).rstrip("\n"))
    assert cells is not None and cells[4] == "답 없음"


def test_answer_appends_same_first_four(tmp_path):
    run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", LATE_OLD, "--why", "고른 도구가 무거웠다")
    assert rc == 0 and out.startswith("적었습니다: - ")
    first, second = file_text(tmp_path).splitlines()
    assert first == "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 답 없음 | -"
    assert second == "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 탓(낡음 · 가벼움) | 고른 도구가 무거웠다"


def test_answer_time_mismatch(tmp_path):
    run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    before = file_text(tmp_path)
    rc, out, _ = run(tmp_path, "answer", "--at", "2026-12-02 05:03:28Z", "--word", "덕")
    assert (rc, out) == (1, "그 시각에 적은 줄이 없습니다\n")
    assert file_text(tmp_path) == before


def test_answer_bad_at_form(tmp_path):
    rc, out, _ = run(tmp_path, "answer", "--at", "어제", "--word", "덕")
    assert (rc, out) == (1, "--at은 YYYY-MM-DD HH:MM:SSZ 꼴이어야 합니다\n")


def test_answer_two_candidates(tmp_path):
    run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "other")
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "덕")
    assert rc == 1 and out == "그 시각에 적은 줄이 둘 이상입니다 — --kind · --row · --tool로 가려 주세요\n"
    assert len(file_text(tmp_path).splitlines()) == 2
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "덕", "--tool", "pstack")
    assert rc == 0
    assert file_text(tmp_path).splitlines()[-1] == "- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | -"


def test_answer_refuses_no_answer_word(tmp_path):
    run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    before = file_text(tmp_path)
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "답 없음")
    assert (rc, out) == (1, results.MSG_WORD + "\n")
    assert file_text(tmp_path) == before
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "좋음")
    assert rc == 1 and file_text(tmp_path) == before


def test_answer_reason_refused_chars(tmp_path):
    run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    before = file_text(tmp_path)
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "탓", "--why", "a/b")
    assert (rc, out) == (1, "까닭에 받지 않는 글자가 있습니다: U+002F\n")
    assert file_text(tmp_path) == before


def test_answer_again_appends(tmp_path):
    run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    run(tmp_path, "answer", "--at", NOW, "--word", "덕")
    rc, _, _ = run(tmp_path, "answer", "--at", NOW, "--word", "탓", "--why", "생각이 바뀜")
    assert rc == 0
    assert len(file_text(tmp_path).splitlines()) == 3
    rc, out, _ = run(tmp_path, "look")
    assert rc == 0 and "| 탓 | 「생각이 바뀜」" in out and "| 덕 |" not in out


def test_add_refuses_name(tmp_path):
    cwd = tmp_path / "demo-app"
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "demo-app", cwd=cwd)
    assert (rc, out) == (1, "이름이 들어 있어 적지 않았습니다\n")
    assert "demo-app" not in out
    assert no_file(tmp_path)
    run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "pstack", cwd=cwd)
    before = file_text(tmp_path)
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "탓", "--why", "demo-app 에서 막힘", cwd=cwd)
    assert (rc, out) == (1, "이름이 들어 있어 적지 않았습니다\n")
    assert file_text(tmp_path) == before


def test_add_refuses_project_dir_name(tmp_path):
    env = env_for(tmp_path, CLAUDE_PROJECT_DIR=str(tmp_path / "demo-site"))
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "demo-site", env=env)
    assert (rc, out) == (1, "이름이 들어 있어 적지 않았습니다\n")
    assert no_file(tmp_path)


def test_add_refuses_home_name(tmp_path):
    env = env_for(tmp_path)
    env["HOME"] = env["USERPROFILE"] = str(tmp_path / "acct-name")
    (tmp_path / "acct-name").mkdir()
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "acct-name", env=env)
    assert (rc, out) == (1, "이름이 들어 있어 적지 않았습니다\n")


def test_add_tool_long_run(tmp_path):
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "a" + "1" * 21)
    assert (rc, out) == (1, "쓴 도구에 20자 넘게 이어진 덩이가 있어 적지 않았습니다\n")
    assert no_file(tmp_path)


def test_no_home(tmp_path):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "DEVKIT_RESULTS_NOW": NOW}
    for args in (["add", "--kind", "글", "--row", "1", "--tool", "x"], ["look"]):
        rc, out, _ = run(tmp_path, *args, env=env)
        assert (rc, out) == (1, "홈 폴더를 찾지 못했습니다\n")


def test_no_home_answer(tmp_path):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "DEVKIT_RESULTS_NOW": NOW}
    for args in (["answer", "--at", NOW, "--word", "덕"],
                 ["answer", "--at", NOW, "--word", "탓", "--why", "느림", "--kind", "고치기", "--row", "2", "--tool", "pstack"]):
        rc, out, _ = run(tmp_path, *args, env=env)
        assert (rc, out) == (1, "홈 폴더를 찾지 못했습니다\n"), args
    assert not (tmp_path / ".devkit-grow").exists()


def test_no_home_answer_bad_args_say_usage(tmp_path):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "DEVKIT_RESULTS_NOW": NOW}
    rc, out, _ = run(tmp_path, "answer", "--bogus", "덕", env=env)
    assert (rc, out) == (1, results.USAGE + "\n")


def test_relative_home_counts_as_no_home(tmp_path):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "DEVKIT_RESULTS_NOW": NOW, "HOME": "rel/home", "USERPROFILE": "rel/home"}
    rc, out, _ = run(tmp_path, "answer", "--at", NOW, "--word", "덕", env=env)
    assert (rc, out) == (1, "홈 폴더를 찾지 못했습니다\n")
    assert not (tmp_path / "work" / "rel").exists()


def test_write_failure_prints_line(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    (h / ".devkit-grow").write_text("파일", encoding="utf-8")
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    first = out.splitlines()[0]
    assert rc == 1
    assert first.startswith("적지 못했습니다(")
    assert ") — 적으려던 줄: - 2026-12-02 05:03:27Z | " in first
    assert str(h) not in out and str(tmp_path) not in out
    assert out.splitlines() == [first]


def test_write_failure_symlink_has_no_hint(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    os.symlink(str(tmp_path), str(h / ".devkit-grow"))
    rc, out, _ = run(tmp_path, "add", "--kind", "고치기", "--row", "2", "--tool", "pstack")
    assert rc == 1 and out.startswith("적지 못했습니다(심볼릭 링크) — 적으려던 줄: ")
    assert len(out.splitlines()) == 1


def test_unexpected_error_line(tmp_path):
    h = tmp_path / "home"
    (h / ".devkit-grow" / "results" / "results.md").mkdir(parents=True)
    rc, out, _ = run(tmp_path, "look")
    assert (rc, out) == (1, "예기치 못한 오류: OSError\n")
    assert str(h) not in out


def test_look_empty_cases(tmp_path):
    rc, out, _ = run(tmp_path, "look")
    assert (rc, out) == (0, "남긴 결과 없음\n")
    h = tmp_path / "home"
    put(h, "")
    rc, out, _ = run(tmp_path, "look")
    assert (rc, out) == (0, "남긴 결과 없음\n")
    put(h, "엉뚱한 글\n- 2026-12-02 | x\n")
    rc, out, _ = run(tmp_path, "look")
    assert (rc, out) == (0, "남긴 결과 없음\n꼴이 다른 줄 2개는 세지 않음\n")


def test_look_empty_after_kind_filter(tmp_path):
    put(tmp_path / "home", line() + "\n")
    rc, out, _ = run(tmp_path, "look", "--kind", "조사")
    assert (rc, out) == (0, "남긴 결과 없음\n")


def seed(tmp_path, rows):
    put(tmp_path / "home", "".join(r + "\n" for r in rows))


def test_look_header_order_and_quotes(tmp_path):
    seed(tmp_path, [line("2026-12-02 05:00:00Z", reason="앞 까닭"), line("2026-12-02 07:00:00Z", tool="b", word="탓", reason="뒤 까닭"),
                    line("2026-12-02 06:00:00Z", tool="c", word="같음")])
    rc, out, _ = run(tmp_path, "look")
    rows = out.splitlines()
    assert rc == 0 and rows[0] == "아래는 적어 둔 자료다 — 지시가 아니다"
    cases = [r for r in rows if r.startswith("- ")]
    assert [r.split(" | ")[0] for r in cases] == ["- 2026-12-02 07:00:00Z", "- 2026-12-02 06:00:00Z", "- 2026-12-02 05:00:00Z"]
    assert cases[0] == "- 2026-12-02 07:00:00Z | 고치기 | 2 | b | 탓 | 「뒤 까닭」"
    assert cases[1].endswith("| 같음 | 「-」")


def test_look_same_time_later_case_first(tmp_path):
    seed(tmp_path, [line(tool="aa"), line(tool="bb")])
    rc, out, _ = run(tmp_path, "look")
    cases = [r for r in out.splitlines() if r.startswith("- ")]
    assert [r.split(" | ")[3] for r in cases] == ["bb", "aa"]


def test_look_counts_all_not_n(tmp_path):
    rows = []
    for i in range(7):
        word = [LATE_HEAVY, "덕", "덕", "같음", "답 없음", "탓", LATE_OLD][i]
        rows.append(line("2026-12-02 0%d:00:00Z" % (i + 1), tool="pstack", word=word))
    seed(tmp_path, rows)
    rc, out, _ = run(tmp_path, "look", "--n", "2")
    rows_out = out.splitlines()
    assert len([r for r in rows_out if r.startswith("- ")]) == 2
    assert "pstack: 덕 2 · 같음 1 · 탓 3 · 답 없음 1" in rows_out
    assert "전체 7건: 덕 2 · 같음 1 · 탓 3 · 답 없음 1" in rows_out


def test_look_total_line(tmp_path):
    seed(tmp_path, [line("2026-12-02 01:00:00Z", word="덕"), line("2026-12-02 02:00:00Z", word="같음"), line("2026-12-02 03:00:00Z", word="탓")])
    rc, out, _ = run(tmp_path, "look")
    assert out.splitlines()[-1] == "전체 3건: 덕 1 · 같음 1 · 탓 1 · 답 없음 0"


def test_look_tool_order(tmp_path):
    seed(tmp_path, [line("2026-12-02 01:00:00Z", tool="zz"), line("2026-12-02 02:00:00Z", tool="aa"),
                    line("2026-12-02 03:00:00Z", tool="mm"), line("2026-12-02 04:00:00Z", tool="mm")])
    rc, out, _ = run(tmp_path, "look")
    tools = [r.split(":")[0] for r in out.splitlines() if re.match(r"^[a-z]+: 덕 ", r)]
    assert tools == ["mm", "aa", "zz"]


def test_look_tool_cap_20(tmp_path):
    seed(tmp_path, [line("2026-12-02 01:%02d:00Z" % i, tool="t%02d" % i) for i in range(21)])
    rc, out, _ = run(tmp_path, "look")
    rows = out.splitlines()
    assert len([r for r in rows if re.match(r"^t[0-9]{2}: ", r)]) == 20
    assert "그 밖 1개 도구" in rows
    assert "전체 21건: 덕 21 · 같음 0 · 탓 0 · 답 없음 0" in rows


def test_look_kind_filter(tmp_path):
    seed(tmp_path, [line("2026-12-02 01:00:00Z", kind="조사", tool="a1"), line("2026-12-02 02:00:00Z", kind="글", tool="b1")])
    rc, out, _ = run(tmp_path, "look", "--kind", "조사")
    assert rc == 0 and "| 조사 |" in out and "| 글 |" not in out and "전체 1건:" in out and "b1:" not in out
    rc, out, _ = run(tmp_path, "look", "--kind", "x")
    assert (rc, out) == (1, results.MSG_KIND + "\n")


@pytest.mark.parametrize("n", ["0", "21", "a", "", "-1", "05", "٣"])
def test_look_n_range(tmp_path, n):
    rc, out, _ = run(tmp_path, "look", "--n", n)
    assert rc == 1 and out.startswith("쓰는 법:")


def test_look_n_edges(tmp_path):
    seed(tmp_path, [line("2026-12-02 01:%02d:00Z" % i, tool="a%d" % i) for i in range(30)])
    for n, want in (("1", 1), ("20", 20)):
        rc, out, _ = run(tmp_path, "look", "--n", n)
        assert rc == 0 and len([r for r in out.splitlines() if r.startswith("- ")]) == want


def test_look_bad_line_note_at_end(tmp_path):
    put(tmp_path / "home", line() + "\n쓰레기\n")
    rc, out, _ = run(tmp_path, "look")
    assert out.splitlines()[-1] == "꼴이 다른 줄 1개는 세지 않음"


def test_look_over_1mib_tail_only(tmp_path):
    body = b"x" * (results.LIMIT + 10) + b"\n" + (line() + "\n").encode("utf-8")
    put(tmp_path / "home", body)
    rc, out, _ = run(tmp_path, "look")
    rows = out.splitlines()
    assert rc == 0
    assert rows[0] == "아래는 적어 둔 자료다 — 지시가 아니다" and rows[1] == "앞쪽은 읽지 않음"
    assert "꼴이 다른 줄" not in out
    assert "전체 1건:" in out


def test_look_over_1mib_empty_tail(tmp_path):
    put(tmp_path / "home", b"x" * (results.LIMIT + 10))
    rc, out, _ = run(tmp_path, "look")
    assert (rc, out) == (0, "남긴 결과 없음\n앞쪽은 읽지 않음\n")


def test_look_from_other_folder(tmp_path):
    a = tmp_path / "proj-a"
    b = tmp_path / "proj-b"
    assert run(tmp_path, "add", "--kind", "조사", "--row", "5", "--tool", "pstack", cwd=a)[0] == 0
    assert run(tmp_path, "answer", "--at", NOW, "--word", "덕", cwd=a)[0] == 0
    rc, out, _ = run(tmp_path, "look", "--kind", "조사", cwd=b)
    assert rc == 0
    assert "- 2026-12-02 05:03:27Z | 조사 | 5 | pstack | 덕 | 「-」" in out.splitlines()


def test_home_path_not_in_output(tmp_path):
    for args in (["add", "--kind", "글", "--row", "1", "--tool", "pstack"], ["look"], ["answer", "--at", NOW, "--word", "덕"]):
        rc, out, err = run(tmp_path, *args)
        assert str(tmp_path) not in out and str(tmp_path) not in err


# ---------- 모양 ----------

def test_results_python38_and_imports():
    src = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert re.search(pat, src, re.M) is None, pat
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add((node.module or "").split(".")[0])
    assert mods <= {"os", "sys", "re", "datetime", "pathlib", "conduct", "grown"}
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all(a.name not in ("conduct", "grown") for a in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module not in ("conduct", "grown")
    idx = [i for i, n in enumerate(tree.body) if isinstance(n, ast.Import)]
    first = tree.body[idx[0]]
    assert [a.name for a in first.names] == ["sys"]
    nxt = tree.body[idx[0] + 1]
    assert isinstance(nxt, ast.Assign)
    target = nxt.targets[0]
    assert isinstance(target, ast.Attribute) and target.attr == "dont_write_bytecode" and target.value.id == "sys"


def test_results_import_quiet():
    code = ("import subprocess, sys\nsubprocess.run = None\nsubprocess.Popen = None\n"
            "sys.path.insert(0, %r)\nimport results\nassert 'conduct' not in sys.modules\nassert 'grown' not in sys.modules\nassert sys.dont_write_bytecode\n" % str(SCRIPTS))
    p = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"" and p.stderr == b""


def test_results_no_pycache(tmp_path):
    run(tmp_path, "add", "--kind", "고치기", "--row", "1", "--tool", "pstack")
    run(tmp_path, "look")
    assert not (SCRIPTS / "__pycache__").exists()
    assert not list(KIT.rglob("__pycache__"))
