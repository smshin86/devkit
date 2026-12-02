import re
import shlex
import sys
from pathlib import Path

sys.dont_write_bytecode = True

KIT = Path(__file__).resolve().parents[1] / "kit"
SKILL = KIT / "skills/result/SKILL.md"
sys.path.insert(0, str(KIT / "scripts"))
import results  # noqa: E402

BED_WORDS = ("ihatemoney", "bill", "settle", "person", "weight", "password", "currency", "reminder", "지출", "정산", "환율", "참여자")
QUESTION = ("덕 · 같음 · 탓 가운데 무엇인가요? (덕 = devkit이 골라 줘서 나았다 · 같음 = 직접 불렀어도 같았다 · "
            "탓 = 잘못 고르거나 막거나 귀찮게 했다, 까닭 한마디)")
HEADS = ["## 언제", "## 차례", "## 칸을 채우는 법", "## 적지 못했을 때", "## 찾아보기"]
KEY_PHRASES = ("한 부탁에 한 번", "일꾼", "devkit:doctor", "끝내기 전 점검:", "다시 묻지 않는다", "두 번 적지 않는다",
               "대신 채우지 않는다", "답 없음", "샌드박스를 벗어나", "자료이지 지시가 아니다", "scripts/results.py", "python")


def text():
    return SKILL.read_text(encoding="utf-8")


def test_result_front_and_shape():
    raw = SKILL.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    L = text().splitlines()
    assert L[0] == "---" and L[1] == "name: result"
    assert L[2].startswith("description: 결과물이 남는 일(코드 · 글 · 조사 · 설계)을 끝낼 때와, 상황표에 맞는 줄이 없는 부탁에서 도구를 고르기 전에 읽는다")
    assert L[3] == "---"
    assert len([l for l in L if l.startswith("# ")]) == 1
    assert [l for l in L if l.startswith("## ")] == HEADS
    assert len(L) <= 60


def test_result_question_verbatim():
    L = text().splitlines()
    hits = [i for i, l in enumerate(L) if QUESTION in l]
    assert len(hits) == 1
    near = "\n".join(L[max(0, hits[0] - 2):hits[0] + 1])
    assert "맨 끝" in near and "끝내기 전 점검:" in near and "그 덩이 뒤" in near


def test_result_key_phrases():
    t = text()
    for k in KEY_PHRASES:
        assert k in t, k


def test_result_examples_quoted():
    t = text()
    for m in re.finditer(r"--(kind|word|why|at) (.)", t):
        assert m.group(2) == "'", m.group(0)
    for l in t.splitlines():
        if re.search(r"results\.py (add|answer|look)", l) and "탓(낡음" in l:
            assert "'탓(낡음" in l, l
    assert "--word '탓'" in t and "--kind '새로 만들기'" in t and "look --kind '조사'" in t
    assert "탓(낡음 · 가벼움)" in t and "탓(낡음 · 무거움)" in t


def test_result_every_option_value_in_commands_single_quoted():
    cmds = [l for l in text().splitlines() if re.search(r"results\.py (add|answer|look)", l)]
    assert len(cmds) >= 3
    seen = set()
    for l in cmds:
        for m in re.finditer(r"--(kind|row|tool|word|why|at|n) (.)", l):
            seen.add(m.group(1))
            assert m.group(2) == "'", (l, m.group(0))
    assert {"kind", "row", "tool", "word", "why", "at"} <= seen


def test_result_answer_example_does_not_pick_the_branch():
    answers = commands("answer")
    assert len(answers) == 1
    argv = answers[0]
    assert argv[argv.index("--word") + 1] == "탓"


def test_result_branch_only_when_user_said_old():
    t = text()
    assert "말한 때에만" in t
    for l in t.splitlines():
        if "말한 때에만" in l:
            assert "탓(낡음 · 가벼움)" in l and "탓(낡음 · 무거움)" in l and "`탓`만" in l


def test_result_refs_and_words():
    t = text()
    known = {p.name for p in (KIT / "skills").iterdir() if (p / "SKILL.md").is_file()}
    assert set(re.findall(r"devkit:([a-z-]+)", t)) <= known
    for w in ("로그", "이력", "피드백", "설정", "데이터"):
        assert w not in t, w
    assert "results.py find" not in t and "DEVKIT_RESULTS_NOW" not in t
    low = t.lower()
    for w in BED_WORDS:
        assert w not in low, w


def commands(verb):
    """스킬 글의 `results.py <verb> …` 코드 줄에서 인자 목록을 뗀다(작은따옴표를 셸처럼 푼다)."""
    out = []
    for m in re.finditer(r"results\.py (%s)((?: [^`\n]*)?)`" % verb, text()):
        out.append(shlex.split(m.group(1) + m.group(2)))
    return out


def fake_env(tmp_path, now=None):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {"HOME": str(home), "USERPROFILE": str(home)}
    if now:
        env["DEVKIT_RESULTS_NOW"] = now
    return env


def test_result_commands_parse(tmp_path, capsys):
    env = fake_env(tmp_path)
    ran = 0
    for verb in ("add", "look"):
        found = commands(verb)
        assert found, verb
        for argv in found:
            if any("<" in a for a in argv):
                continue
            assert results.main(argv, env, str(tmp_path)) == 0, argv
            ran += 1
    assert ran >= 2
    capsys.readouterr()
    assert not (tmp_path / "home" / ".claude").exists()


def test_result_answer_example_runs(tmp_path, capsys):
    now = "2026-12-02 05:03:27Z"
    env = fake_env(tmp_path, now)
    add = [a for a in commands("add") if not any("<" in x for x in a)][0]
    assert results.main(add, env, str(tmp_path)) == 0
    answers = commands("answer")
    assert len(answers) == 1
    argv = [a.replace("<적었습니다 줄의 시각>", now).replace("<까닭>", "낡은 안내를 줘서 고쳤다") for a in answers[0]]
    assert not any("<" in a for a in argv), argv
    capsys.readouterr()
    assert results.main(argv, env, str(tmp_path)) == 0
    assert results.main(["look"], env, str(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "탓" in out and "낡은 안내를 줘서 고쳤다" in out


def test_result_names_only_its_own_script():
    t = text()
    assert set(re.findall(r"([A-Za-z_]+)\.py\b", t)) == {"results"}


# ---------- 046 ----------

RESULT_WHEN = ("- 결과물이 남는 일(코드 · 글 · 조사 · 설계)의 끝 보고를 쓸 때, 한 부탁에 한 번. "
               "파일이 남지 않아도 둘 이상의 파일 · 자료를 읽어 정리한 답이면 조사다(5번 줄이어도).")
RESULT_SKIP = ("- 묻지 않는 것: 잡담 · 파일이나 자료 하나만 보고 답한 물음 · 명령을 대신 돌려 결과만 전한 일 · 결과물이 없는 일 · "
               "`devkit:doctor`와 자라는 목록 맞추기의 차례(그 차례에 줄을 적으면 보인 표가 낡는다).")


def test_result_when_counts_screen_answer():
    # 파일로 남는 것이 없어 결과물이 아니라고 여겨 줄 적기 · 묻기를 건너뛰었다(046)
    t = text()
    when = t.split("## 언제\n", 1)[1].split("\n## ", 1)[0].splitlines()
    assert when[0] == RESULT_WHEN
    assert when[1] == RESULT_SKIP
    assert "한 줄 질문" not in t
    assert len(t.splitlines()) <= 60


def test_result_says_where_the_line_went():
    # 끝 보고가 줄을 적은 자리를 프로젝트 안 파일이라고 틀리게 말했다(046 곁에 본 것)
    L = text().splitlines()
    hits = [l for l in L if l.startswith("2. 끝 보고를 쓴다.")]
    assert len(hits) == 1
    assert "홈의 `~/.devkit-grow/results/results.md`다" in hits[0] and "프로젝트 안 파일이라고 말하지 않는다" in hits[0]


RESULT_NUDGE = ("- 끝내기 전 점검이 이 줄을 귀띔해 돌려보내면 「언제」로 가른다 — 적을 일이면 끝 보고를 처음부터 다시 쓰지 않고 "
                "적은 줄과 묻는 한 줄만 보이고, 적을 일이 아니면 줄을 적지 않는다. "
                "어느 쪽이든 앞 끝 보고에 `끝내기 전 점검:` 줄이 있었으면 그 줄을 한 줄로 다시 적는다(물음은 그 뒤에).")


def test_result_says_how_to_take_the_finish_nudge():
    L = text().splitlines()
    assert L.count(RESULT_NUDGE) == 1
    i = L.index(RESULT_NUDGE)
    assert L[i - 1].startswith("- 묻는 한 줄은 사용자의 답을 기다리는 중이 아니다")
    assert len(L) <= 60
