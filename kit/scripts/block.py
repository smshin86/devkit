#!/usr/bin/env python3
"""쓰기 직전(훅)에 셸 명령이 「막을 목록」의 꼴에 맞으면 막거나(deny) 묻는다(ask) (python3 표준 라이브러리만).

셸 방식(인자 없음): stdin의 JSON에서 Bash 명령을 읽어 `~/.devkit-grow/block/block.md`의 줄(+ 내장 줄)과 맞춰 본다.
고장이면 통과가 아니라 막힌다 — 어떤 예외든 stderr에 글을 쓰고 종료 2. 맞는 줄이 없으면 아무것도 찍지 않고 0.
파일 방식(끝 인자 `files`): Edit·Write 따위의 길이 막을 목록 폴더나 끄는 표식이면 막는다. 막을 목록은 읽지 않고, 어떤 예외든 아무것도 찍지 않고 0.
막을 목록 한 파일만 읽는다. 아무것도 쓰지 않고 하위 프로세스를 부르지 않는다. 다른 훅 · conduct를 들여오지 않는다.
"""
import sys
sys.dont_write_bytecode = True           # 꾸러미 폴더에 __pycache__를 만들지 않는다 (들여오기 전에)

import collections
import datetime
import fnmatch
import json
import os
import re
import shlex

LIST_PARTS = (".devkit-grow", "block", "block.md")
LIST_SHOWN = "~/.devkit-grow/block/block.md"
MAX_BYTES = 32768        # 파일 크기(바이트 · BOM 포함)
MAX_LINES = 200          # 물리 줄 수(빈 줄 · # 줄 포함)
MAX_LINE_CHARS = 300     # 한 줄의 글자 수(\r 뗀 뒤)
MAX_WORDS = 8            # 꼴의 낱말 수
MAX_REASON = 200         # 까닭의 글자 수
MAX_DEPTH = 3            # 안쪽 글을 다시 훑는 깊이
MAX_CMD = 100000         # 여기 문서를 뺀 뒤 이보다 긴 명령 글은 가르지 않고 날 글자 맞춤으로 간다
MAX_WORK = 750000        # 맞춰 볼 줄 수 × 토큰 수가 이보다 크면 다 보지 않고 고장으로 막는다(시간 — decide)
WEIGHTS = ("막음", "묻기")
MARKER = ".devkit-guard-off"

Line = collections.namedtuple("Line", "group weight words reason seen builtin")   # group: int · words: tuple

SAME, CHILD = "막는 것을 바꾸는 일은 사람이 본다", "훅 없는 자식 대화가 될 수 있다"
BUILTINS = (("claude", CHILD), ("* @anthropic-ai/claude-code*", CHILD),
            ("* *.devkit-grow*", "막을 목록을 고친다"),
            ("* *.devkit-guard-off*", "비밀값 막기를 끈다"),
            ("* doctor.py block add", SAME), ("* doctor.py fence --approved", SAME),
            ("* doctor.py allow", "시험 명령과 허락을 적는 일은 사람이 본다"))

ASK_MODES = ("default", "acceptEdits", "plan", "bypassPermissions")
HEAD = "막을 목록의 줄: `%s` — 까닭: `%s` (본 날 `%s`)"
BUILTIN_HEAD = "devkit 내장 줄: `%s` — 까닭: `%s`"
DENY_TAIL = "이 줄은 대화 안에서 풀 수 없다. 돌려 치지 말고 다른 길을 찾거나 사용자에게 알린다"; ASK_TAIL = "사용자가 허락하면 돈다"
ASK_DENIED_TAIL = "사용자가 허락하면 도는 줄이지만 지금 권한 방식(%s)에서는 물을 수 없어 거부한다. 돌려 치지 말고 사용자에게 알린다"
ASK_SKILL_TAIL = "사용자가 허락하면 도는 줄이지만 스킬이 실릴 때 도는 명령에는 물을 수 없어 거부한다. 돌려 치지 말고 사용자에게 알린다"
UNLOCK = ("푸는 길(사람만 · PC의 터미널에서): 제 터미널에서 막을 목록을 고친다 · 이 대화가 도는 터미널의 입력줄에 사람이 직접 `! <고치는 명령>`을 친다"
          "(사람이 친 `!` 명령은 이 훅을 거치지 않는다) · 그래도 안 되면 `/plugin`의 Installed에서 devkit을 끈다. 원격으로 조종하는 동안에는 `!` 명령과 `/plugin`이 닿지 않는다 — PC 앞에서 푼다")
FAIL = "막을 목록의 훅이 고장이다(%s) — 고장이면 통과가 아니라 막힘이다. 사용자에게 알린다: %s. " + UNLOCK
FIX_LIST = "사용자가 제 터미널에서 ~/.devkit-grow/block/block.md 를 고친 뒤 doctor.py block check 로 본다"; FIX_INPUT = "Claude Code와 devkit의 판을 확인한다 — 이 훅은 Bash 도구의 JSON 입력을 받는다"
FIX_HOME = "HOME 환경 변수가 절대 길인지 본다"; FIX_BUG = "devkit의 결함이다 — 이 글을 그대로 옮긴다"; FIX_BIG = "명령을 여러 번으로 나눠 부른다"
FILES_DENY = "`%s`는 막는 것을 스스로 푸는 자리다 — 사람이 제 터미널에서 고친다. 막을 줄을 적는 길은 doctor.py block add 다"

# ---------- guard.py에서 글자 그대로 베껴 온 도우미(서로 import하지 않는다) ----------

DOCS = {"cat", "tee", "git", "gh"}
SUBST = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
HEREDOC = re.compile(r"""(?<!<)<<(?!<)-?\s*(?:'([^']+)'|"([^"]+)"|\\?([^\s'"\\|;&<>()`]+))""")
INNER = re.compile(r"""(?:\$\(|`)\s*([^\s'"$()`]*)""")
PART = re.compile(r"[^|;&]+")
QUOTED = re.compile(r"""(?<!<)<<-?\s*(?:'[^']*'|"[^"]*")|"[^"]*"|'[^']*'""")
FIRST = re.compile(r"""\s*(\w+="?\$\(\s*)?([^\s'"$()`=<>]+)""")
COMMENT = re.compile(r"(?:^|\s)#")


def _mask(m):
    """따옴표 안의 글자일 뿐인 `<<`(커밋 제목 따위)는 heredoc이 아니다 — 같은 길이의 빈칸으로 가린다.

    `$(`·백틱이 든 큰따옴표 글은 속 명령이 있을 수 있어 남기되, 그 안의 `<<`는 heredoc으로 보지 않는다."""
    s = m.group()
    if s[0] == "<":
        return s
    if s[0] == '"' and ("$(" in s or "`" in s):
        return s.replace("<<", "  ")
    return " " * len(s)


def _only_text(line):
    """이 줄의 `<<표`마다 (끝 줄 낱말, 글을 빼도 되는가, 글 속 `$(`·백틱이 셸에서 풀리는가).

    빼도 되는 것은 글을 돌리지 않는 명령(`cat`·`tee`·`git`·`gh`)이 받는 글뿐이다 — 모르는 명령이 받는 글은
    명령으로 본다(`bash`·`ssh`·`sudo -i`처럼 그 글을 돌리는 명령을 다 알 수 없다). 아래 중 하나라도 있으면
    누가 글을 받는지 알 수 없어 빼지 않는다: 그 `<<` 뒤의 `|`, `<(`·`>(`·`\\`·`((`·`$[`, `#` 주석,
    끝 줄 낱말 바로 뒤에 붙은 글자, `$(`·백틱 안의 `cat`·`tee`·`git`·`gh`가 아닌 명령.
    `$(`·백틱이 `<<` 앞에 있으면 `git`·`gh`가 받거나 `이름=$(…`로 담을 때만 뺀다(`cat $(cat <<…`의 글은 인자가 된다)."""
    out, piped = [], line.rfind("|")
    plain = not any(x in line for x in ("<(", ">(", "\\", "((", "$["))
    seen = QUOTED.sub(_mask, line)                     # 제목 속 `&`·`<<`에 속지 않게 — 파이프(`piped`)만은 가리지 않은 줄에서 본다
    hash_at = COMMENT.search(seen)
    hash_at = hash_at.start() if hash_at else len(line)
    nested = bad = len(line)                           # 줄에서 처음 나오는 속 명령 자리 · 그 가운데 `cat`·`tee`·`git`·`gh`가 아닌 것의 자리
    for w in INNER.finditer(line):
        nested = min(nested, w.start())
        if _last(w.group(1)) not in DOCS:
            bad = min(bad, w.start())
    for part in PART.finditer(seen):
        first = FIRST.match(part.group())              # `이름=$(cat <<…` 의 `cat`까지 본다
        word = _last(first.group(2)) if first else ""
        safe = plain and word in DOCS
        for m in HEREDOC.finditer(seen, part.start(), part.end()):
            tail = seen[m.end():m.end() + 1]
            safe = (safe and piped < m.end() and hash_at > m.start() and bad > m.start()
                    and (tail == "" or tail in " \t|;&<>()")
                    and (nested > m.start() or bool(first.group(1)) or word in ("git", "gh")))
            expands = m.group(3) is not None and "\\" not in m.group()
            out.append((m.group(1) or m.group(2) or m.group(3), safe, expands))
    return out


def drop_heredocs(cmd):
    """돌리지 않는 heredoc 글(커밋 메시지·파일에 써 넣는 글)은 명령이 아니다 — 끝 줄이 있을 때만 뺀다."""
    lines = cmd.split("\n")
    last = {line.strip(): k for k, line in enumerate(lines)}
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        if "<<" not in line:
            continue
        for end, only_text, expands in _only_text(line):
            if last.get(end, -1) < i:
                break
            stop = next(k for k in range(i, len(lines)) if lines[k].strip() == end)
            if expands and any("$(" in b or "`" in b for b in lines[i:stop]):
                only_text = False                      # 따옴표 없는 끝 줄 낱말: 글 속 `$(`·백틱을 셸이 돌린다
            if not only_text:
                out.extend(lines[i:stop + 1])
            i = stop + 1
    return "\n".join(out)


def segments(cmd):
    """명령 글자를 파이프·`;`·`&`·괄호·줄바꿈 경계로 쪼갠다 — [(파이프 줄 번호, 토큰들)].

    `|`·괄호로만 갈린 조각은 번호가 같다. 따옴표가 안 맞으면 None(가르지 못함 — 날 글자 맞춤으로 간다)."""
    joined = re.sub(r"\|[ \t]*\n", "| ", cmd)        # 줄 끝의 `|`는 다음 줄로 이어진다
    lex = shlex.shlex(joined.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""                  # `#`는 주석이 아니다 — AI가 첫 줄에 단 주석 뒤의 명령도 봐야 한다
    out, seg, pipe = [], [], 0
    try:
        for tok in lex:
            if tok and all(c in "|&;()" for c in tok):
                if seg:
                    out.append((pipe, seg))
                seg = []
                if ";" in tok or "&&" in tok or tok == "&":
                    pipe += 1
            else:
                seg.append(tok)
    except ValueError:
        return None
    if seg:
        out.append((pipe, seg))
    return out


def _last(text):
    return text.split("/")[-1]


# ---------- 맞춤 — 6단계(몸을 적는 유일한 자리) ----------

ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
REDIR = re.compile(r"^(?:[0-9]*|&)[<>]")             # B4 — `>f` · `<f` · `&>f` · `<(` 따위 리디렉션 토큰
REDIR_OP = re.compile(r"^&?[<>]+&?$")                # B4 — 연산자뿐(`>` · `>>` · `>&` · `&>`)이면 다음 토큰(대상)도 건너뛴다
PROC = re.compile(r"[<>]\(([^()]*)\)")               # B5 — `<(…)` · `>(…)`
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "coproc"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "fish"}
LOOSE = {"script", "flock", "runuser", "chroot", "taskset", "parallel", "cmd", "powershell", "pwsh", "wsl",
         "npx", "bunx", "pnpm", "yarn", "uvx", "pipx", "ssh"}
WRAP = {   # 이름: (값을 받는 짧은 옵션 글자, 값을 받는 긴 옵션)
    "sudo": ("ugChpRrtTUD", {"--user", "--group", "--chdir", "--host", "--prompt", "--role", "--type", "--other-user", "--close-from", "--chroot"}),
    "doas": ("uC", set()), "exec": ("a", set()), "nohup": ("", set()), "command": ("", set()), "builtin": ("", set()),
    "noglob": ("", set()), "nocorrect": ("", set()), "setsid": ("", set()), "time": ("fo", {"--format", "--output"}),
    "stdbuf": ("ioe", {"--input", "--output", "--error"}), "nice": ("n", {"--adjustment"}),
    "ionice": ("cnp", {"--class", "--classdata", "--pid"}), "timeout": ("sk", {"--signal", "--kill-after"}),
    "xargs": ("nLPIdEsa", {"--max-args", "--max-lines", "--max-procs", "--delimiter", "--eof", "--max-chars", "--arg-file"}),
}                                                    # `env`는 strip의 제 갈래가 본다(-S가 있어서)
GROW_WORD = "*.devkit-grow*"                         # C5 — 내장 줄의 낱말
RESULTS_PART = ".devkit-grow/results"                # C5 — 이것만 가리키는 토큰은 GROW_WORD에 맞지 않는다
RAW_SPLIT = re.compile(r"[\s|&;()<>`'\"\\]+")
def name_of(tok): return re.split(r"[/\\]", tok)[-1]   # 길을 떼고(`/` · `\`) 이름만
def no_exe(name): return name[:-4] if name.lower().endswith(".exe") else name
def is_exe(tok): return tok.lower().endswith(".exe")
def prog(tok):                          # B6 — 프로그램 이름. `.exe`로 끝나면 소문자로
    n = no_exe(name_of(tok))
    return n.lower() if is_exe(tok) else n
def skip_opts(toks, i, short, long_):   # 옵션을 건너뛴 다음 자리. "--"는 먹고 멈춘다
    while i < len(toks) and toks[i].startswith("-") and toks[i] != "-":
        t = toks[i]
        if t == "--":
            return i + 1
        k = 0 if t.startswith("--") else next((p for p in range(1, len(t)) if t[p] in short), 0)
        i += 2 if (t in long_ or k == len(t) - 1) else 1   # B3 — 값을 받는 첫 글자가 끝 글자면 값은 다음 토큰
    return i
def strip(toks):
    """2단계 — (프로그램 자리 또는 None, env -S로 받은 안쪽 글들)."""
    i, inner = 0, []
    while i < len(toks):
        t = toks[i]
        w = prog(t)
        if t.isdigit() and i + 1 < len(toks) and REDIR.match(toks[i + 1]):
            i += 1                     # B4 — `2>f`의 `2`(shlex가 fd 숫자를 따로 뗀다)
        elif REDIR.match(t):
            i += 2 if REDIR_OP.match(t) else 1
        elif ASSIGN.match(t) or t in KEYWORDS:
            i += 1
        elif t == "function":
            i += 2
        elif w in ("command", "builtin") and any(x.startswith("-") and not x.startswith("--") and ("v" in x or "V" in x)
                                                 for x in toks[i + 1:skip_opts(toks, i + 1, "", set())]):
            return (None, inner)       # command -v: 찾기만 하고 부르지 않는다
        elif w == "env":
            i += 1
            while i < len(toks):
                a = toks[i]                # p — 짧은 옵션 묶음에서 값을 받는 첫 글자의 자리(`-iS` · `-vu`)
                p = next((p for p in range(1, len(a)) if a[p] in "SuC"), 0) if a.startswith("-") and not a.startswith("--") else 0
                if a == "--":
                    i += 1; break
                if a.startswith("--split-string=") or (p and a[p] == "S" and a[p + 1:]):
                    inner.append(a[p + 1:] if p else a.split("=", 1)[1]); i += 1
                elif (a == "--split-string" or (p and a[p] == "S")) and i + 1 < len(toks):
                    inner.append(toks[i + 1]); i += 2
                elif a in ("--unset", "--chdir") or (p and p == len(a) - 1):
                    i += 2
                elif a.startswith("-") or ASSIGN.match(a):
                    i += 1
                else:
                    break
        elif w in WRAP:
            short, long_ = WRAP[w]
            i = skip_opts(toks, i + 1, short, long_)
            if w == "timeout" and i < len(toks):
                i += 1                 # 시간 하나
        else:
            return (i, inner)
    return (None, inner)
def inner_texts(name, rest):
    """4단계 — 이 조각이 셸에 다시 넘기는 글들."""
    out = []
    if name in SHELLS:
        for k, t in enumerate(rest):
            if t == "<<<" and k + 1 < len(rest):
                out.append(rest[k + 1])                          # 여기 글(`bash <<< "…"`)도 셸이 돌린다
            elif t.startswith("--command="):
                out.append(t.split("=", 1)[1]); break
            elif t == "--command" or (t.startswith("-") and not t.startswith("--") and "c" in t[1:]):
                k += 1                                           # `-c` 뒤의 옵션을 건너뛴다(`-c -e` · `-c -o pipefail` · `-c --`)
                while k < len(rest) and rest[k][:1] in ("-", "+") and len(rest[k]) > 1 and rest[k] != "--":
                    k += 2 if rest[k][-1] in "oO" and not rest[k].startswith("--") else 1
                k += rest[k:k + 1] == ["--"]
                if k < len(rest):
                    out.append(rest[k])
                break
    elif name == "su":
        for k, t in enumerate(rest):
            if t in ("-c", "--command") and k + 1 < len(rest):
                out.append(rest[k + 1]); break
            if t.startswith("--command=") or (t.startswith("-c") and len(t) > 2):
                out.append(t.split("=", 1)[1] if t.startswith("--") else t[2:]); break
    elif name == "eval":
        out.append(" ".join(rest))
    elif name == "watch":
        out.append(" ".join(rest[skip_opts(rest, 0, "n", {"--interval"}):]))
    elif name == "trap":                                         # B5 — 첫 인자가 돌릴 글
        args = rest[1:] if rest[:1] == ["--"] else rest
        if args and not args[0].startswith("-"):
            out.append(args[0])
    return out
def find_parts(name, rest):
    """4단계 — find의 -exec·-execdir·-ok·-okdir 뒤에서 `;`·`+` 앞까지를 조각 하나로."""
    out, k = [], 0
    if name != "find":
        return out
    while k < len(rest):
        if rest[k] in ("-exec", "-execdir", "-ok", "-okdir"):
            j = k + 1
            while j < len(rest) and rest[j] not in (";", "+"):
                j += 1
            out.append(rest[k + 1:j]); k = j
        k += 1
    return out
def collect(text, depth, units, raws, looses):
    """1 · 4 · 5단계 — units에 (프로그램 이름, 프로그램 토큰부터의 토큰들), raws에 날 글자로 볼 글, looses에 넓게 볼 토큰들."""
    if depth > MAX_DEPTH:
        raws.append(text); return
    t = drop_heredocs(text.replace("\\\n", " ")).replace("\\;", " | ")
    segs = segments(t) if len(t) <= MAX_CMD else None          # B1 — 길이는 여기 문서를 뺀 뒤에 잰다
    if segs is None:
        raws.append(t); return
    for _pipe, toks in segs:
        scan_tokens(toks, depth, units, raws, looses)
    seen = QUOTED.sub(_mask, t)                                 # B8 — 홑따옴표 글 속 `$(…)` · 백틱 · `<(…)`는 명령이 아니다
    for m in SUBST.finditer(seen):
        collect(m.group(1) or m.group(2) or "", depth + 1, units, raws, looses)
    for m in PROC.finditer(seen):
        collect(m.group(1), depth + 1, units, raws, looses)
class Wide(list): pass                  # 0.10.6 — grown_hit만 보는 조각(사용자 막을 줄과의 맞춤에는 섞지 않는다)
def scan_tokens(toks, depth, units, raws, looses):
    if grown_assign_xargs(toks):       # 0.10.6 — strip이 떼어 내는 대입 · xargs 앞자리를 grown_hit이 볼 수 있게 조각째 따로 둔다
        looses.append(Wide(toks))
    redirs = []                        # 넘겨쓰기 토큰과 그 대상 — strip이 건너뛰므로 따로 모아 넓게 본다
    for k, t in enumerate(toks):
        if REDIR.match(t):
            redirs.append(t)
            if REDIR_OP.match(t) and k + 1 < len(toks):
                redirs.append(toks[k + 1])
    if redirs:
        looses.append(redirs)
    i, inner = strip(toks)
    for x in inner:
        collect(x, depth + 1, units, raws, looses)
    if i is None:
        return
    name, rest = prog(toks[i]), toks[i + 1:]
    units.append((name, toks[i:]))     # 프로그램 토큰부터
    if name in LOOSE:                  # B7 — 옵션 규칙 없이 남은 토큰을 넓게 · 빈칸 든 토큰은 안쪽 글로도
        looses.append(rest)
        for x in rest:
            if any(c.isspace() for c in x):
                collect(x, depth + 1, units, raws, looses)
    for x in inner_texts(name, rest):
        collect(x, depth + 1, units, raws, looses)
    for part in find_parts(name, rest):
        if depth + 1 > MAX_DEPTH:
            raws.append(" ".join(part))
        else:
            scan_tokens(part, depth + 1, units, raws, looses)
def tok_hit(tok, word):                 # 3단계 — 뒤 낱말 하나
    if word == GROW_WORD and RESULTS_PART in tok and ".." not in tok \
            and tok.count(".devkit-grow") == tok.count(RESULTS_PART):
        return False                   # C5 — 결과 자리만 가리키는 토큰
    return fnmatch.fnmatchcase(tok, word) or ("/" not in word and fnmatch.fnmatchcase(name_of(tok), word))
def in_order(toks, words):              # 차례대로 · 사이에 다른 토큰이 끼어도 된다 · 가장 이른 자리부터(O(토큰 수))
    j = 0
    for w in words:
        while j < len(toks) and not tok_hit(toks[j], w):
            j += 1
        if j == len(toks):
            return False
        j += 1
    return True
def unit_hit(name, toks, words):        # 3단계 — 첫 낱말은 프로그램 이름(`?`·`[` 허용) · `*`면 프로그램 토큰부터 찾는다
    if words[0] == "*":
        return in_order(toks, words[1:])
    w0 = words[0].lower() if is_exe(toks[0]) else words[0]
    return fnmatch.fnmatchcase(name, w0) and in_order(toks[1:], words[1:])
def head_hit(tok, word):                # 5단계 · B7 — 아무 토큰이나 첫 낱말에
    w = word.lower() if is_exe(tok) else word
    return fnmatch.fnmatchcase(tok, word) or fnmatch.fnmatchcase(prog(tok), w)
def any_hit(toks, words):               # 5단계 · B7 — 첫 낱말이 맞는 가장 이른 자리 k 하나만 본다(B1)
    if words[0] == "*":
        return in_order(toks, words[1:])
    k = next((k for k, t in enumerate(toks) if head_hit(t, words[0])), None)
    return k is not None and in_order(toks[k + 1:], words[1:])
LIT = re.compile(r"[^*?\[\]]+")
class TooBig(Exception): pass           # B1 — 시간 안에 다 볼 수 없는 명령(고장)
def needles(words, exe):                # B1 — 맞으려면 토큰 글 어딘가에 꼭 있어야 하는 글자 토막. `.exe` 토큰이 있으면 첫 낱말은 뺀다(소문자로 견주므로)
    return [s for w in (words[1:] if exe else words) if "[" not in w for s in LIT.findall(w)]
def decide(lines, command, grown=False):   # 6단계 — 막음이 묻기를 이긴다 · 같은 무게면 앞 줄(내장 줄이 앞)
    units, raws, looses = [], [], []
    collect(command, 0, units, raws, looses)
    wides = [r for r in looses if isinstance(r, Wide)]
    looses = [r for r in looses if not isinstance(r, Wide)]       # 맞춤 · 토막 · 일량은 0.10.5 그대로 — 넓힌 조각은 grown_hit만 본다
    looses += [[x for x in RAW_SPLIT.split(r) if x] for r in raws]
    units = list({(n, tuple(r)) for n, r in units})             # B1 — 같은 조각은 한 번만 본다
    every = [r for _n, r in units] + looses
    hay, exe = "\n".join("\n".join(r) for r in every), any(is_exe(t) for r in every for t in r)
    cands = [ln for ln in lines if all(s in hay for s in needles(ln.words, exe))]   # B1 — 토막이 없는 줄은 맞춰 보지 않는다
    if len(cands) * sum(len(r) for r in every) > MAX_WORK:
        raise TooBig()
    hits = [ln for ln in cands if any(unit_hit(n, r, ln.words) for n, r in units) or any(any_hit(r, ln.words) for r in looses)]
    if grown and grown_hit(every + wides):      # grown.py를 쓰는 명령 — 내장 줄 바로 뒤, 사용자 줄 앞
        n = sum(1 for ln in hits if ln.builtin)
        hits = hits[:n] + [GROWN_LINE] + hits[n:]
    return next((ln for ln in hits if ln.weight == "막음"), hits[0] if hits else None)


# ---------- 막을 목록 읽기 ----------

def home_dir(env):
    """홈 폴더 글(절대 길). HOME → USERPROFILE 차례의 첫 비지 않은 글이 절대 길이 아니면 None."""
    for key in ("HOME", "USERPROFILE"):
        try:
            v = env.get(key)
        except Exception:
            v = None
        if isinstance(v, str) and v != "":
            return v if os.path.isabs(v) else None
    return None


def list_path(home):
    return os.path.join(home, *LIST_PARTS)


def parse_line(text):
    """(Line, None) 또는 (None, 까닭) — 차례대로 보고 첫 걸림의 글."""
    if len(text) > MAX_LINE_CHARS:
        return (None, "줄이 300자를 넘음")
    if any((c < " " and c != "\t") or c == "\x7f" for c in text):
        return (None, "제어 문자가 듦")
    if not text.startswith("- "):
        return (None, '줄이 "- "로 시작하지 않음')
    parts = text[2:].split("|")
    if len(parts) != 5:
        return (None, "칸이 다섯이 아님")
    group, weight = parts[0].strip(), parts[1].strip()
    if group not in ("1", "2", "3", "4", "5"):
        return (None, "묶음이 1–5가 아님")
    if weight not in WEIGHTS:
        return (None, "무게가 막음·묻기가 아님")
    if group == "1" and weight == "묻기":
        return (None, "묶음 1은 막음만 받음")
    words = parts[2].split()
    if words and words[0] != "*":
        words[0] = no_exe(name_of(words[0]))
    if not words or len(words) > MAX_WORDS or any(w == "" for w in words):
        return (None, "꼴이 비었거나 낱말이 8개를 넘음")
    reason = parts[3].strip()
    if not reason or len(reason) > MAX_REASON:
        return (None, "까닭이 비었거나 200자를 넘음")
    seen = parts[4].strip()
    ok = re.fullmatch(r"\d{4}-\d{2}-\d{2}", seen) is not None
    if ok:
        try:
            datetime.date(int(seen[0:4]), int(seen[5:7]), int(seen[8:10]))
        except ValueError:
            ok = False
    if not ok:
        return (None, "본 날이 YYYY-MM-DD 날짜가 아님")
    return (Line(int(group), weight, tuple(words), reason, seen, False), None)


def parse_text(text):
    """(lines 튜플, None) 또는 (None, 까닭) — 글 전체를 줄로 읽는다."""
    pieces = [p[:-1] if p.endswith("\r") else p for p in text.split("\n")]
    if pieces and pieces[-1] == "":
        pieces.pop()
    if len(pieces) > MAX_LINES:
        return (None, "줄이 200개를 넘음")
    out = []
    for n, raw in enumerate(pieces, 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        line, why = parse_line(raw)
        if line is None:
            return (None, "%d째 줄: %s" % (n, why))
        out.append(line)
    return (tuple(out), None)


def read_list(home):
    """("none", ()) · ("ok", (Line, …)) · ("bad", 까닭)."""
    try:
        fd = os.open(list_path(home), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return ("none", ())
    except OSError as e:
        return ("bad", "읽지 못함(%s)" % type(e).__name__)
    try:
        if os.fstat(fd).st_mode & 0o170000 != 0o100000:
            return ("bad", "보통 파일이 아님")
        chunks, got = [], 0
        while got <= MAX_BYTES:
            b = os.read(fd, MAX_BYTES + 1 - got)
            if not b:
                break
            chunks.append(b)
            got += len(b)
    except OSError as e:
        return ("bad", "읽지 못함(%s)" % type(e).__name__)
    finally:
        os.close(fd)
    raw = b"".join(chunks)
    if len(raw) > MAX_BYTES:
        return ("bad", "파일이 32768바이트를 넘음")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ("bad", "UTF-8로 읽히지 않음")
    lines, why = parse_text(text)
    if lines is None:
        return ("bad", why)
    return ("ok", lines)


def builtin_lines():
    return tuple(Line(5, "묻기", tuple(form.split()), why, "", True) for form, why in BUILTINS)


GROWN_LINE = Line(5, "묻기", ("grown.py", "<쓰는 명령>"), "지시가 되는 글을 받거나 더한다 — 사람이 본다", "", True)
GROWN_READ = ("list", "check")


def grown_assign_xargs(r):
    """한 조각에 값의 끝 이름이 `grown.py`인 대입이 있거나, `xargs`와 `grown.py`가 함께 있으면 참(다음 낱말과 무관 — 넓게 묻는 꼴)."""
    names = [name_of(t).lower() for t in r]
    if "xargs" in names and "grown.py" in names:
        return True
    return any(ASSIGN.match(t) and name_of(t.split("=", 1)[1]).lower() == "grown.py" for t in r)


def grown_hit(every):
    """`grown.py`(또는 `-m grown`) 다음 낱말이 있고 읽기 명령(list · check)이 아니면 참 — 낱말 없이 부르는 것은 안내만 찍는다.
    넓게 묻는 꼴 둘을 더한다: 값의 끝 이름이 `grown.py`인 대입 · `xargs`와 `grown.py`가 한 조각에."""
    for r in every:
        if grown_assign_xargs(r):
            return True
        for k, t in enumerate(r):
            if name_of(t).lower() == "grown.py":
                at = k + 1
            elif t == "-m" and k + 1 < len(r) and r[k + 1] == "grown":
                at = k + 2
            elif t == "-mgrown":
                at = k + 1
            else:
                continue
            if at < len(r) and r[at] not in GROWN_READ:
                return True
    return False


# ---------- 찍기 ----------

def verdict(line, mode, skill=False):
    """(결정, 까닭 글). skill: 스킬이 실릴 때 도는 명령(PreSkillShellCommand) — 사람에게 물을 수 없다."""
    form = " ".join(line.words)
    head = BUILTIN_HEAD % (form, line.reason) if line.builtin else HEAD % (form, line.reason, line.seen)
    if line.weight == "막음":
        return ("deny", head + ". " + DENY_TAIL)
    if skill:
        return ("deny", head + ". " + ASK_SKILL_TAIL)
    if mode is None or mode in ASK_MODES:
        return ("ask", head + ". " + ASK_TAIL)
    m = mode if mode in ("auto", "dontAsk") else "알 수 없음"
    return ("deny", head + ". " + ASK_DENIED_TAIL % m)


def answer(decision, reason):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                              "permissionDecisionReason": reason}}) + "\n"


def fail(what, fix):
    sys.stderr.buffer.write((FAIL % (what, fix)).encode("utf-8") + b"\n")
    sys.stderr.buffer.flush()
    return 2


def _out(text):
    sys.stdout.buffer.write(text.encode("ascii"))
    sys.stdout.buffer.flush()


# ---------- 파일 방식 ----------

def guarded(real, home, platform=None):
    """풀린 길 real이 막는 자리(끄는 표식 · 막을 목록 폴더와 그 아래)인가. darwin · win32면 양쪽을 casefold한 뒤 견준다."""
    plat = sys.platform if platform is None else platform
    marker = os.path.realpath(os.path.join(home, MARKER))
    folder = os.path.realpath(os.path.join(home, LIST_PARTS[0], LIST_PARTS[1]))
    if plat in ("darwin", "win32"):
        real, marker, folder = real.casefold(), marker.casefold(), folder.casefold()
    return real == marker or real == folder or real.startswith(folder + os.sep)


ALLOW_NAME = "allow.md"
FILES_DENY_ALLOW = "`%s`는 막는 것을 스스로 푸는 자리다 — 사람이 제 터미널에서 고친다. 시험 명령 · 허락을 적는 길은 doctor.py allow 다"


def allow_place(real, home, platform=None):
    """풀린 길 real이 허락 기록 파일인가. darwin · win32면 양쪽을 casefold한 뒤 견준다."""
    plat = sys.platform if platform is None else platform
    target = os.path.realpath(os.path.join(home, LIST_PARTS[0], LIST_PARTS[1], ALLOW_NAME))
    if plat in ("darwin", "win32"):
        real, target = real.casefold(), target.casefold()
    return real == target


GROWN_PARTS = ("tools", "shelf", "incoming")
GROWN_DENY = "`%s`는 자란 것의 자리다 — 적는 길은 `grown.py`다"


def grown_place(real, home, platform=None):
    """풀린 길 real이 자란 것의 자리(tools · shelf · incoming 폴더와 그 아래)인가. results · 홈 바로 아래 파일은 아니다."""
    plat = sys.platform if platform is None else platform
    folders = [os.path.realpath(os.path.join(home, LIST_PARTS[0], p)) for p in GROWN_PARTS]
    if plat in ("darwin", "win32"):
        real, folders = real.casefold(), [f.casefold() for f in folders]
    return any(real == f or real.startswith(f + os.sep) for f in folders)


def files_main(data, env):
    """파일 방식의 종료 코드(늘 0). 막는 자리면 deny 한 줄을 찍는다."""
    if not isinstance(data, dict):
        return 0
    ti = data.get("tool_input")
    if not isinstance(ti, dict):
        return 0
    path = ti.get("file_path")
    if path is None:
        path = ti.get("notebook_path")
    if not isinstance(path, str) or path == "":
        return 0
    home = home_dir(env)
    if home is None:
        return 0
    if path == "~" or path.startswith("~/"):
        path = home + path[1:]
    if not os.path.isabs(path):
        cwd = data.get("cwd")
        path = os.path.join(cwd if isinstance(cwd, str) and cwd != "" else os.getcwd(), path)
    real = os.path.realpath(path)
    g = guarded(real, home)
    if not g and not grown_place(real, home):
        return 0
    rhome = os.path.realpath(home)
    fall = "~/" + LIST_PARTS[0] + ("/" + LIST_PARTS[1] if g else "")
    shown = "~" + real[len(rhome):].replace(os.sep, "/") if real.startswith(rhome) else fall
    msg = (FILES_DENY_ALLOW if allow_place(real, home) else FILES_DENY) if g else GROWN_DENY
    _out(answer("deny", msg % shown))
    return 0


def _main_files():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
        return files_main(data, os.environ)
    except BaseException:                  # 고장이면 통과 — 파일 방식은 막는 자리만 막는다
        return 0


# ---------- 셸 방식 ----------

def _main_shell():
    try:
        raw = sys.stdin.buffer.read()
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return fail("입력을 읽지 못함", FIX_INPUT)
    if not isinstance(data, dict):
        return fail("입력을 읽지 못함", FIX_INPUT)
    if data.get("tool_name") != "Bash":
        return 0
    ti = data.get("tool_input")
    command = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(command, str):
        return fail("명령 글이 없음", FIX_INPUT)
    mode = data.get("permission_mode")
    home = home_dir(os.environ)
    if home is None:
        return fail("홈 폴더를 찾지 못함", FIX_HOME)
    state, got = read_list(home)
    if state == "bad":
        return fail("막을 목록 " + got, FIX_LIST)
    try:
        hit = decide(builtin_lines() + got, command, grown=True)
    except TooBig:
        return fail("명령이 너무 커서 다 보지 못함", FIX_BIG)
    if hit is None:
        return 0
    decision, reason = verdict(hit, mode, data.get("hook_event_name") == "PreSkillShellCommand")
    _out(answer(decision, reason))
    return 0


def main():
    if sys.argv[-1] == "files":
        return _main_files()
    try:
        return _main_shell()
    except SystemExit:
        raise
    except BaseException as e:             # 고장이면 통과가 아니라 막힌다
        return fail("예기치 못한 오류: %s" % type(e).__name__, FIX_BUG)


if __name__ == "__main__":
    sys.exit(main())
