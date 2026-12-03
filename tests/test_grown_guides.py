"""devkit 안내(kit/skills/*/SKILL.md) 시험 — 이 판에서 새로 생기는 안내의 글 · 줄 수 · 금지 낱말 · 가리키는 이름."""
import re
import sys
from pathlib import Path

from test_check import BED_WORDS

sys.dont_write_bytecode = True

SKILLS = Path(__file__).resolve().parents[1] / "kit" / "skills"
NEW_GUIDES = ("make",)

# 계획 0.19의 전문(글자 그대로)
MAKE_TEXT = """---
name: make
description: 사용자가 스킬로 만들어 두자고 하거나, 끝 보고 뒤 「스킬로 만들어 둘까요」에 「예」라고 했을 때 읽는다 — 글만 든 스킬 하나를 이 프로젝트나 선반에 만든다.
---

# make — 만들어 쓰기

스크립트는 이 스킬 폴더에서 두 칸 위의 `scripts/grown.py`다(`python3`이 없으면 `python`).

## 언제
- 사용자가 먼저 말했을 때 — 바로.
- `results.py add`의 출력에 「만들지 물을 때」가 붙었을 때: 끝 보고의 한마디 물음 **바로 뒤에 한 줄로** 「스킬로 만들어 둘까요」를 묻는다(앞 건의 시각과 까닭을 함께). 답이 섞여 오면 한마디는 `answer`로, 「예」는 이 안내로 간다. 한마디만 오면 사양으로 보고 다시 묻지 않는다.
- 세 번째부터는 스스로 묻지 않는다.
- 지켜보지 않는 실행에서는 하지 않는다.

## 차례
1. 무엇을 스킬로 둘지 한 줄로 말한다 — 언제 부르고 무엇을 하는지.
2. 어디에 둘지 묻는다 — 이 프로젝트에만(프로젝트의 `.claude/skills/`) / 여러 프로젝트에서(선반의 `made`). 추천을 붙인다.
3. 초안을 쓴다 — 아래 꼴로. 초안 폴더는 작업 폴더 밖의 임시 자리에 둔다(하니스가 준 대화별 임시 자리 · 없으면 OS의 임시 자리 아래 새 폴더). 스킬 만드는 도구가 이미 깔려 있으면 초안에 써도 된다.
4. 본다 — `python3 <두 칸 위>/scripts/grown.py check --from <초안 폴더>`. 거절이면 까닭대로 고치고 다시 본다.
5. 글 전체를 보이고 승인을 받는다.
6. 승인되면 `check`가 찍은 `make에 넘길 인자` 줄에 `--where`와 `--project <지금 프로젝트>`를 채워 하나만 친다. 고치는 것이면 `--replace`를 붙이고, 승인을 청할 때 바뀐 줄을 보인다.

## 만든 스킬의 꼴
- `SKILL.md` 하나와 참고 글 몇 개 — 모두 `.md` · 다섯 개까지 · `SKILL.md`는 120줄까지.
- 머리말은 `name`과 `description` 둘뿐이다. `name`은 폴더 이름과 같고, 소문자 · 숫자 · 붙임표로 23자까지.
- `description`에 언제 부르고 무엇을 하는지를 적는다.
- 글만이다 — 셸을 돌리는 꼴(`!` 뒤 백틱)과 `@` 파일 참조를 쓰지 않는다. 도는 것이 필요하면 스킬이 아니라 꾸러미의 일이고 사람이 손으로 만든다.
- 이름에 프로젝트 · 홈 · 저장소의 이름을 넣지 않는다.

## 누가 치나
- `make`는 막는 훅이 「묻기」로 잡는다. 두 자리 모두 샌드박스 밖에 써야 한다.
- 샌드박스를 켜고 밖 실행을 허용한 프로젝트: 처음부터 샌드박스 밖 실행으로 청한다.
- 샌드박스 밖 실행을 끈 프로젝트: 명령 글을 한 줄로 보이고 기다린다 — 사용자가 `!`로 치거나 제 터미널에서 친다.

## 만든 뒤
- 이 프로젝트에만: 다음 차례부터 `/<이름>`으로 불린다(안 보이면 스킬을 다시 읽힌다). 자란 줄에는 올리지 못한다.
- 선반에: 이 대화에서 쓰려면 사용자가 `/reload-plugins`를 친다. 다른 프로젝트에서는 그 프로젝트에서 `grown.py on made --project <그 프로젝트>` 하나다. `made`는 꾸러미 하나라 고치면 켜 둔 모든 프로젝트에 한꺼번에 바뀐다 — 있던 스킬을 바꿀 때는 이 말을 승인 화면에 적고, 끝난 뒤 찍힌 「다른 프로젝트 n곳」을 그대로 옮긴다.
- 「거절」 · 「멈춤」이면 찍힌 까닭을 그대로 옮긴다.
"""


def guide(name):
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def test_make_guide_text():
    assert (SKILLS / "make" / "SKILL.md").read_bytes() == MAKE_TEXT.encode("utf-8")


def test_guides_lines():
    for name in NEW_GUIDES:
        assert len(guide(name).split("\n")) - 1 <= 60, name


def test_guides_no_bed_words():
    for name in NEW_GUIDES:
        low = guide(name).lower()
        for w in BED_WORDS:
            assert w not in low, (name, w)


def test_guides_refs_known():
    known = set(p.name for p in SKILLS.iterdir() if p.is_dir())
    for name in NEW_GUIDES:
        for ref in re.findall(r"devkit:([a-z-]+)", guide(name)):
            assert ref in known, (name, ref)
