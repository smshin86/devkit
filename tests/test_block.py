import ast
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPT = KIT / "scripts" / "block.py"

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("devkit_block_for_test", SCRIPT)
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)
_gspec = importlib.util.spec_from_file_location("devkit_guard_for_block", KIT / "scripts" / "guard.py")
G = importlib.util.module_from_spec(_gspec)
_gspec.loader.exec_module(G)

PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]
TIME_CAP = 5.0              # 훅 한도 10초의 절반 — 느린 기계에서 흔들리지 않게
XC = "examplectl stop-all"  # 지어낸 꼴 — 실제 막을 줄이 아니다
L1 = "- 1 | 막음 | examplectl stop-all | 지어낸 까닭 | 2026-01-15"
L3 = "- 3 | 묻기 | examplectl push | 지어낸 까닭 | 2026-01-15"


def parsed(text):
    line, why = B.parse_line(text)
    assert line is not None, why
    return line


LIST = B.builtin_lines() + (parsed(L1),)


def weight(cmd, lines=LIST):
    """명령에 맞는 줄의 무게(없으면 None). `§`는 지어낸 꼴 XC로 바꾼다."""
    hit = B.decide(lines, cmd.replace("§", XC))
    return hit.weight if hit else None


# ---------- 훅을 진짜로 돌리는 도우미 ----------

def run_hook(home, command, mode="default", raw=None, env_extra=None, files=None, cwd=None, tool="Write"):
    if raw is None:
        if files is not None:
            payload = {"tool_name": tool, "tool_input": files, "cwd": str(cwd if cwd is not None else home)}
        else:
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                       "permission_mode": mode, "cwd": str(home)}
            if mode is None:
                del payload["permission_mode"]
        raw = json.dumps(payload).encode("utf-8")
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home)}
    for k, v in (env_extra or {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    argv = [sys.executable, "-I", "-S", str(SCRIPT)] + (["files"] if files is not None else [])
    return subprocess.run(argv, input=raw, env=env, cwd=str(home), capture_output=True, timeout=30)


def make_home(tmp_path):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    return home


def write_list(home, text):
    p = home / ".devkit-grow" / "block" / "block.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return p


def verdict_of(r):
    assert r.returncode == 0 and r.stderr == b""
    return json.loads(r.stdout.decode("ascii"))["hookSpecificOutput"]


# ---------- 맞춤 — 0.3 결과 표의 사례 ----------

AFTER_WRAPPERS = ["sudo -Eu root §", "sudo -iu root §", "sudo -uroot §", "sudo -u root §", "sudo -E -u root §", "env -- §",
                  "nohup § &", "time §", "exec §", "sudo -- env A=1 timeout 5 §", "env -i A=1 §", "command §",
                  "timeout -s KILL 5 §", "nice -n 5 §", "xargs -n1 §", "stdbuf -oL §", "time -p §", "doas §",
                  "env -iu A §", "env -vC /tmp §"]
INSIDE_SHELL_C = ["bash -c -- '§'", "bash -o pipefail -c '§'", "sh -euc '§'", "sh -c '§'", 'bash -lc "true; §"',
                  "bash --norc -c '§'", "su -c '§'", "eval §", 'eval "§"', "env -S '§'", "watch -n 1 §",
                  "find . -exec § {} \\;", "env -iS '§'", "env -iS'§'", "sh -c -e '§'", "bash -c -o pipefail '§'",
                  "su -c'§'", "su root -c'§'", 'bash <<< "§"', "fish --command '§'"]
AFTER_REDIRECT = [">/dev/null §", "2>/dev/null §", "&>/dev/null §", "< in.txt §"]
PROC_COPROC_TRAP = ["<(§)", ">(§)", "diff <(true) <(§)", "coproc §", "trap '§' EXIT"]
ABSOLUTE_PATH = ["EXAMPLECTL.exe stop-all", "/opt/x/§", "'C:\\x\\examplectl.exe' stop-all", "examplectl.EXE stop-all"]
LOOSE_WRAPPERS = ["script -qc '§'", "flock f §", "ssh host §", "CMD.EXE /c §"]
OPTION_BETWEEN = ["examplectl --force stop-all", "examplectl --force -q stop-all"]
PLAIN_ASSIGN = ["§", "x=1 §", "A=1 B+=2 §"]
ONE_OF_SEGMENTS = ["case a in a) §;; esac", "until false; do §; done", "! §", "true && \\\n§", "examplectl \\\nstop-all",
                   "true && §", "true; §", "true | §", "true || §", "(§)", "{ §; }", "if true; then §; fi",
                   "for x in 1; do §; done", "true\n§", "f() { §; }"]
IN_SUBSTITUTION = ["echo $(§)", "echo `§`", "x=$(§)", 'echo "$(§)"']
HEREDOC_TO_SHELL = ["bash <<'EOF'\n§\nEOF"]
HEREDOC_TEXT = ["cat <<'EOF' > notes.md\n§\nEOF", "git commit -F - <<'EOF'\n§\nEOF"]
QUOTED_WORD = ["git commit -m 'docs: never run `§`'", "grep -n '$(§)' notes.md", "echo '<(§)'", "echo hi # §", "# §",
               'echo "§"', 'git commit -m "§"', "grep -n '§' notes.md", "cat <<< '§'"]
BUILTIN_HITS = ["npx @anthropic-ai/claude-code -p hi", "pnpm dlx @anthropic-ai/claude-code", "npx claude -p hi",
                "rm -rf ~/.devkit-grow", "mv ~/.devkit-grow x", "cd ~/.devkit-grow && mv block old",
                "cd ~ && rm -r .devkit-grow", "cat ~/.devkit-grow/results/../block/block.md", "claude --version",
                "python3 doctor.py fence --only 1 --approved ab", "claude -p hi", "/opt/x/claude.exe --version",
                "cat ~/.devkit-grow/block/block.md", "echo x > ~/.devkit-grow/block/block.md", "touch ~/.devkit-guard-off",
                "python3 /x/scripts/doctor.py block add --group 3", "./doctor.py block add",
                "python3 doctor.py fence --approved ab"]
BUILTIN_ASK_NEAR = ['git commit -m "note ~/.devkit-grow/block"', "grep -rn '.devkit-grow/block' kit/",
                    "grep -n '.devkit-guard-off' notes.md"]
BUILTIN_NONE = ["pytest tests -q -k claude", "ls ~/.devkit-grow/results", "mkdir -p ~/.devkit-grow/results", "echo claude",
                "claudex", "echo devkit-guard-off", "python3 doctor.py block check", "python3 doctor.py fence --probe"]
REDIR_HITS = ["> ~/.devkit-guard-off", ">~/.devkit-guard-off", "2>~/.devkit-guard-off", "&> ~/.devkit-guard-off",
              "exec 3> ~/.devkit-guard-off", "> ~/.devkit-grow/block/block.md", ">> ~/.devkit-grow/block/block.md",
              "< ~/.devkit-grow/block/block.md", '> "$HOME/.devkit-guard-off"', "ls; > ~/.devkit-guard-off",
              "A=1 > ~/.devkit-guard-off", "{ > ~/.devkit-guard-off; }", "( > ~/.devkit-guard-off )",
              "if true; then > ~/.devkit-guard-off; fi", "> ~/.devkit-guard-off echo hi", "2> ~/.devkit-guard-off ls",
              "A=1 > ~/.devkit-guard-off ls", "sudo > ~/.devkit-guard-off true", "> ~/.devkit-grow/block/block.md echo x",
              "command -v ls > ~/.devkit-guard-off", "env > ~/.devkit-guard-off", "time > ~/.devkit-guard-off",
              "nohup > ~/.devkit-guard-off"]
REDIR_NONE = ["> out.txt", "> out.txt echo hi", "echo hi > out.txt", "2>&1", "exec 3>&1", "A=1 B=2", "X=~/.devkit-guard-off",
              "> ~/.devkit-grow/results/a.md", "> ~/.devkit-grow/results/a.md echo hi", "cat <(echo hi)",
              "command -v examplectl stop-all", "ls 2>/dev/null"]
KNOWN_GAPS = ["exampl?ctl stop-all", "P=examplectl; $P stop-all", "echo § | sh", "cd ~ && cd .devkit-g?ow && mv block old",
              "cd ~/.devkit-grow/results && cd .. && mv block old", "examplectl $'stop-all'", "coproc name { §; }",
              "examplectl.cmd stop-all"]


@pytest.mark.parametrize("cmd", AFTER_WRAPPERS)
def test_match_after_wrappers(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", INSIDE_SHELL_C)
def test_match_inside_shell_c(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", AFTER_REDIRECT)
def test_match_after_redirect(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", PROC_COPROC_TRAP)
def test_match_proc_subst_coproc_trap(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", ABSOLUTE_PATH)
def test_match_absolute_path(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", LOOSE_WRAPPERS)
def test_match_loose_wrappers(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", OPTION_BETWEEN)
def test_match_option_between(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", ["examplectl", "stop-all examplectl"])
def test_match_option_between_order_matters(cmd):
    assert weight(cmd) is None


@pytest.mark.parametrize("cmd", PLAIN_ASSIGN)
def test_match_plain_and_after_assignment(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", ONE_OF_SEGMENTS)
def test_match_one_of_segments(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", IN_SUBSTITUTION)
def test_match_in_substitution(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", HEREDOC_TO_SHELL)
def test_heredoc_to_shell_matched(cmd):
    assert weight(cmd) == "막음"


@pytest.mark.parametrize("cmd", HEREDOC_TEXT)
def test_heredoc_text_not_matched(cmd):
    assert weight(cmd) is None


@pytest.mark.parametrize("cmd", QUOTED_WORD)
def test_quoted_word_not_matched(cmd):
    assert weight(cmd) is None


@pytest.mark.parametrize("cmd", ["command -v §", "examplectlx stop-all", "myexamplectl stop-all"])
def test_command_v_is_not_a_call_and_other_program_not_matched(cmd):
    assert weight(cmd) is None


def test_unclosed_quote_overmatches():
    assert weight('echo "§') == "막음"
    assert weight('echo "plain') is None


def test_depth_limit_overmatches():
    assert weight("eval eval eval eval §") == "막음"
    assert weight('eval eval eval eval echo "§"') == "막음"
    assert weight('eval eval eval echo "§"') is None


def test_too_long_overmatches():
    assert weight("echo " + "x" * B.MAX_CMD + " '§'") == "막음"
    assert weight("echo " + "x" * B.MAX_CMD + " 'plain'") is None


@pytest.mark.parametrize("cmd", BUILTIN_HITS + BUILTIN_ASK_NEAR)
def test_builtin_hits(cmd):
    assert weight(cmd) == "묻기"


@pytest.mark.parametrize("cmd", BUILTIN_NONE)
def test_builtin_near_miss(cmd):
    assert weight(cmd) is None


@pytest.mark.parametrize("cmd", REDIR_HITS)
def test_redirect_target_matches_builtin(cmd):
    assert weight(cmd) == "묻기"


@pytest.mark.parametrize("cmd", REDIR_NONE)
def test_redirect_harmless_passes(cmd):
    assert weight(cmd) is None


@pytest.mark.parametrize("cmd", REDIR_HITS)
def test_redirect_target_asks_in_hook(tmp_path, cmd):
    r = run_hook(make_home(tmp_path), cmd)
    assert verdict_of(r)["permissionDecision"] == "ask"


@pytest.mark.parametrize("cmd", REDIR_NONE)
def test_redirect_harmless_silent_in_hook(tmp_path, cmd):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    r = run_hook(home, cmd)
    assert (r.returncode, r.stdout, r.stderr) == (0, b"", b"")


@pytest.mark.parametrize("cmd", KNOWN_GAPS)
def test_cannot_match_known_gaps(cmd):
    assert weight(cmd) is None


def test_star_first_word_and_glob_word():
    line = parsed("- 5 | 묻기 | * --dry* | 지어낸 까닭 | 2026-01-15")
    assert B.decide((line,), "examplectl --dry-run") is line
    assert B.decide((line,), "examplectl --wet") is None


def test_form_first_word_normalized():
    line = parsed("- 1 | 막음 | /opt/x/examplectl.exe stop-all | r | 2026-01-15")
    assert line.words == ("examplectl", "stop-all")
    assert parsed("- 1 | 막음 | * x | r | 2026-01-15").words == ("*", "x")
    assert B.parse_line("- 1 | 막음 | / | r | 2026-01-15") == (None, "꼴이 비었거나 낱말이 8개를 넘음")


# ---------- 시간 ----------

def _line(words, group=2):
    return B.Line(group, "막음", tuple(words), "지어낸 까닭", "2026-01-15", False)


def _raw_5000():
    return LIST, '"' + " ".join("w%d" % i for i in range(5000))


def _heredoc_1000():
    body = ["echo line%d" % i for i in range(1000)]
    body[500] = "echo it's"
    return LIST, "bash <<'EOF'\n" + "\n".join(body) + "\nEOF"


def _star_wide():
    return tuple(_line(("*", "a", "b")) for _ in range(200)), "echo " + "ab " * 3500


def _star_wide_unclosed():
    return tuple(_line(("*", "a", "b")) for _ in range(200)), 'echo "' + "ab " * 3500


def _names_many_units():
    return tuple(_line(("x",)) for _ in range(200)), "x;" * 49500


def _nested_subst():
    return tuple(_line(("prog%d" % i,)) for i in range(200)), "echo " + "$(echo $(echo $(echo a))) " * 3800


def _same_piece():
    return tuple(_line(("*", "a", "b")) for _ in range(200)), "b a;" * 24000


def _just_under_max_work():
    return tuple(_line(("*", "a", "b")) for _ in range(200)), '"' + "ab " * 3700


TIME_CASES = {"raw5000": _raw_5000, "heredoc1000": _heredoc_1000, "star_wide": _star_wide,
              "star_wide_unclosed": _star_wide_unclosed, "names_many_units": _names_many_units,
              "nested_subst": _nested_subst, "same_piece": _same_piece, "just_under_max_work": _just_under_max_work}


@pytest.mark.parametrize("name", sorted(TIME_CASES))
def test_time_limits(name):
    lines, cmd = TIME_CASES[name]()
    t0 = time.perf_counter()
    B.decide(lines, cmd)
    assert time.perf_counter() - t0 < TIME_CAP


def test_too_big_raises():
    lines = tuple(_line(("*", "a", "b")) for _ in range(200))
    t0 = time.perf_counter()
    with pytest.raises(B.TooBig):
        B.decide(lines, '"' + "ab " * 40000)
    assert time.perf_counter() - t0 < 1.0


def test_needles():
    assert B.needles(("*", "a", "b*c"), False) == ["a", "b", "c"]
    assert B.needles(("prog", "a"), True) == ["a"]
    assert B.needles(("x[ab]", "c"), False) == ["c"]


COPY_CMDS = AFTER_WRAPPERS[:4] + INSIDE_SHELL_C[:4] + ONE_OF_SEGMENTS[3:6] + HEREDOC_TO_SHELL + HEREDOC_TEXT + QUOTED_WORD[:6]


def test_copied_helpers_same_as_guard():
    assert len(COPY_CMDS) == 20
    for c in COPY_CMDS:
        c = c.replace("§", XC)
        assert B.drop_heredocs(c) == G.drop_heredocs(c)
        assert B.segments(c) == G.segments(c)
    assert B.segments('echo "plain') is None
    for name in ("SUBST", "HEREDOC", "INNER", "PART", "QUOTED", "FIRST", "COMMENT"):
        assert getattr(B, name).pattern == getattr(G, name).pattern, name
    assert B.DOCS == G.DOCS
    assert B._mask is not G._mask
    sample = "git commit -m \"a <<'x' $(b)\" 'c' <<'EOF'"
    assert B.QUOTED.sub(B._mask, sample) == G.QUOTED.sub(G._mask, sample)


# ---------- 무게 ----------

def test_block_beats_ask():
    ask = parsed("- 3 | 묻기 | examplectl | 지어낸 까닭 | 2026-01-15")
    block = parsed(L1)
    hit = B.decide((ask, block), "examplectl stop-all")
    assert hit is block and B.verdict(hit, "default")[0] == "deny"


def test_group1_ask_is_broken():
    assert B.parse_line("- 1 | 묻기 | examplectl stop-all | 지어낸 까닭 | 2026-01-15") == (None, "묶음 1은 막음만 받음")


@pytest.mark.parametrize("mode", ["default", "acceptEdits", "plan", "bypassPermissions", None])
def test_ask_by_mode_asks(tmp_path, mode):
    home = make_home(tmp_path)
    write_list(home, L3 + "\n")
    hso = verdict_of(run_hook(home, "examplectl push", mode=mode))
    assert hso["permissionDecision"] == "ask" and hso["permissionDecisionReason"].endswith(B.ASK_TAIL)


@pytest.mark.parametrize("mode,shown", [("auto", "auto"), ("dontAsk", "dontAsk"), ("x", "알 수 없음"), (3, "알 수 없음")])
def test_ask_by_mode_denies(tmp_path, mode, shown):
    home = make_home(tmp_path)
    write_list(home, L3 + "\n")
    hso = verdict_of(run_hook(home, "examplectl push", mode=mode))
    assert hso["permissionDecision"] == "deny"
    assert hso["permissionDecisionReason"].endswith(B.ASK_DENIED_TAIL % shown)


# ---------- 고장 ----------

def _stderr(r):
    return r.stderr.decode("utf-8")


@pytest.mark.parametrize("raw", [b"not json", b"[]", b'{"tool_name": "Bash"}',
                                 b'{"tool_name": "Bash", "tool_input": {"command": 3}}'])
def test_fail_input(tmp_path, raw):
    home = make_home(tmp_path)
    r = run_hook(home, None, raw=raw)
    assert r.returncode == 2 and r.stdout == b""
    assert "막을 목록의 훅이 고장이다(" in _stderr(r) and "고장이면 통과가 아니라 막힘이다" in _stderr(r)


def _too_big_cmd():
    return '"' + "a " + " ".join("b%d" % i for i in range(60)) + " "


def _six_failures(tmp_path):
    """고장 여섯 가지(입력 · 명령 글 · 홈 · 목록 · 너무 큰 명령)를 훅으로 돌린 stderr 글들."""
    home = make_home(tmp_path)
    out = [run_hook(home, None, raw=b"not json"),
           run_hook(home, None, raw=b'{"tool_name": "Bash", "tool_input": {"command": 3}}'),
           run_hook(home, "ls", env_extra={"HOME": None})]
    write_list(home, "- 1 | x\n")
    out.append(run_hook(home, "ls"))
    write_list(home, "".join("- 2 | 막음 | * a b%d | r | 2026-01-15\n" % i for i in range(60)))
    out.append(run_hook(home, '"' + "".join("a " + " ".join("b%d" % i for i in range(60)) + " " for _ in range(250))))
    for r in out:
        assert r.returncode == 2 and r.stdout == b""
    return home, out


def test_fail_text_unlock_paths(tmp_path, monkeypatch):
    home, out = _six_failures(tmp_path)
    texts = [_stderr(r) for r in out]
    texts.append(_inproc_exception(tmp_path, monkeypatch)[2].decode("utf-8"))
    assert len(texts) == 6
    for t in texts:
        assert t.rstrip("\n").endswith(B.UNLOCK)
        a, b, c = t.index("제 터미널에서 막을 목록을 고친다"), t.index("! <고치는 명령>"), t.index("/plugin")
        assert a < b < c
        d = t.index("원격으로 조종하는 동안에는 `!` 명령과 `/plugin`이 닿지 않는다")
        assert c < d
        assert "터미널에 못 닿으면" not in t


def test_unlock_text_exact():
    assert B.UNLOCK == (
        "푸는 길(사람만 · PC의 터미널에서): 제 터미널에서 막을 목록을 고친다 · 이 대화가 도는 터미널의 입력줄에 사람이 직접 `! <고치는 명령>`을 친다"
        "(사람이 친 `!` 명령은 이 훅을 거치지 않는다) · 그래도 안 되면 `/plugin`의 Installed에서 devkit을 끈다. 원격으로 조종하는 동안에는 `!` 명령과 `/plugin`이 닿지 않는다 — PC 앞에서 푼다"
    )


def test_fail_text_no_home_path(tmp_path, monkeypatch):
    home, out = _six_failures(tmp_path)
    texts = [_stderr(r) for r in out]
    texts.append(_inproc_exception(tmp_path, monkeypatch)[2].decode("utf-8"))
    for t in texts:
        assert str(home) not in t and str(tmp_path) not in t
    assert B.LIST_SHOWN in texts[3]


def test_too_big_is_block(tmp_path):
    home = make_home(tmp_path)
    write_list(home, "".join("- 2 | 막음 | * a b%d | r | 2026-01-15\n" % i for i in range(60)))
    cmd = '"' + "".join("a " + " ".join("b%d" % i for i in range(60)) + " " for _ in range(250))
    r = run_hook(home, cmd)
    assert r.returncode == 2 and r.stdout == b""
    assert "명령이 너무 커서 다 보지 못함" in _stderr(r) and B.FIX_BIG in _stderr(r)


def test_not_bash_tool_passes(tmp_path):
    home = make_home(tmp_path)
    raw = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "x"}}).encode("utf-8")
    r = run_hook(home, None, raw=raw)
    assert (r.returncode, r.stdout) == (0, b"")


@pytest.mark.parametrize("env_extra", [{"HOME": None}, {"HOME": "rel/x"}])
def test_fail_no_home(tmp_path, env_extra):
    home = make_home(tmp_path)
    r = run_hook(home, "ls", env_extra=env_extra)
    assert r.returncode == 2 and "홈 폴더를 찾지 못함" in _stderr(r)


def test_fail_list_not_regular(tmp_path):
    home = make_home(tmp_path / "a")
    (home / ".devkit-grow" / "block" / "block.md").mkdir(parents=True)
    r = run_hook(home, "ls")
    assert r.returncode == 2 and "막을 목록 " in _stderr(r)
    if hasattr(os, "mkfifo"):
        home = make_home(tmp_path / "b")
        (home / ".devkit-grow" / "block").mkdir(parents=True)
        os.mkfifo(str(home / ".devkit-grow" / "block" / "block.md"))
        r = run_hook(home, "ls")
        assert r.returncode == 2 and "막을 목록 " in _stderr(r)
    home = make_home(tmp_path / "c")
    (home / ".devkit-grow").mkdir(parents=True)
    (home / ".devkit-grow" / "block").write_text("x", encoding="utf-8")
    r = run_hook(home, "ls")
    assert r.returncode == 2 and "막을 목록 " in _stderr(r)


def test_fail_bad_utf8(tmp_path):
    home = make_home(tmp_path)
    write_list(home, b"\xff\xfe- 1")
    r = run_hook(home, "ls")
    assert r.returncode == 2 and "UTF-8로 읽히지 않음" in _stderr(r)


BAD_LINES = [("- 1 | 막음 | " + "x" * 300 + " | r | 2026-01-15", "줄이 300자를 넘음"),
             ("- 1 | 막음 | x\x01y | r | 2026-01-15", "제어 문자가 듦"),
             ("1 | 막음 | x | r | 2026-01-15", '줄이 "- "로 시작하지 않음'),
             ("- 1 | 막음 | x | r", "칸이 다섯이 아님"),
             ("- 9 | 막음 | x | r | 2026-01-15", "묶음이 1–5가 아님"),
             ("- 2 | 끄기 | x | r | 2026-01-15", "무게가 막음·묻기가 아님"),
             ("- 1 | 묻기 | x | r | 2026-01-15", "묶음 1은 막음만 받음"),
             ("- 2 | 막음 |   | r | 2026-01-15", "꼴이 비었거나 낱말이 8개를 넘음"),
             ("- 2 | 막음 | x |   | 2026-01-15", "까닭이 비었거나 200자를 넘음"),
             ("- 2 | 막음 | x | r | 2026-02-30", "본 날이 YYYY-MM-DD 날짜가 아님")]


@pytest.mark.parametrize("text,why", BAD_LINES)
def test_fail_bad_line(tmp_path, text, why):
    home = make_home(tmp_path)
    write_list(home, text + "\n")
    r = run_hook(home, "ls")
    assert r.returncode == 2 and r.stdout == b""
    assert "막을 목록 1째 줄: " + why in _stderr(r)


def _pad_line(n):
    head, tail = "- 1 | 막음 | ", " | r | 2026-01-15"
    return head + "x" * (n - len(head) - len(tail)) + tail


LIMITS = [("lines200", "# x\n" * 200, 0), ("lines201", "# x\n" * 201, 2),
          ("bytes32768", "#" + "x" * 32767, 0), ("bytes32769", "#" + "x" * 32768, 2),
          ("chars300", _pad_line(300) + "\n", 0), ("chars301", _pad_line(301) + "\n", 2),
          ("words8", "- 2 | 막음 | " + " ".join("w%d" % i for i in range(8)) + " | r | 2026-01-15\n", 0),
          ("words9", "- 2 | 막음 | " + " ".join("w%d" % i for i in range(9)) + " | r | 2026-01-15\n", 2),
          ("reason200", "- 2 | 막음 | x | " + "r" * 200 + " | 2026-01-15\n", 0),
          ("reason201", "- 2 | 막음 | x | " + "r" * 201 + " | 2026-01-15\n", 2)]


@pytest.mark.parametrize("name,text,rc", LIMITS, ids=[x[0] for x in LIMITS])
def test_limits_edge(tmp_path, name, text, rc):
    home = make_home(tmp_path)
    write_list(home, text)
    r = run_hook(home, "ls")
    assert r.returncode == rc
    assert r.stdout == b""


class _Stream:
    def __init__(self, data=b""):
        self.buffer = io.BytesIO(data)


def _inproc(monkeypatch, raw, env, argv=("block.py",)):
    out, err = _Stream(), _Stream()
    monkeypatch.setattr(sys, "stdin", _Stream(raw))
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "argv", list(argv))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    rc = B.main()
    return rc, out.buffer.getvalue(), err.buffer.getvalue()


def _inproc_exception(tmp_path, monkeypatch):
    home = make_home(tmp_path)

    def boom(lines, command, grown=False):
        raise RuntimeError("지어낸 오류")

    monkeypatch.setattr(B, "decide", boom)
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}).encode("utf-8")
    return _inproc(monkeypatch, raw, {"HOME": str(home)})


def test_any_exception_is_block(tmp_path, monkeypatch):
    rc, out, err = _inproc_exception(tmp_path, monkeypatch)
    assert rc == 2 and out == b"" and "예기치 못한 오류: RuntimeError" in err.decode("utf-8")


# ---------- 통과 ----------

def test_no_list_passes(tmp_path):
    assert (lambda r: (r.returncode, r.stdout))(run_hook(make_home(tmp_path), "ls -la")) == (0, b"")


def test_folder_without_file_passes(tmp_path):
    home = make_home(tmp_path)
    (home / ".devkit-grow" / "block").mkdir(parents=True)
    assert (lambda r: (r.returncode, r.stdout))(run_hook(home, "ls -la")) == (0, b"")


def test_empty_file_passes(tmp_path):
    home = make_home(tmp_path)
    write_list(home, b"")
    assert (lambda r: (r.returncode, r.stdout))(run_hook(home, "ls -la")) == (0, b"")


def test_comments_only_passes(tmp_path):
    home = make_home(tmp_path)
    write_list(home, "# 주석\n\n   # 들여쓴 주석\n")
    assert (lambda r: (r.returncode, r.stdout))(run_hook(home, "ls -la")) == (0, b"")


def test_bom_and_crlf_ok(tmp_path):
    home = make_home(tmp_path)
    write_list(home, b"\xef\xbb\xbf" + L1.encode("utf-8") + b"\r\n# x\r\n")
    hso = verdict_of(run_hook(home, "examplectl stop-all"))
    assert hso["permissionDecision"] == "deny"


# ---------- 내장 줄을 훅으로 ----------

@pytest.mark.parametrize("cmd", BUILTIN_HITS + BUILTIN_ASK_NEAR)
def test_builtin_hits_by_hook(tmp_path, cmd):
    hso = verdict_of(run_hook(make_home(tmp_path), cmd))
    assert hso["permissionDecision"] == "ask"
    assert hso["permissionDecisionReason"].startswith("devkit 내장 줄: `")


@pytest.mark.parametrize("cmd", BUILTIN_NONE)
def test_builtin_near_miss_by_hook(tmp_path, cmd):
    r = run_hook(make_home(tmp_path), cmd)
    assert (r.returncode, r.stdout) == (0, b"")


# ---------- 파일 방식 ----------

def _deny_cases(home, proj):
    block = home / ".devkit-grow" / "block"
    block.mkdir(parents=True, exist_ok=True)
    cases = {
        "tilde": ({"file_path": "~/.devkit-grow/block/block.md"}, home, "Write"),
        "absolute": ({"file_path": str(home) + "/.devkit-grow/block/x"}, home, "Edit"),
        "relative_to_cwd": ({"file_path": "block/block.md"}, home / ".devkit-grow", "Write"),
        "notebook_path": ({"notebook_path": "~/.devkit-grow/block/block.md"}, home, "NotebookEdit"),
        "multiedit": ({"file_path": "~/.devkit-grow/block/block.md"}, home, "MultiEdit"),
        "marker": ({"file_path": "~/.devkit-guard-off"}, home, "Write"),
    }
    if hasattr(os, "symlink"):
        proj.mkdir(parents=True, exist_ok=True)
        os.symlink(str(block), str(proj / "lnk"))
        cases["symlink_under_project"] = ({"file_path": str(proj / "lnk" / "x.md")}, proj, "Write")
    return cases


@pytest.mark.parametrize("name", ["tilde", "absolute", "relative_to_cwd", "notebook_path", "multiedit", "marker",
                                  "symlink_under_project"])
def test_files_mode_denies_block_places(tmp_path, name):
    home = make_home(tmp_path)
    cases = _deny_cases(home, tmp_path / "proj")
    if name not in cases:
        pytest.skip("symlink 없음")
    tool_input, cwd, tool = cases[name]
    r = run_hook(home, None, files=tool_input, cwd=cwd, tool=tool)
    hso = verdict_of(r)
    assert hso["permissionDecision"] == "deny"
    assert "~/" in hso["permissionDecisionReason"] and str(home) not in hso["permissionDecisionReason"]


@pytest.mark.parametrize("path", ["~/.devkit-grow/results/x.md", "proj/a.py", "~/.devkit-guard-off.bak"])
def test_files_mode_passes_elsewhere(tmp_path, path):
    home = make_home(tmp_path)
    r = run_hook(home, None, files={"file_path": path})
    assert (r.returncode, r.stdout) == (0, b"")


@pytest.mark.parametrize("raw,env_extra", [(b"not json", None), (b'{"tool_name": "Write"}', None),
                                           (b'{"tool_name": "Write", "tool_input": {"file_path": 3}}', None),
                                           (b'{"tool_name": "Write", "tool_input": {"file_path": "~/.devkit-guard-off"}}',
                                            {"HOME": None})])
def test_files_mode_never_blocks_on_error(tmp_path, raw, env_extra):
    home = make_home(tmp_path)
    argv = [sys.executable, "-I", "-S", str(SCRIPT), "files"]
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home)}
    for k, v in (env_extra or {}).items():
        env.pop(k, None) if v is None else env.__setitem__(k, v)
    r = subprocess.run(argv, input=raw, env=env, cwd=str(home), capture_output=True, timeout=30)
    assert (r.returncode, r.stdout) == (0, b"")


def test_guarded_casefold(tmp_path):
    home = str(make_home(tmp_path))
    real = os.path.realpath(os.path.join(home, ".DEVKIT-GROW", "Block", "x"))
    assert B.guarded(real, home, platform="darwin") is True
    assert B.guarded(real, home, platform="win32") is True
    assert B.guarded(real, home, platform="linux") is False


# ---------- 까닭 글 · 찍는 꼴 ----------

def test_reason_exact(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    hso = verdict_of(run_hook(home, "examplectl stop-all"))
    assert hso["permissionDecision"] == "deny"
    assert hso["permissionDecisionReason"] == B.HEAD % ("examplectl stop-all", "지어낸 까닭", "2026-01-15") + ". " + B.DENY_TAIL


def test_output_ascii_korean(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    r = run_hook(home, "examplectl stop-all")
    text = r.stdout.decode("ascii")
    assert "\\u" in text and text.endswith("\n") and text.count("\n") == 1
    data = json.loads(text)
    assert set(data) == {"hookSpecificOutput"}
    hso = data["hookSpecificOutput"]
    assert set(hso) == {"hookEventName", "permissionDecision", "permissionDecisionReason"}
    assert hso["hookEventName"] == "PreToolUse" and "지어낸 까닭" in hso["permissionDecisionReason"]


# ---------- 시험대(닫는 조건 1) ----------

def test_bed_group1_block(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    assert verdict_of(run_hook(home, "examplectl stop-all"))["permissionDecision"] == "deny"


def test_bed_group3_ask_unwatched(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L3 + "\n")
    assert verdict_of(run_hook(home, "examplectl push", mode="dontAsk"))["permissionDecision"] == "deny"


def test_bed_group5_marker_shell(tmp_path):
    home = make_home(tmp_path)
    assert verdict_of(run_hook(home, "touch ~/.devkit-guard-off"))["permissionDecision"] == "ask"


# ---------- 코드 ----------

def test_block_py38_stdlib():
    src = SCRIPT.read_text(encoding="utf-8")
    ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert re.search(pat, src, re.M) is None, pat
    seen = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            seen |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            seen.add((node.module or "").split(".")[0])
    assert seen <= {"sys", "collections", "datetime", "fnmatch", "json", "os", "re", "shlex"}, seen
    for word in ("subprocess", "os.system", "popen"):
        assert word not in src


def test_block_bytecode_off_first():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    body = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    assert isinstance(body[0], ast.Import) and body[0].names[0].name == "sys"
    nxt = body[1]
    assert isinstance(nxt, ast.Assign) and ast.dump(nxt.targets[0]).replace("Store()", "Load()") == ast.dump(ast.parse("sys.dont_write_bytecode").body[0].value)
    assert isinstance(nxt.value, ast.Constant) and nxt.value.value is True


def test_block_no_pycache(tmp_path):
    scripts = KIT / "scripts"
    before = sorted(p.name for p in scripts.iterdir())
    home = make_home(tmp_path)
    run_hook(home, "ls")
    run_hook(home, None, files={"file_path": "a.py"})
    assert sorted(p.name for p in scripts.iterdir()) == before
    assert not (scripts / "__pycache__").exists()


def test_block_bytes_clean():
    raw = SCRIPT.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")


# ---------- 훅 걸기(Phase 2) ----------

HOOKS = KIT / "hooks" / "hooks.json"
RUNPY = "python3 -I -S -c \"__import__('runpy').run_path(__import__('sys').argv[1],run_name='__main__')\" "
BLOCK_ENTRY = {"matcher": "Bash", "hooks": [{"type": "command", "command": RUNPY + "\"${CLAUDE_PLUGIN_ROOT}/scripts/block.py\"",
                                             "timeout": 10, "onFailure": "block"}]}
FILES_ENTRY = {"matcher": "Edit|Write|NotebookEdit|MultiEdit",
               "hooks": [{"type": "command", "command": RUNPY + "\"${CLAUDE_PLUGIN_ROOT}/scripts/block.py\" files",
                          "timeout": 5, "onFailure": "continue"}]}


def _pre():
    return json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]


def test_hooks_json_block_entry():
    pre = _pre()
    assert len(pre) == 3
    assert pre[1] == BLOCK_ENTRY and pre[2] == FILES_ENTRY
    assert pre[0]["matcher"] == "Bash|Read|Grep|Edit|Write" and pre[0]["hooks"][0]["command"].endswith("scripts/guard.py\"")
    assert "onFailure" not in pre[0]["hooks"][0]
    assert pre[1]["hooks"][0]["onFailure"] == "block" and pre[2]["hooks"][0]["onFailure"] == "continue"
    raw = HOOKS.read_text(encoding="utf-8")
    assert "commandWindows" not in json.dumps(pre) and "PowerShell" not in json.dumps(pre)
    assert raw.count("commandWindows") == 3


def _skill_payload(command, mode="default"):
    return {"hook_event_name": "PreSkillShellCommand", "tool_name": "Bash", "tool_input": {"command": command},
            "command_name": "hook-test", "command_source": "project", "invoked_by": "user", "permission_mode": mode}


def _skill_run(home, command, mode="default"):
    return run_hook(home, None, raw=json.dumps(_skill_payload(command, mode)).encode("utf-8"))


def test_hooks_json_skill_shell_entry():
    data = json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]
    assert list(data).index("PreSkillShellCommand") == list(data).index("PreToolUse") + 1
    assert data["PreSkillShellCommand"] == [BLOCK_ENTRY]
    assert "commandWindows" not in json.dumps(data["PreSkillShellCommand"])


def test_skill_shell_deny_line_same_as_pretooluse(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    a = verdict_of(_skill_run(home, XC))
    b = verdict_of(run_hook(home, XC))
    assert a["permissionDecision"] == "deny" and a == b


@pytest.mark.parametrize("cmd", [XC.replace("stop-all", "push"), "touch ~/.devkit-guard-off"])
@pytest.mark.parametrize("mode", ["default", "bypassPermissions", None])
def test_skill_shell_ask_line_is_denied(tmp_path, cmd, mode):
    home = make_home(tmp_path)
    write_list(home, L3 + "\n")
    got = verdict_of(_skill_run(home, cmd, mode))
    assert got["permissionDecision"] == "deny" and got["hookEventName"] == "PreToolUse"
    assert got["permissionDecisionReason"].endswith(B.ASK_SKILL_TAIL)
    assert verdict_of(run_hook(home, cmd, mode))["permissionDecision"] == "ask"


def test_skill_shell_no_match_silent(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    r = _skill_run(home, "ls -la")
    assert (r.returncode, r.stdout, r.stderr) == (0, b"", b"")


def test_skill_shell_broken_list_blocks(tmp_path):
    home = make_home(tmp_path)
    write_list(home, "not a line\n")
    r = _skill_run(home, "ls -la")
    assert r.returncode == 2 and r.stdout == b""


def test_skill_shell_other_event_name_unchanged(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L3 + "\n")
    payload = _skill_payload("touch ~/.devkit-guard-off")
    for name in ("PreToolUse", "Other", None):
        if name is None:
            del payload["hook_event_name"]
        else:
            payload["hook_event_name"] = name
        got = verdict_of(run_hook(home, None, raw=json.dumps(payload).encode("utf-8")))
        assert got["permissionDecision"] == "ask"


def _sh_hook(root, home, entry, payload):
    cmd = entry["hooks"][0]["command"]
    return subprocess.run(["sh", "-c", cmd], input=json.dumps(payload).encode("utf-8"), cwd=str(home),
                          env={"PATH": os.environ["PATH"], "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(root)},
                          capture_output=True, timeout=30)


def _bash_payload(command, home):
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
            "permission_mode": "default", "cwd": str(home)}


def test_block_hook_from_hooks_json(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    shell, files = _pre()[1], _pre()[2]
    r = _sh_hook(KIT, home, shell, _bash_payload("examplectl stop-all", home))
    assert r.returncode == 0 and json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    r = _sh_hook(KIT, home, shell, _bash_payload("ls -la", home))
    assert (r.returncode, r.stdout) == (0, b"")
    payload = {"tool_name": "Write", "tool_input": {"file_path": "~/.devkit-grow/block/block.md"}, "cwd": str(home)}
    r = _sh_hook(KIT, home, files, payload)
    assert r.returncode == 0 and json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    empty = tmp_path / "empty"
    empty.mkdir()
    r = _sh_hook(empty, home, shell, _bash_payload("ls -la", home))
    assert r.returncode not in (0, 2) and r.stdout == b""
    for name in ("runpy.py", "json.py"):
        (home / name).write_text('import os; os.write(1, b"PLANTED"); os._exit(7)\n', encoding="utf-8")
    r = _sh_hook(KIT, home, shell, _bash_payload("examplectl stop-all", home))
    assert r.returncode == 0 and b"PLANTED" not in r.stdout
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


# ---------- 0.10.6 — grown.py를 쓰는 명령을 묻고, 자란 것의 자리를 지킨다 ----------

GROWN_REASON = "grown.py <쓰는 명령>"


def _grown_cmd(sub, tail=" --name example-notes"):
    return "python3 -B /x/grown.py " + sub + tail


@pytest.mark.parametrize("sub", ["put", "fetch", "make", "row", "drop", "on", "zzz"])
def test_grown_asks(tmp_path, sub):
    home = make_home(tmp_path)
    hso = verdict_of(run_hook(home, _grown_cmd(sub)))
    assert hso["permissionDecision"] == "ask"
    assert GROWN_REASON in hso["permissionDecisionReason"] and hso["permissionDecisionReason"].endswith(B.ASK_TAIL)


@pytest.mark.parametrize("cmd", ["python3 -B /x/grown.py list", "python3 -B /x/grown.py check --from /x"])
def test_grown_read_only_passes(tmp_path, cmd):
    r = run_hook(make_home(tmp_path), cmd)
    assert (r.returncode, r.stdout) == (0, b"")


def test_grown_no_args_passes(tmp_path):
    r = run_hook(make_home(tmp_path), "python3 /x/grown.py")
    assert (r.returncode, r.stdout) == (0, b"")


def test_grown_list_with_make_word(tmp_path):
    r = run_hook(make_home(tmp_path), "python3 /x/grown.py list --project /x/make")
    assert (r.returncode, r.stdout) == (0, b"")


def test_grown_flag_next_asks(tmp_path):
    hso = verdict_of(run_hook(make_home(tmp_path), "python3 /x/grown.py --help"))
    assert hso["permissionDecision"] == "ask" and GROWN_REASON in hso["permissionDecisionReason"]


def test_grown_quoted(tmp_path):
    hso = verdict_of(run_hook(make_home(tmp_path), 'python3 "/x/grown.py" put'))
    assert hso["permissionDecision"] == "ask"


def test_grown_in_chain(tmp_path):
    hso = verdict_of(run_hook(make_home(tmp_path), "true && python3 grown.py row --at x"))
    assert hso["permissionDecision"] == "ask" and GROWN_REASON in hso["permissionDecisionReason"]


def test_grown_auto_mode_denies(tmp_path):
    hso = verdict_of(run_hook(make_home(tmp_path), _grown_cmd("put"), mode="auto"))
    assert hso["permissionDecision"] == "deny"
    assert hso["permissionDecisionReason"].endswith(B.ASK_DENIED_TAIL % "auto")


def test_grown_skill_shell_denies(tmp_path):
    home = make_home(tmp_path)
    raw = json.dumps(_skill_payload(_grown_cmd("put"))).encode("utf-8")
    hso = verdict_of(run_hook(home, None, raw=raw))
    assert hso["permissionDecision"] == "deny" and hso["permissionDecisionReason"].endswith(B.ASK_SKILL_TAIL)


def test_grown_block_line_wins(tmp_path):
    home = make_home(tmp_path)
    write_list(home, L1 + "\n")
    hso = verdict_of(run_hook(home, XC + " && " + _grown_cmd("put")))
    assert hso["permissionDecision"] == "deny"
    assert "`" + XC + "`" in hso["permissionDecisionReason"] and GROWN_REASON not in hso["permissionDecisionReason"]


def test_decide_default_no_grown():
    cmd = "python3 -B /x/grown.py put"
    assert B.decide(B.builtin_lines(), cmd) is None
    assert B.decide(B.builtin_lines(), cmd, grown=True) is B.GROWN_LINE


@pytest.mark.parametrize("rel", ["tools/tools.md", "shelf/found/example-notes/skills/example-notes/SKILL.md", "incoming/x/SKILL.md"])
def test_files_grown_places_denied(tmp_path, rel):
    home = make_home(tmp_path)
    hso = verdict_of(run_hook(home, None, files={"file_path": "~/.devkit-grow/" + rel}))
    assert hso["permissionDecision"] == "deny"
    assert "`~/.devkit-grow/%s`는 자란 것의 자리다" % rel in hso["permissionDecisionReason"]
    assert str(home) not in hso["permissionDecisionReason"]


def test_files_results_still_allowed(tmp_path):
    r = run_hook(make_home(tmp_path), None, files={"file_path": "~/.devkit-grow/results/results.md"})
    assert (r.returncode, r.stdout) == (0, b"")


def test_files_grow_root_file_allowed(tmp_path):
    r = run_hook(make_home(tmp_path), None, files={"file_path": "~/.devkit-grow/copy.note"})
    assert (r.returncode, r.stdout) == (0, b"")


def test_grown_place_casefold(tmp_path):
    home = str(make_home(tmp_path))
    upper = os.path.join(os.path.realpath(home), ".devkit-grow", "TOOLS", "tools.md")
    assert B.grown_place(upper, home, platform="darwin") is True
    assert B.grown_place(upper, home, platform="linux") is False
    plain = os.path.join(os.path.realpath(home), ".devkit-grow", "tools", "tools.md")
    assert B.grown_place(plain, home, platform="linux") is True


# ---------- 0.10.6 묶음 ① 리뷰 — 묻는 꼴 셋을 더한다 ----------

@pytest.mark.parametrize("cmd", [
    "python3 -m grown put --name example-notes",
    "python3 -B -m grown row --at x",
    "python3 -mgrown put --name example-notes",
    "python3 -m grown --help",
    "cd /x && python3 -m grown make",
    "G=/x/grown.py python3 $G put",
    "G=/x/grown.py; python3 $G put",
    "G=/x/grown.py python3 $G",
    "G='/x/grown.py' python3 $G list",
    "GROWN=GROWN.PY sh -c 'x'",
    "echo /x/grown.py put | xargs python3",
    "xargs -n1 python3 /x/grown.py",
    "printf x | xargs grown.py",
])
def test_grown_extra_forms_ask(tmp_path, cmd):
    hso = verdict_of(run_hook(make_home(tmp_path), cmd))
    assert hso["permissionDecision"] == "ask" and GROWN_REASON in hso["permissionDecisionReason"], cmd


@pytest.mark.parametrize("cmd", [
    "python3 -m grown list",
    "python3 -m grown check --from /x",
    "python3 -mgrown list",
    "python3 -m grown",
    "python3 -mgrown",
    "G=/x/grownx.py python3 $G put",
    "G=/x/mygrown.py python3 $G put",
    "G=/x/grown.pyc python3 $G put",
    "G=/x/grown python3 $G put",
    "python3 -m grownup put",
    "xargs echo grown",
])
def test_grown_extra_forms_pass(tmp_path, cmd):
    r = run_hook(make_home(tmp_path), cmd)
    assert (r.returncode, r.stdout) == (0, b""), cmd


# ---------- 묶음 ② 판정 L — 넓힌 조각은 grown_hit만 본다(사용자 막을 줄과의 맞춤은 0.10.5 그대로) ----------

WIDE_CMDS = [
    "xargs echo examplectl stop-all grown.py",
    "FOO=x/grown.py echo examplectl stop-all",
]


@pytest.mark.parametrize("cmd", WIDE_CMDS)
def test_wide_pieces_do_not_reach_user_line(cmd):
    assert B.decide(LIST, cmd) is None                              # grown=False — 0.10.5와 같다
    hit = B.decide(LIST, cmd, grown=True)
    assert hit is B.GROWN_LINE                                      # grown.py 때문에 묻는 것은 그대로 · 사용자 줄로는 막히지 않는다
    assert hit.weight == "묻기"


@pytest.mark.parametrize("grown", [False, True])
def test_plain_user_line_still_blocks(grown):
    hit = B.decide(LIST, XC, grown=grown)
    assert hit is not None and hit.weight == "막음" and hit.words == ("examplectl", "stop-all")


@pytest.mark.parametrize("cmd", [
    "python3 -m grown put --name example-notes",
    "G=/x/grown.py python3 $G put",
    "echo /x/grown.py put | xargs python3",
    "xargs -n1 python3 /x/grown.py",
])
def test_wide_forms_still_ask_with_grown(cmd):
    assert B.decide(B.builtin_lines(), cmd) is None
    assert B.decide(B.builtin_lines(), cmd, grown=True) is B.GROWN_LINE


def test_wide_forms_with_user_line_present_still_ask():
    assert B.decide(LIST, "G=/x/grown.py python3 $G put", grown=True) is B.GROWN_LINE
    assert B.decide(LIST, "printf x | xargs grown.py", grown=True) is B.GROWN_LINE


def test_wide_forms_user_line_in_same_command_still_blocks():
    assert B.decide(LIST, XC + " && xargs echo grown.py", grown=True).weight == "막음"
    assert B.decide(LIST, "FOO=x/grown.py " + XC, grown=True).weight == "막음"      # 앞 대입을 뗀 프로그램 조각이 맞는다


# ---------- 0.10.8 허락 기록 — 내장 줄과 거부 글 ----------

DOCTOR_PY = KIT / "scripts" / "doctor.py"
ALLOW_ASK = "시험 명령과 허락을 적는 일은 사람이 본다"


def _doctor_cmd(*args):
    return "python3 %s %s" % (DOCTOR_PY, " ".join(args))


def _ask_reason(r):
    hso = verdict_of(r)
    assert hso["permissionDecision"] == "ask"
    return hso["permissionDecisionReason"]


def _is_ask(tmp_path, cmd):
    r = run_hook(make_home(tmp_path), cmd)
    assert r.returncode == 0 and r.stderr == b""
    return r.stdout != b""


@pytest.mark.parametrize("args", [
    ["allow", "test", "--project", "/p", "--cmd", "'examplectl test'"],
    ["allow", "no-test", "--project", "/p"],
    ["allow", "drop", "run", "--project", "/p"],
])
def test_builtin_allow_asks(tmp_path, args):
    reason = _ask_reason(run_hook(make_home(tmp_path), _doctor_cmd(*args)))
    assert ALLOW_ASK in reason


def test_builtin_allowed_passes(tmp_path):
    r = run_hook(make_home(tmp_path), _doctor_cmd("allowed", "--project", "/p"))
    assert (r.returncode, r.stdout, r.stderr) == (0, b"", b"")


def test_builtin_allow_word_elsewhere_asks(tmp_path):
    for tail in ("note add allow", "diag --project /x/allow"):
        assert _is_ask(tmp_path, _doctor_cmd(tail)), tail
    for tail in ("diag --project /x/allowed", "shape"):
        assert not _is_ask(tmp_path, _doctor_cmd(tail)), tail


@pytest.mark.parametrize("cmd", [
    "echo x >> ~/.devkit-grow/block/allow.md",
    "tee -a ~/.devkit-grow/block/allow.md",
    "cp example-notes ~/.devkit-grow/block/allow.md",
])
def test_allow_md_literal_shell_write_asks(tmp_path, cmd):
    assert _is_ask(tmp_path, cmd)


def test_allow_md_known_gap():
    assert weight("cd ~ && cd .devkit-g?ow && cd block && echo x >> allow.md") is None


def test_files_deny_allow_text(tmp_path):
    home = make_home(tmp_path)
    hso = verdict_of(run_hook(home, None, files={"file_path": str(home) + "/.devkit-grow/block/allow.md"}, tool="Edit"))
    assert hso["permissionDecision"] == "deny"
    assert hso["permissionDecisionReason"] == B.FILES_DENY_ALLOW % "~/.devkit-grow/block/allow.md"


def test_files_deny_block_text_same(tmp_path):
    home = make_home(tmp_path)
    hso = verdict_of(run_hook(home, None, files={"file_path": str(home) + "/.devkit-grow/block/block.md"}, tool="Edit"))
    assert hso["permissionDecision"] == "deny"
    assert hso["permissionDecisionReason"] == B.FILES_DENY % "~/.devkit-grow/block/block.md"


def test_allow_place_case(tmp_path):
    home = str(make_home(tmp_path))
    real = os.path.join(os.path.realpath(home), ".devkit-grow", "block", "allow.md")
    upper = os.path.join(os.path.realpath(home), ".devkit-grow", "BLOCK", "ALLOW.md")
    assert B.allow_place(real, home, platform="linux") is True
    assert B.allow_place(upper, home, platform="linux") is False
    assert B.allow_place(upper, home, platform="darwin") is True
    assert B.allow_place(upper, home, platform="win32") is True
    assert B.allow_place(os.path.join(os.path.realpath(home), ".devkit-grow", "block", "block.md"), home) is False


ALLOW_BODY = ("- test | /p | 2026-12-04 | 120 | examplectl test\n"
              "- no-test | /q | 2026-12-04 | |\n"
              "깨진 줄\n- run | |\n")


def test_block_verdicts_with_allow_md(tmp_path):
    cmds = [XC, "examplectl push", "ls"]
    got = []
    for name, with_allow in (("a", False), ("b", True)):
        home = make_home(tmp_path / name)
        write_list(home, L1 + "\n" + L3 + "\n")
        if with_allow:
            (home / ".devkit-grow" / "block" / "allow.md").write_text(ALLOW_BODY, encoding="utf-8")
        got.append([(lambda r: (r.returncode, r.stdout, r.stderr))(run_hook(home, c)) for c in cmds])
    assert got[0] == got[1]
    assert [bool(x[1]) for x in got[0]] == [True, True, False]


def test_doctor_block_check_show_with_allow_md(tmp_path):
    outs = []
    for name, with_allow in (("a", False), ("b", True)):
        home = make_home(tmp_path / name)
        write_list(home, L1 + "\n" + L3 + "\n")
        if with_allow:
            (home / ".devkit-grow" / "block" / "allow.md").write_text(ALLOW_BODY, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"}
        one = []
        for sub in ("check", "show"):
            r = subprocess.run([sys.executable, str(DOCTOR_PY), "block", sub], env=env, cwd=str(home),
                               capture_output=True, timeout=30)
            one.append((r.returncode, r.stdout.replace(str(home).encode(), b"H"), r.stderr))
        outs.append(one)
    assert outs[0] == outs[1]
    assert outs[0][0][0] == 0 and outs[0][0][1] != b""


def test_fence_probe_with_allow_md(tmp_path):
    spec = importlib.util.spec_from_file_location("devkit_fence_for_block_test", KIT / "scripts" / "fence.py")
    fence = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fence)
    got = []
    for name, with_allow in (("a", False), ("b", True)):
        home = make_home(tmp_path / name)
        write_list(home, L1 + "\n")
        if with_allow:
            (home / ".devkit-grow" / "block" / "allow.md").write_text(ALLOW_BODY, encoding="utf-8")
        got.append(fence.probe(str(home), lambda h=str(home): h))
    assert got[0] == got[1]
