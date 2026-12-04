import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPT = KIT / "install.py"
spec = importlib.util.spec_from_file_location("install", SCRIPT); install = importlib.util.module_from_spec(spec); spec.loader.exec_module(install)

PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]
# 0.2.0의 Codex 안내 세 줄 가운데 가운데 줄. 지금 규칙 한 장과 달라 손대지 않아야 한다.
LINE1 = ("devkit: when asked to build, change or fix something in a project, or to analyze how a project is built, "
         "read the devkit:start skill first, before reading or editing code. When continuing earlier work, read devkit:start first too.")
RULES_TEXT = (KIT / "rules.md").read_text(encoding="utf-8")
NOTE = install.NOTE_BEGIN + "\n" + RULES_TEXT + install.NOTE_END + "\n"
OLD_NOTE = install.NOTE_BEGIN + "\n" + LINE1 + "\n" + install.NOTE_END + "\n"
DESC = "일할 때 지키는 한 장(닮은 것이 하던 대로, 부탁한 것만, 끝에 사실대로)과, 큰 일일 때만 읽는 시작 안내·살펴보기(길 안내 한 장)"
KIT_FILES = {".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "hooks/hooks.json",
             "scripts/session_start.py", "scripts/work.py", "scripts/guard.py", "scripts/mask.py", "scripts/finish.py", "skills/start/SKILL.md", "skills/check/SKILL.md", "skills/find/SKILL.md", "skills/find/first-guide.md", "skills/find/screen-table.md", "skills/doctor/SKILL.md", "rules.md", "install.py", "README.md", "CREDITS.md", "tools.json", "scripts/doctor.py", "conduct.md", "scripts/conduct.py", "scripts/results.py", "scripts/grow.py", "skills/result/SKILL.md", "scripts/block.py", "scripts/fence.py", "scripts/grown.py", "skills/make/SKILL.md", "skills/seek/SKILL.md", "scripts/bounce.py"}


def make_env(tmp_path, tools=("claude", "codex"), rc=0):
    """가짜 HOME·CODEX_HOME과 가짜 claude·codex(/bin/sh 스크립트). 진짜 홈에는 닿지 않는다."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool in tools:
        exe = bin_dir / tool
        exe.write_text('#!/bin/sh\nprintf \'%s %s\\n\' "$(basename "$0")" "$*" >> "$FAKE_LOG"\nexit $FAKE_RC\n', encoding="utf-8")
        exe.chmod(0o755)
    e = {"HOME": str(tmp_path / "home"), "CODEX_HOME": str(tmp_path / "codex"),
         "PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_LOG": str(tmp_path / "log"), "FAKE_RC": str(rc)}
    assert Path(e["HOME"]) != Path.home() and Path(e["CODEX_HOME"]) != Path.home() / ".codex"
    return e


def inst(*args, env, script=SCRIPT, cwd=None):
    """cwd를 안 주면 make_env의 임시 폴더 옆 work/(git이 아닌 폴더)에서 돌린다 — pytest를 어디서 돌려도 018 멈춤에 걸리지 않는다."""
    if cwd is None:
        cwd = Path(env["HOME"]).parent / "work"
        cwd.mkdir(exist_ok=True)
    return subprocess.run([sys.executable, str(script), *args], env=env, stdin=subprocess.DEVNULL, cwd=str(cwd),
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def log_lines(tmp_path):
    return (tmp_path / "log").read_text(encoding="utf-8").splitlines()


def agents_path(tmp_path):
    return tmp_path / "codex" / "AGENTS.md"


def test_install_runs_claude_only(tmp_path):
    r = inst(env=make_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert log_lines(tmp_path) == [
        f"claude plugin marketplace add {KIT} --scope local", "claude plugin install devkit@devkit --scope local",
        "claude plugin update devkit@devkit --scope local"]
    assert "Claude Code: 깔았습니다." in r.stdout and "--codex-note" in r.stdout
    assert not agents_path(tmp_path).exists()


@pytest.mark.parametrize("args", [[], ["--codex-note"], ["--remove"]])
def test_codex_never_called(tmp_path, args):
    inst(*args, env=make_env(tmp_path))
    assert not [x for x in log_lines(tmp_path) if x.startswith("codex ")]


def test_codex_note_only_codex(tmp_path):
    r = inst("--codex-note", env=make_env(tmp_path, tools=("codex",)))
    assert r.returncode == 0, r.stdout + r.stderr
    assert agents_path(tmp_path).read_text(encoding="utf-8") == NOTE
    assert not (tmp_path / "log").exists()


def test_codex_note_adds_block_once(tmp_path):
    e = make_env(tmp_path, tools=("codex",))           # claude 없이 — "새 대화" 줄이 블록 덕에만 나오게
    assert inst("--codex-note", env=e).returncode == 0
    r = inst("--codex-note", env=e)
    assert r.returncode == 0 and "이미 있습니다" in r.stdout and "새 대화" in r.stdout
    assert agents_path(tmp_path).read_text(encoding="utf-8") == NOTE


def test_codex_note_keeps_crlf_korean(tmp_path):
    e = make_env(tmp_path)
    orig = "# 내 규칙\r\n- one\r\n".encode("utf-8")
    agents_path(tmp_path).parent.mkdir()
    agents_path(tmp_path).write_bytes(orig)
    assert inst("--codex-note", env=e).returncode == 0
    assert agents_path(tmp_path).read_bytes() == orig + NOTE.replace("\n", "\r\n").encode()
    assert inst("--remove", env=e).returncode == 0
    assert agents_path(tmp_path).read_bytes() == orig


def test_codex_note_appends_newline(tmp_path):
    e = make_env(tmp_path)
    agents_path(tmp_path).parent.mkdir()
    agents_path(tmp_path).write_bytes(b"x")
    assert inst("--codex-note", env=e).returncode == 0
    assert agents_path(tmp_path).read_bytes() == b"x\n" + NOTE.encode()
    assert inst("--remove", env=e).returncode == 0
    assert agents_path(tmp_path).read_bytes() == b"x\n"


def test_remove_only_our_block(tmp_path):
    e = make_env(tmp_path)
    agents_path(tmp_path).parent.mkdir()
    agents_path(tmp_path).write_bytes(("a\n- devkit is great\n" + NOTE + "b\n").encode("utf-8"))
    assert inst("--remove", env=e).returncode == 0
    assert agents_path(tmp_path).read_text(encoding="utf-8") == "a\n- devkit is great\nb\n"


@pytest.mark.parametrize("flag", ["--remove", "--codex-note"])
def test_broken_marker_untouched(tmp_path, flag):
    e = make_env(tmp_path)
    agents_path(tmp_path).parent.mkdir()
    raw = (install.NOTE_BEGIN + "\n").encode("utf-8")
    agents_path(tmp_path).write_bytes(raw)
    r = inst(flag, env=e)
    assert agents_path(tmp_path).read_bytes() == raw
    assert r.returncode == 1 and "AGENTS.md" in r.stdout


@pytest.mark.parametrize("flag", ["--remove", "--codex-note"])
def test_edited_block_untouched(tmp_path, flag):
    e = make_env(tmp_path)
    agents_path(tmp_path).parent.mkdir()
    raw = (install.NOTE_BEGIN + "\n" + RULES_TEXT + "- my own line\n" + install.NOTE_END + "\n").encode("utf-8")
    agents_path(tmp_path).write_bytes(raw)
    r = inst(flag, env=e)
    assert agents_path(tmp_path).read_bytes() == raw
    assert r.returncode == 1 and "AGENTS.md" in r.stdout


@pytest.mark.parametrize("flag", ["--remove", "--codex-note"])
def test_old_note_untouched(tmp_path, flag):
    e = make_env(tmp_path)
    agents_path(tmp_path).parent.mkdir()
    raw = OLD_NOTE.encode("utf-8")
    agents_path(tmp_path).write_bytes(raw)
    r = inst(flag, env=e)
    assert agents_path(tmp_path).read_bytes() == raw
    assert r.returncode == 1 and "AGENTS.md" in r.stdout


@pytest.mark.parametrize("codex_home_value", [None, ""])
def test_codex_home_default(tmp_path, codex_home_value):
    e = make_env(tmp_path)
    if codex_home_value is None:
        del e["CODEX_HOME"]
    else:
        e["CODEX_HOME"] = codex_home_value
    assert inst("--codex-note", env=e).returncode == 0
    assert (tmp_path / "home" / ".codex" / "AGENTS.md").read_text(encoding="utf-8") == NOTE


def test_codex_note_without_codex(tmp_path):
    r = inst("--codex-note", env=make_env(tmp_path, tools=("claude",)))
    assert r.returncode == 0 and "Codex" in r.stdout
    assert not (tmp_path / "codex").exists() and not (tmp_path / "home" / ".codex").exists()


@pytest.mark.parametrize("args", [["--codex-note", "--remove"], ["-x"], ["--remove", "--remove"]])
def test_bad_args(tmp_path, args):
    r = inst(*args, env=make_env(tmp_path))
    assert r.returncode == 1 and "--codex-note" in r.stdout
    assert not (tmp_path / "log").exists()


def test_install_failure_reported(tmp_path):
    r = inst(env=make_env(tmp_path, rc=1))
    assert r.returncode == 1 and "깔지 못했습니다" in r.stdout
    assert "새 대화" not in r.stdout and "--codex-note" not in r.stdout


def test_install_without_rules_refused(tmp_path):
    k = tmp_path / "k"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    (k / "rules.md").unlink()
    r = inst(env=make_env(tmp_path), script=k / "install.py")
    assert r.returncode == 1 and "rules.md" in r.stdout and "깔았습니다" not in r.stdout
    assert not (tmp_path / "log").exists()


def test_no_tools(tmp_path):
    e = make_env(tmp_path, tools=())
    r = inst(env=e)
    assert r.returncode == 1 and "찾지 못했습니다" in r.stdout
    agents_path(tmp_path).parent.mkdir()
    agents_path(tmp_path).write_bytes(("mine\n" + NOTE).encode("utf-8"))
    r = inst("--remove", env=e)
    assert r.returncode == 0 and "설치해 주세요" not in r.stdout
    assert agents_path(tmp_path).read_bytes() == b"mine\n"


def test_crlf_no_final_newline(tmp_path):
    e = make_env(tmp_path)
    agents_path(tmp_path).parent.mkdir()
    agents_path(tmp_path).write_bytes(b"a\r\nb")
    assert inst("--codex-note", env=e).returncode == 0
    assert agents_path(tmp_path).read_bytes() == b"a\r\nb\r\n" + NOTE.replace("\n", "\r\n").encode()


@pytest.mark.parametrize("flag", ["--codex-note", "--remove"])
def test_unwritable_agents_reported(tmp_path, flag):
    e = make_env(tmp_path)
    agents_path(tmp_path).mkdir(parents=True)          # AGENTS.md 자리에 폴더 — 읽기·쓰기가 실패한다
    r = inst(flag, env=e)
    assert "Traceback" not in r.stderr
    if flag == "--codex-note":
        assert r.returncode == 1 and "AGENTS.md" in r.stdout and "새 대화" not in r.stdout
    assert agents_path(tmp_path).is_dir()


def test_remove_runs_claude_remove_only(tmp_path):
    r = inst("--remove", env=make_env(tmp_path))
    assert r.returncode == 0
    assert log_lines(tmp_path) == ["claude plugin uninstall devkit@devkit --scope local"]
    assert not (tmp_path / "codex").exists()
    assert "--codex-note" not in r.stdout


def test_codex_note_despite_claude_failure(tmp_path):
    r = inst("--codex-note", env=make_env(tmp_path, rc=1))
    assert r.returncode == 1
    assert agents_path(tmp_path).read_text(encoding="utf-8") == NOTE
    assert "깔지 못했습니다" in r.stdout


def test_install_only_codex(tmp_path):
    r = inst(env=make_env(tmp_path, tools=("codex",)))
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (tmp_path / "log").exists()
    assert not agents_path(tmp_path).exists()
    assert "--codex-note" in r.stdout and "새 대화" not in r.stdout      # 아무것도 깔지 않았다


@pytest.mark.parametrize("flag", ["--codex-note", "--remove"])
def test_no_rules_reported(tmp_path, flag):
    k = tmp_path / "k"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    (k / "rules.md").unlink()
    e = make_env(tmp_path)
    agents_path(tmp_path).parent.mkdir()
    agents_path(tmp_path).write_bytes(b"mine\n")
    r = inst(flag, env=e, script=k / "install.py")
    assert r.returncode == 1
    assert "Traceback" not in r.stderr
    assert agents_path(tmp_path).read_bytes() == b"mine\n"


def test_block_read_from_rules(tmp_path):
    assert not hasattr(install, "NOTE_TEXT")
    k = tmp_path / "k"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    (k / "rules.md").write_text("# other\n\n- one\n", encoding="utf-8")
    r = inst("--codex-note", env=make_env(tmp_path), script=k / "install.py")
    assert r.returncode == 0, r.stdout + r.stderr
    assert agents_path(tmp_path).read_text(encoding="utf-8") == (
        install.NOTE_BEGIN + "\n# other\n\n- one\n" + install.NOTE_END + "\n")


def test_never_asks():
    assert "input(" not in SCRIPT.read_text(encoding="utf-8")


def test_install_is_python38():
    src = SCRIPT.read_text(encoding="utf-8")
    ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert not re.search(pat, src, re.M), pat


def test_manifests():
    def m(p):
        return json.loads((KIT / p).read_text(encoding="utf-8"))
    mk, cp = m(".claude-plugin/marketplace.json"), m(".claude-plugin/plugin.json")
    assert mk["plugins"][0]["version"] == cp["version"] == "0.10.8"
    assert mk["description"] == mk["plugins"][0]["description"] == cp["description"] == DESC
    assert mk["owner"] == {"name": "devkit"}
    assert set(cp) == {"name", "description", "version"}


def test_kit_files_exact():
    found = [p for p in KIT.rglob("*") if "__pycache__" not in p.parts]
    assert {p.relative_to(KIT).as_posix() for p in found if p.is_file()} == KIT_FILES
    assert {p.relative_to(KIT).as_posix() for p in found if p.is_dir()} == {".claude-plugin", "hooks", "scripts", "skills", "skills/start", "skills/find", "skills/check", "skills/doctor", "skills/result", "skills/make", "skills/seek"}


README = KIT / "README.md"
GLOSSARY = Path(__file__).resolve().parents[1] / "GLOSSARY.md"
README_LINE4 = ("작은 부탁에는 한 장만 읽힌다. 한 장이 큰 일이라고 가르면 시작 안내(`start`)를 더 읽는다. 이번 판이 프로젝트 안에 만드는 것은 `.devkit/` 폴더 하나와, 승인했을 때만 프로젝트 폴더의 `CLAUDE.local.md`의 두 줄과 `.claude/settings.local.json`에 더하는 값(`## 막기`)이다 — "
                "`.devkit/` 안에 길 안내 한 장(`.devkit/guide.md`)을 쓰고, 분석해 달라고 하면 화면 표 한 장(`.devkit/screens.md`)도 쓴다. git 프로젝트면 이 PC의 제외 목록에 한 줄씩 더해진다.")


def test_readme_finish_section():
    lines = README.read_text(encoding="utf-8").splitlines()
    assert lines.count("## 끝내기 전 점검") == 1
    start = lines.index("## 끝내기 전 점검")
    nxt = next(x for x in lines[start + 1:] if x.startswith("## "))
    assert nxt == "## 지우기"
    sec = lines[start:lines.index(nxt)]
    body = "\n".join(sec)
    for s in ("`devkit:check`", "저절로", "끄는 스위치가 없다", "Windows", "Codex", "Write·Edit", "작은 고침이어도"):
        assert s in body, s
    codex = [x for x in lines if x.startswith("| Codex | 끝내기 전 점검의 귀띔이 없다")]
    assert len(codex) == 1 and "skills/check/SKILL.md" in codex[0]
    assert len(sec) <= 13
    assert lines[3] == README_LINE4 and "`.devkit/screens.md`" in lines[3]


def test_readme_guard_off_line_says_finish_stays():
    lines = README.read_text(encoding="utf-8").splitlines()
    idx = [i for i, x in enumerate(lines) if x.startswith("- **끄는 법:**")]
    assert len(idx) == 1 and ".devkit-guard-off" in lines[idx[0]]
    nxt = lines[idx[0] + 1]
    assert nxt.startswith("- ") and "끝내기 전 점검" in nxt and "꺼지지 않는다" in nxt


def test_glossary_finish_check():
    lines = GLOSSARY.read_text(encoding="utf-8").splitlines()
    idx = [i for i, x in enumerate(lines) if x.startswith("**끝내기 전 점검**:")]
    assert len(idx) == 1
    assert lines[idx[0] + 1].strip()
    assert any(x.startswith("_Avoid_:") for x in lines[idx[0] + 2:idx[0] + 4])


def test_readme_finish_section_says_commands_and_limits():
    lines = README.read_text(encoding="utf-8").splitlines()
    start = lines.index("## 끝내기 전 점검")
    sec = lines[start:lines.index("## 지우기")]
    body = "\n".join(sec)
    for s in ("Write·Edit", "명령", "다른 AI", "지우기", "이름 바꾸기", "되풀이", "/mnt/"):
        assert s in body, s
    assert "AI가 파일 고치기 도구(Write·Edit)로 직접 고친 것만 센다" not in body
    assert len(sec) <= 13


@pytest.mark.parametrize("args,scope", [
    ([], "local"), (["--scope", "user"], "user"), (["--scope", "project"], "project"),
    (["--codex-note", "--scope", "local"], "local"), (["--scope", "user", "--codex-note"], "user")])
def test_scope_logged(tmp_path, args, scope):
    r = inst(*args, env=make_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    lines = log_lines(tmp_path)
    assert len(lines) == 3 and all(x.endswith(f" --scope {scope}") for x in lines)
    assert [x.split()[2] for x in lines] == ["marketplace", "install", "update"]
    assert not [x for x in lines if "uninstall" in x or "marketplace remove" in x]


@pytest.mark.parametrize("args,scope", [
    (["--remove"], "local"), (["--remove", "--scope", "user"], "user"), (["--scope", "project", "--remove"], "project")])
def test_remove_scope(tmp_path, args, scope):
    r = inst(*args, env=make_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert log_lines(tmp_path) == [f"claude plugin uninstall devkit@devkit --scope {scope}"]


def test_remove_keeps_market(tmp_path):
    r = inst("--remove", env=make_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert not [x for x in log_lines(tmp_path) if "marketplace remove" in x]
    assert "마켓 등록은 남겨 둡니다" in r.stdout and "claude plugin marketplace remove devkit" in r.stdout


@pytest.mark.parametrize("args", [
    ["--scope"], ["--scope", "all"], ["--scope=local"], ["--scope", "local", "--scope", "user"],
    ["--scope", "local", "--codex-note", "--remove"], ["local"]])
def test_bad_scope_args(tmp_path, args):
    r = inst(*args, env=make_env(tmp_path))
    assert r.returncode == 1 and "--codex-note" in r.stdout
    assert not (tmp_path / "log").exists()


@pytest.mark.parametrize("args,rc", [([], 1), (["--scope", "project"], 1), (["--codex-note"], 1), (["--scope", "user"], 0)])
def test_scope_refuses_home(tmp_path, args, rc):
    e = make_env(tmp_path)
    Path(e["HOME"]).mkdir()
    r = subprocess.run([sys.executable, str(SCRIPT), *args], env=e, cwd=e["HOME"], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == rc, r.stdout + r.stderr
    if rc:
        assert "홈 폴더에서는" in r.stdout
        assert not (tmp_path / "log").exists() and not agents_path(tmp_path).exists()
    else:
        assert len(log_lines(tmp_path)) == 3


def test_remove_allowed_at_home(tmp_path):
    e = make_env(tmp_path)
    Path(e["HOME"]).mkdir()
    r = subprocess.run([sys.executable, str(SCRIPT), "--remove"], env=e, cwd=e["HOME"], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert log_lines(tmp_path) == ["claude plugin uninstall devkit@devkit --scope local"]


def test_tilde_home_itself(tmp_path, monkeypatch):
    e = make_env(tmp_path)
    home = Path(e["HOME"]); home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    rh = Path(os.path.realpath(str(home)))      # tmp가 심볼릭 링크를 지나는 OS에서도 홈은 풀린 길로 견준다
    assert install._tilde(rh) == "~"
    assert install._tilde(rh / "p") == "~/p"
    other = Path(os.path.realpath(str(tmp_path))) / "other"
    assert install._tilde(other) == str(other)
    # 홈에서 --remove: 「설정에서 뺀 곳」에 홈 길 전체(계정 이름이 든 길)가 찍히지 않는다
    r = subprocess.run([sys.executable, str(SCRIPT), "--remove"], env=e, cwd=str(home), stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "설정에서 뺀 곳: ~/.claude/settings.local.json" in r.stdout.splitlines()
    assert os.path.realpath(str(home)) not in r.stdout


def test_install_says_scope_and_doctor(tmp_path):
    r = inst(env=make_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Claude Code: 깔았습니다." in r.stdout
    assert "범위: local — 이 폴더의 프로젝트에만 · 나만" in r.stdout
    assert "적힌 곳:" in r.stdout and "settings.local.json" in r.stdout
    assert "`devkit:doctor`를 한 번 돌리면 도구를 맞춥니다" in r.stdout


def test_codex_hint_with_scope(tmp_path):
    r = inst("--scope", "local", env=make_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"python3 {KIT}/install.py --codex-note" in r.stdout


@pytest.mark.parametrize("tools", [("claude", "codex"), ("codex",)])
def test_doctor_line_only_when_installed(tmp_path, tools):
    r = inst(env=make_env(tmp_path, tools=tools, rc=1))
    assert "devkit:doctor" not in r.stdout


def test_no_module_command_lists():
    assert not hasattr(install, "CLAUDE_INSTALL") and not hasattr(install, "CLAUDE_REMOVE")


def test_reinstall_no_remove(tmp_path):
    e = make_env(tmp_path)
    assert inst(env=e).returncode == 0 and inst(env=e).returncode == 0
    lines = log_lines(tmp_path)
    assert len(lines) == 6 and not [x for x in lines if "uninstall" in x or "marketplace remove" in x]


def test_install_update_failure(tmp_path):
    e = make_env(tmp_path)
    exe = tmp_path / "bin" / "claude"
    exe.write_text('#!/bin/sh\nprintf \'%s %s\\n\' "$(basename "$0")" "$*" >> "$FAKE_LOG"\n'
                   'if [ "$2" = "update" ]; then exit 1; fi\nexit 0\n', encoding="utf-8")
    exe.chmod(0o755)
    r = inst(env=e)
    assert r.returncode == 1 and "깔지 못했습니다" in r.stdout
    assert "devkit:doctor" not in r.stdout and "깔았습니다" not in r.stdout
    assert len(log_lines(tmp_path)) == 3


def _readme_section(lines, head):
    start = lines.index(head)
    nxt = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    return lines[start:nxt]


def test_readme_tools_sections():
    text = README.read_text(encoding="utf-8")
    lines = text.splitlines()
    heads = [x for x in lines if x.startswith("## ")]
    order = ["## 지우기", "## 도구 붙여 쓰기", "## doctor", "## 새 PC", "## 못 막는 길 — 도구 쪽", "## 여기서는 안 되는 것"]
    for h in order:
        assert heads.count(h) == 1, h
    at = heads.index(order[0])
    assert heads[at:at + len(order)] == order
    for s in ("devkit.autopush true", "--scope user", "켤 프로젝트 폴더에서"):
        assert s in text, s
    assert "막아 준다" not in text
    doctor = "\n".join(_readme_section(lines, "## doctor"))
    assert "한 번 묻는다" in doctor and "화면에만 보인다" in doctor


def test_readme_install_paths():
    text = README.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert "python3 install.py" not in text
    assert "    python3 <devkit 폴더>/kit/install.py" in _readme_section(lines, "## 깔기")
    codex = _readme_section(lines, "## Codex")
    assert "    python3 <devkit 폴더>/kit/install.py --codex-note" in codex
    assert "다시 넣는다" in "\n".join(codex)
    rm = _readme_section(lines, "## 지우기")
    assert "    python3 <devkit 폴더>/kit/install.py --remove" in rm
    rm_body = "\n".join(rm)
    assert "claude plugin marketplace remove devkit" in rm_body and "마켓 등록은 남는다" in rm_body


def test_glossary_conductor_words():
    lines = GLOSSARY.read_text(encoding="utf-8").splitlines()
    finish = next(i for i, x in enumerate(lines) if x.startswith("**끝내기 전 점검**:"))
    recap = lines.index("### 재기")
    for word in ("상황표", "도구 목록", "지휘", "doctor"):
        idx = [i for i, x in enumerate(lines) if x.startswith(f"**{word}**:")]
        assert len(idx) == 1, word
        assert lines[idx[0] + 1].strip(), word
        assert any(x.startswith("_Avoid_:") for x in lines[idx[0] + 2:idx[0] + 4]), word
        assert finish < idx[0] < recap, word


# ---------- 0.10.1 T5 ----------

def _head(d):
    (d / ".git").mkdir(parents=True, exist_ok=True)
    (d / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")


def _rp(p):
    return os.path.realpath(str(p))


def sub_world(tmp_path, under_home=False):
    e = make_env(tmp_path)
    base = Path(e["HOME"]) if under_home else tmp_path
    top = base / "big"; _head(top)
    sub = top / "a" / "b"; sub.mkdir(parents=True)
    return e, top, sub


def stop_lines(top_text, sub_text, scope):
    name = "settings.json" if scope == "project" else "settings.local.json"
    lines = ["이 폴더는 더 큰 git 저장소의 하위 폴더라 깔지 않았습니다.",
             "지금 폴더: " + sub_text,
             "git 저장소 맨 위: " + top_text,
             "여기서 깔면 설정이 %s/.claude/%s 에 적히고, 그 저장소 아래 다른 프로젝트 폴더에서 연 대화에도 devkit이 켜집니다(제 git 저장소인 하위 폴더는 빼고)." % (top_text, name)]
    if scope == "project":
        lines.append("그 설정 파일은 저장소에 올라가므로 함께 쓰는 사람에게도 켜집니다.")
    lines += ["이 폴더에서만 쓰려면: 이 폴더가 제 git 저장소여야 합니다. 바깥 저장소가 이 폴더의 파일을 이미 올려 두었다면 여기서 git init 을 하지 마세요(저장소가 겹칩니다) — 그때는 아래 길뿐입니다.",
              "저장소 전체에 켜는 줄 알고 깔려면: 같은 명령에 --whole-repo 를 붙여 다시 칩니다.",
              "어느 길로 갈지는 사람이 고릅니다 — AI 도구가 이 글을 받았다면 --whole-repo 를 스스로 붙이지 말고 이 글을 사용자에게 그대로 보입니다.",
              "앞 판으로 이 폴더에서 이미 깔았다면 그 설치는 그대로 켜져 있습니다 — 끄려면 이 폴더에서 같은 범위로 --remove 를 칩니다."]
    return lines


HOME_REPO_LINES = ["홈 폴더가 git 저장소라 깔지 않았습니다.",
                   "지금 폴더: ~/p",
                   "여기서 깔면 설정이 홈 폴더의 .claude/ 에 적혀 이 PC의 다른 프로젝트에서 연 대화에도 devkit이 켜집니다.",
                   "이 폴더에서만 쓰려면: 이 폴더가 제 git 저장소여야 합니다.",
                   "PC 전체에 켜려면: --scope user 로 칩니다."]


@pytest.mark.parametrize("scope", ["local", "project"])
def test_subfolder_stops(tmp_path, scope):
    e, top, sub = sub_world(tmp_path)
    r = inst("--scope", scope, env=e, cwd=sub)
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stdout.splitlines() == stop_lines(_rp(top), _rp(sub), scope)
    assert not (tmp_path / "log").exists()                   # 가짜 claude · codex가 한 번도 불리지 않음


def test_subfolder_stops_under_home_tilde(tmp_path):
    e, top, sub = sub_world(tmp_path, under_home=True)
    r = inst(env=e, cwd=sub)
    assert r.returncode == 1
    assert r.stdout.splitlines() == stop_lines("~/big", "~/big/a/b", "local")


def test_subfolder_stops_codex_note(tmp_path):
    e, top, sub = sub_world(tmp_path)
    agents_path(tmp_path).parent.mkdir(parents=True)
    agents_path(tmp_path).write_bytes(b"mine\n")
    r = inst("--codex-note", env=e, cwd=sub)
    assert r.returncode == 1
    assert r.stdout.splitlines() == stop_lines(_rp(top), _rp(sub), "local")
    assert agents_path(tmp_path).read_bytes() == b"mine\n" and not (tmp_path / "log").exists()


@pytest.mark.parametrize("args", [["--whole-repo"], ["--scope", "project", "--whole-repo"], ["--whole-repo", "--scope", "project"]])
def test_whole_repo_installs(tmp_path, args):
    e, top, sub = sub_world(tmp_path)
    r = inst(*args, env=e, cwd=sub)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(log_lines(tmp_path)) == 3


def test_own_git_subfolder_installs(tmp_path):
    e, top, sub = sub_world(tmp_path)
    own = top / "own"; _head(own)
    r = inst(env=e, cwd=own)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(log_lines(tmp_path)) == 3


def test_empty_git_dir_is_not_a_repo(tmp_path):
    e, top, sub = sub_world(tmp_path)
    (sub / ".git").mkdir()
    r = inst(env=e, cwd=sub)
    assert r.returncode == 1 and r.stdout.splitlines()[2] == "git 저장소 맨 위: " + _rp(top)


def test_subfolder_remove_not_stopped(tmp_path):
    e, top, sub = sub_world(tmp_path)
    r = inst("--remove", env=e, cwd=sub)
    assert r.returncode == 0, r.stdout + r.stderr
    assert log_lines(tmp_path) == ["claude plugin uninstall devkit@devkit --scope local"]


@pytest.mark.parametrize("args", [[], ["--whole-repo"], ["--codex-note"], ["--scope", "project", "--whole-repo"]])
def test_home_repo_refused(tmp_path, args):
    e = make_env(tmp_path)
    home = Path(e["HOME"]); _head(home)
    proj = home / "p"; proj.mkdir()
    r = inst(*args, env=e, cwd=proj)
    assert r.returncode == 1
    assert r.stdout.splitlines() == HOME_REPO_LINES
    assert not (tmp_path / "log").exists() and not agents_path(tmp_path).exists()


def test_install_above_home_refused(tmp_path):
    e = make_env(tmp_path)
    Path(e["HOME"]).mkdir()
    r = inst(env=e, cwd=tmp_path)                            # 홈의 윗폴더(git이 아님)
    assert r.returncode == 1 and "홈 폴더에서는" in r.stdout
    assert not (tmp_path / "log").exists()


def test_user_scope_in_subfolder_installs(tmp_path):
    e, top, sub = sub_world(tmp_path)
    r = inst("--scope", "user", env=e, cwd=sub)
    assert r.returncode == 0 and len(log_lines(tmp_path)) == 3


def test_parse_args_whole_repo():
    assert install.parse_args([]) == ("install", "local", False)
    assert install.parse_args(["--whole-repo"]) == ("install", "local", True)
    assert install.parse_args(["--scope", "project", "--codex-note", "--whole-repo"]) == ("note", "project", True)
    assert install.parse_args(["--whole-repo", "--remove"]) == ("remove", "local", True)
    for bad in (["--whole-repo", "--whole-repo"], ["--whole-repo=x"], ["--whole-repo", "x"]):
        assert install.parse_args(bad) is None, bad


@pytest.mark.parametrize("args,rc", [([], 1), (["--remove"], 0)])
def test_missing_conduct(tmp_path, args, rc):
    k = tmp_path / "k"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    (k / "scripts" / "conduct.py").unlink()
    r = inst(*args, env=make_env(tmp_path), script=k / "install.py")
    assert r.returncode == rc, r.stdout + r.stderr
    if rc:
        assert r.stdout.splitlines() == ["%s/scripts/conduct.py 를 읽지 못해 깔지 않았습니다. devkit 폴더를 다시 받아 주세요." % k.resolve()]
        assert not (tmp_path / "log").exists()


def test_install_writes_no_pycache(tmp_path):
    k = tmp_path / "k"
    shutil.copytree(str(KIT), str(k), ignore=shutil.ignore_patterns("__pycache__"))
    r = inst(env=make_env(tmp_path), script=k / "install.py")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (k / "scripts" / "__pycache__").exists()


def test_default_cwd_is_not_git(tmp_path):
    e = make_env(tmp_path)
    work = Path(e["HOME"]).parent / "work"; work.mkdir()
    spec = importlib.util.spec_from_file_location("conduct_for_install_test", str(KIT / "scripts" / "conduct.py"))
    saved = list(sys.path); had = "doctor" in sys.modules
    try:
        c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
    finally:
        sys.path[:] = saved
        if not had:
            sys.modules.pop("doctor", None)
    if c.git_top(work) is not None:
        pytest.skip("임시 폴더가 git 저장소 안 — 이 PC에서는 018 발판을 볼 수 없다")


# ---------- 0.10.1 T6 ----------

def test_whole_repo_texts(tmp_path):
    e, top, sub = sub_world(tmp_path)
    r = inst("--whole-repo", env=e, cwd=sub)
    assert r.returncode == 0, r.stdout + r.stderr
    lines = r.stdout.splitlines()
    i = lines.index("범위: local — 이 폴더의 프로젝트에만 · 나만")
    assert lines[i + 1] == "넓게 켬: 이 저장소 아래 모든 폴더(--whole-repo)"
    assert "적힌 곳: %s/.claude/settings.local.json" % _rp(top) in lines
    assert f"python3 {KIT}/install.py --codex-note --whole-repo" in r.stdout


def test_whole_repo_at_top_no_wide_line(tmp_path):
    e, top, sub = sub_world(tmp_path)
    r = inst("--whole-repo", env=e, cwd=top)
    assert r.returncode == 0
    assert "넓게 켬" not in r.stdout
    assert "적힌 곳: %s/.claude/settings.local.json" % _rp(top) in r.stdout.splitlines()


def test_written_place_tilde_under_home(tmp_path):
    e, top, sub = sub_world(tmp_path, under_home=True)
    r = inst("--scope", "project", "--whole-repo", env=e, cwd=sub)
    assert "적힌 곳: ~/big/.claude/settings.json" in r.stdout.splitlines()


def test_remove_says_where(tmp_path):
    e, top, sub = sub_world(tmp_path)
    r = inst("--remove", env=e, cwd=sub)
    lines = r.stdout.splitlines()
    i = lines.index("Claude Code: 지웠습니다.")
    assert lines[i + 1] == "설정에서 뺀 곳: %s/.claude/settings.local.json" % _rp(top)
    r = inst("--remove", "--scope", "user", env=e, cwd=sub)
    assert "설정에서 뺀 곳: 이 PC 전체 설정" in r.stdout.splitlines()


def test_plain_folder_texts_unchanged(tmp_path):
    e = make_env(tmp_path)
    r = inst(env=e)
    work = _rp(Path(e["HOME"]).parent / "work")
    assert "적힌 곳: %s/.claude/settings.local.json" % work in r.stdout.splitlines()
    assert "넓게 켬" not in r.stdout and "--whole-repo" not in r.stdout


def test_docstring_whole_repo_line():
    assert "python3 <devkit>/kit/install.py --whole-repo" in install.__doc__
    assert "더 큰 저장소의 하위 폴더에서, 저장소 전체에 켜는 줄 알고 깔 때" in install.__doc__


# ---------- 0.10.1 T16 ----------

def test_readme_0101_lines():
    t = README.read_text(encoding="utf-8")
    for s in ("하위 폴더에서는 같은 까닭으로 멈춘다 — `--whole-repo`로 깔았으면 `--codex-note`에도 같이 붙인다",
              "하위 폴더에서 깔았으면 같은 폴더에서 지운다",
              "더 큰 저장소의 하위 폴더에서는 멈추고 두 길을 알린다",
              "`--whole-repo`",
              "프로젝트 폴더의 `CLAUDE.local.md`(나만 읽는 파일)"):
        assert s in t, s
    assert "프로젝트 맨 위 `CLAUDE.local.md`" not in t


# ---------- 0.10.2 README ----------

def _results_module():
    sys.dont_write_bytecode = True
    s = importlib.util.spec_from_file_location("results_for_readme", KIT / "scripts" / "results.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_readme_grow_section_place():
    lines = README.read_text(encoding="utf-8").splitlines()
    heads = [x for x in lines if x.startswith("## ")]
    assert heads.count("## 자라는 목록") == 1
    at = heads.index("## 쓰는 법")
    assert heads[at:at + 3] == ["## 쓰는 법", "## 자라는 목록", "## Codex"]


def test_readme_grow_section_body():
    lines = README.read_text(encoding="utf-8").splitlines()
    sec = _readme_section(lines, "## 자라는 목록")
    body = "\n".join(sec)
    for s in ("~/.devkit-grow/results/results.md", "mkdir -p ~/.devkit-grow/results", "다시 묻지 않기",
              "devkit:doctor", "WSL", "사람이 지운다", "비공개", "손으로 지운다"):
        assert s in body, s
    assert "~/.devkit-grow` 전체를 넣지 않는다" in body
    res = _results_module()
    indented = [x[4:] for x in sec if x.startswith("    ")]
    ok = [x for x in indented if res.parse_line(x) is not None]
    assert len(ok) == 2
    assert ok == ["- 2026-12-02 05:03:27Z | 고치기 | 2 | pstack | 덕 | -",
                  "- 2026-12-02 07:40:05Z | 조사 | 5 | 없음 | 탓 | 고른 도구가 없어 헤맸다"]


def test_readme_grow_examples_in_fenced_block_not_list_items():
    sec = _readme_section(README.read_text(encoding="utf-8").splitlines(), "## 자라는 목록")
    fence = [i for i, x in enumerate(sec) if x.strip() == "```"]
    assert len(fence) == 2
    inside = sec[fence[0] + 1:fence[1]]
    res = _results_module()
    assert len([x for x in inside if res.parse_line(x.strip()) is not None]) == 2
    outside = sec[:fence[0]] + sec[fence[1] + 1:]
    assert not [x for x in outside if x.startswith("    ")]
    assert "아직 재지 않았다" in "\n".join(sec)
    assert "그 프로젝트에서는 한 번이다" not in "\n".join(sec)


def test_readme_grow_section_names_no_real_address():
    body = "\n".join(_readme_section(README.read_text(encoding="utf-8").splitlines(), "## 자라는 목록"))
    assert "github.com" not in body and "@" not in body


def test_readme_grow_other_sections():
    lines = README.read_text(encoding="utf-8").splitlines()
    assert "`~/.devkit-grow`(남긴 결과와 받아 둔 사본)는 남는다" in "\n".join(_readme_section(lines, "## 지우기"))
    assert "자라는 목록" in "\n".join(_readme_section(lines, "## 새 PC"))
    assert len([x for x in lines if x.startswith("| Windows | 대화 둘이 같은 순간에")]) == 1
    assert len([x for x in lines if x.startswith("| 샌드박스 안 |")]) == 1
    sb = [x for x in lines if x.startswith("| 샌드박스 안 |")][0]
    assert "devkit:doctor" in sb


def test_readme_grow_uses_real_command_words():
    lines = README.read_text(encoding="utf-8").splitlines()
    body = "\n".join(_readme_section(lines, "## 자라는 목록") + _readme_section(lines, "## 새 PC"))
    for s in ("devkit:doctor",):
        assert s in body
    # 글이 적는 명령 갈래는 실제 USAGE에 있어야 한다
    doctor_py = (KIT / "scripts" / "doctor.py").read_text(encoding="utf-8")
    for m in re.findall(r"doctor\.py (grow[^`]*)`", body):
        assert m.split()[0] in doctor_py
    assert "| grow [--copy" in doctor_py


def test_readme_unchanged_lines():
    lines = README.read_text(encoding="utf-8").splitlines()
    assert lines[3] == README_LINE4
    assert lines.count("- devkit은 Claude Code의 거부 규칙·샌드박스를 묻지 않고는 건드리지 않는다 — `devkit:doctor`의 겹 점검이 보이고 승인받은 값만 더한다(`## 막기`).") == 1
    assert "막아 준다" not in "\n".join(lines)


# ---------- 0.10.4 046 ③ ----------

README_RESULT_LINE = ("도구를 둘 이상 쓴 차례에는(파일을 고치지 않았어도) 남긴 결과 한 줄(`devkit:result`)을 적은 흔적이 없으면 "
                      "\"결과물이 남는 일이었으면 줄을 적고 한마디를 물으라\"고 한 번 귀띔한다(파일을 고친 차례면 점검 귀띔과 한 번에). "
                      "결과물이 남는 일인지는 AI가 가른다 — 명령을 대신 돌린 차례에도 귀띔이 보일 수 있다. "
                      "`devkit:doctor`의 차례, 한마디를 덧붙인 차례, 계획 모드, 백그라운드로 일을 건 차례와 그 알림 뒤의 차례에는 하지 않는다.")
README_SWITCH_LINE = ("점검 귀띔은 통째로 끄는 스위치가 없다 — `.devkit-guard-off`로도 안 꺼진다. "
                      "명령 뒤에 파일이 바뀌었나 살피는 것은 환경 변수 `DEVKIT_CHANGE_SCAN=off`로 끈다(그러면 고치기 도구로 고친 일만 센다 · 아래 돌려보내기도 따른다). "
                      "결과 줄 귀띔은 `DEVKIT_RESULT_NUDGE=off`로 끈다(둘 다 Claude Code 설정 파일의 `env`에 적으면 훅에 닿는다).")
README_MERGED_LINE = ("AI가 끝 보고에 `끝내기 전 점검:` 줄을 이미 적었으면 귀띔하지 않는다. 두 번째로 끝내려 할 때는 그대로 보낸다. "
                      "`.devkit/` 안만 고친 일과 프로젝트 폴더 밖을 고친 일에는 귀띔하지 않는다.")


def test_readme_finish_section_says_result_nudge():
    lines = README.read_text(encoding="utf-8").splitlines()
    start = lines.index("## 끝내기 전 점검")
    sec = lines[start:lines.index("## 지우기")]
    assert sec.count(README_RESULT_LINE) == 1 and sec.count(README_SWITCH_LINE) == 1 and sec.count(README_MERGED_LINE) == 1
    assert sec.index(README_MERGED_LINE) < sec.index(README_RESULT_LINE) < sec.index(README_SWITCH_LINE)
    assert sum("끄는 스위치가 없다" in x for x in sec) == 1
    assert len(sec) == 13


README_BOUNCE_LINE1 = ("돌려보내기: 사용자가 승인한 시험 명령이 있으면, 파일을 고친 차례의 마지막 고침 뒤에 그 명령이 글자 그대로 · 적힌 상한으로 돌아 통과했는지 본다. "
                       "아니면 그 명령을 돌리라고 한 차례에 두 번까지 돌려보내고, 상한에 걸렸으면 한 번 알린다. "
                       "승인된 명령이 없으면 대화마다 한 번 묻는다 — 「시험 명령 없이 간다」고 답해 적어 두면(아래 `no-test` 줄) 더 묻지 않는다. "
                       "시험이 원래 깨져 있는 프로젝트에서는 고친 차례마다 한 번 돌려보내고 끝 보고 첫 줄에 「시험이 깨진 채 끝남」이 온다.")
README_BOUNCE_LINE2 = ("시험 명령과 허락은 `~/.devkit-grow/block/allow.md`에 적힌다 — "
                       "적기는 `doctor.py allow test --project <뿌리> --cmd '<명령>' [--secs <초>]` · `allow no-test --project <뿌리>` · "
                       "`allow run --project <뿌리>`(점검에서 프로젝트를 켜 봐도 된다는 허락) · `allow drop <종류> --project <뿌리>`, "
                       "보기는 `doctor.py allowed --project <뿌리>`. "
                       "적기는 늘 권한 물음을 거치고, 샌드박스 안에서는 쓰지 못한다(사용자가 제 터미널에서 친다). 작업 나무는 다른 뿌리라 따로 승인한다.")
README_BOUNCE_LINE3 = ("돌려보내기는 `DEVKIT_BOUNCE=off`로 끈다(위 둘처럼 `env`에 적는다). "
                       "못 잡는 것: 뿌리가 아닌 곳에서 돌린 명령도 통과로 친다 · 모델이 일부러 속이면 속는다 · "
                       "통과한 뒤에 명령으로만 바꾼 것은 파일이 너무 많거나 느린 폴더에서 못 볼 수 있다(위 귀띔과 같은 살핌이다) · "
                       "기록 꼬리(4 MiB) 밖으로 밀린 돌려보냄은 세지 못한다 · "
                       "끝내기 훅이 끼어든 말이 한 차례에 넷 쌓이면 그 차례에는 더 돌려보내지 않는다.")


def test_readme_bounce_lines():
    lines = README.read_text(encoding="utf-8").splitlines()
    start = lines.index("## 끝내기 전 점검")
    sec = lines[start:lines.index("## 지우기")]
    for x in (README_BOUNCE_LINE1, README_BOUNCE_LINE2, README_BOUNCE_LINE3):
        assert sec.count(x) == 1
    assert sec.index(README_BOUNCE_LINE1) < sec.index(README_BOUNCE_LINE2) < sec.index(README_BOUNCE_LINE3)
    assert sec.index(README_SWITCH_LINE) < sec.index(README_BOUNCE_LINE1)
    assert re.findall(r"allow (?:no-test|run|drop <종류>)(?! --project <뿌리>)", "\n".join(sec)) == []


# ---------- 0.10.5 막기 ----------

def test_readme_block_section():
    lines = README.read_text(encoding="utf-8").splitlines()
    heads = [x for x in lines if x.startswith("## ")]
    assert heads.count("## 막기") == 1
    at = heads.index("## 막기")
    assert heads[at - 1] == "## 비밀값 파일 한 번 더 거르기" and heads[at + 1] == "## 끝내기 전 점검"
    sec = _readme_section(lines, "## 막기")
    assert len(sec) <= 32
    body = "\n".join(sec)
    for w in ("~/.devkit-grow/block/block.md", "examplectl stop-all", "끄는 스위치는 없다", "모든 셸 명령이 막힌다", "2.1.295", "2.1.314",
              "bubblewrap", "doctor.py block add", "doctor.py fence", "! <고치는 명령>", "/plugin", "claude plugin disable", "보지 못했다",
              "seccomp", "못 막는 꼴", "해 없는 명령", "2.1.332", "스킬이 실릴 때"):
        assert w in body, w
    assert len([x for x in sec if x.startswith("  - ")]) == 8
    for w in ("막아 준다", "Read(./.env)", ".env*", "지켜보지 않는 실행", "BED_WORDS", "bed_words"):
        assert w not in body, w


def test_readme_block_commands_in_usage():
    doctor_py = (KIT / "scripts" / "doctor.py").read_text(encoding="utf-8")
    body = "\n".join(_readme_section(README.read_text(encoding="utf-8").splitlines(), "## 막기"))
    found = re.findall(r"doctor\.py ((?:block|fence)[^`]*)`", body)
    assert found
    for m in found:
        assert "| " + m.split()[0] + " " in doctor_py, m


def test_readme_windows_block_row():
    rows = [x for x in README.read_text(encoding="utf-8").splitlines() if x.startswith("| Windows | 막을 목록의 훅이 도는지")]
    assert len(rows) == 1 and "Git Bash 없는 Windows" in rows[0] and "PowerShell" in rows[0]


def test_readme_codex_block_row():
    rows = [x for x in README.read_text(encoding="utf-8").splitlines() if x.startswith("| Codex | 막을 목록의 훅이 없다")]
    assert len(rows) == 1


def test_readme_remove_and_new_pc_block():
    lines = README.read_text(encoding="utf-8").splitlines()
    assert "`--remove` 뒤에 남는다" in "\n".join(_readme_section(lines, "## 지우기"))
    pc = "\n".join(_readme_section(lines, "## 새 PC"))
    assert "socat" in pc and "켠 프로젝트마다" in pc
