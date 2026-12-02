#!/usr/bin/env python3
"""devkit을 Claude Code에 깐다. (Codex에는 --codex-note로 규칙 한 장만 넣는다.)

켤 프로젝트 폴더에서 친다:
    python3 <devkit>/kit/install.py                 그 프로젝트에만 · 나만(local) 깔기 — 다시 치면 새 판으로 바꿔 깐다
    python3 <devkit>/kit/install.py --scope user    이 PC 전체에 깔기(project는 함께 쓰는 사람에게도 간다)
    python3 <devkit>/kit/install.py --whole-repo    더 큰 저장소의 하위 폴더에서, 저장소 전체에 켜는 줄 알고 깔 때
    python3 <devkit>/kit/install.py --codex-note    깔고, Codex의 AGENTS.md에 규칙 한 장을 넣기
    python3 <devkit>/kit/install.py --remove        그 범위에서 지우기(넣어 둔 규칙 한 장도 같이 지운다 · 마켓 등록은 남긴다)
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
NAME = "devkit@devkit"
RULES = Path(HERE) / "rules.md"

# 규칙 한 장: 표시 줄 둘 사이에 rules.md의 줄을 그대로 넣는다.
NOTE_BEGIN = "<!-- devkit:begin -->"
NOTE_END = "<!-- devkit:end -->"

SCOPES = ("user", "project", "local")
SCOPE_TEXT = {"local": "이 폴더의 프로젝트에만 · 나만", "project": "이 폴더의 프로젝트에 · 함께 쓰는 사람에게도", "user": "이 PC 전체"}


def parse_args(args):
    """(mode, scope, whole) 또는 None. mode는 "install" | "note" | "remove". --scope와 값은 두 낱말, 앞뒤 어디든, 기본 local.
    --whole-repo는 값을 받지 않고 자리 상관없이 정확히 한 번만 — 두 번 이상이면 None."""
    rest = list(args)
    scope = "local"
    whole = False
    if "--whole-repo" in rest:
        if rest.count("--whole-repo") != 1:
            return None
        rest.remove("--whole-repo")
        whole = True
    if "--scope" in rest:
        i = rest.index("--scope")
        if rest.count("--scope") != 1 or i + 1 >= len(rest) or rest[i + 1] not in SCOPES:
            return None
        scope = rest[i + 1]
        del rest[i:i + 2]
    modes = {(): "install", ("--codex-note",): "note", ("--remove",): "remove"}
    mode = modes.get(tuple(rest))
    return None if mode is None else (mode, scope, whole)


def claude_remove(scope):
    """그 범위의 기록만 지운다. 마켓 등록은 다른 프로젝트가 쓸 수 있어 남긴다."""
    return [["plugin", "uninstall", NAME, "--scope", scope]]


def claude_install(scope):
    """마켓에 넣고(이미 있으면 그대로) 깔고 새 판으로 맞춘다. 아무것도 지우지 않는다."""
    return [["plugin", "marketplace", "add", HERE, "--scope", scope],
            ["plugin", "install", NAME, "--scope", scope],
            ["plugin", "update", NAME, "--scope", scope]]


def home_dir():
    return os.environ.get("HOME") or os.path.expanduser("~")


def _tilde(p):
    """홈(realpath) 자체면 ~, 그 아래 길이면 ~/… 로 줄여 찍는다. 아니면 그대로."""
    p = str(p)
    home = os.path.realpath(home_dir()).rstrip(os.sep)
    if home and p == home:
        return "~"
    if p.startswith(home + os.sep):
        return "~" + p[len(home):]
    return p


def _load_conduct():
    """scripts/conduct.py를 들여온 모듈. 못 들여오면(어떤 Exception이든) None. 바이트코드 폴더를 만들지 않는다."""
    sys.dont_write_bytecode = True
    scripts = str(Path(HERE) / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    try:
        import conduct
        return conduct
    except Exception:
        return None


def where_written(scope, base):
    """끝 안내의 「적힌 곳」 글. base는 설정이 실제로 적히는 폴더(git 저장소 맨 위, 없으면 지금 폴더). 홈 아래 폴더는 ~/… 로 줄여 찍는다."""
    if scope == "user":
        return "이 PC 전체 설정"
    return f"{_tilde(base)}/.claude/" + ("settings.json" if scope == "project" else "settings.local.json")


def run(exe, args):
    try:
        done = subprocess.run([exe] + args, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    return done.returncode == 0, (done.stdout + done.stderr).strip()


def codex_home():
    """Codex 설정 폴더. CODEX_HOME이 비어 있지 않으면 그것, 아니면 ~/.codex."""
    value = os.environ.get("CODEX_HOME", "")
    return Path(value) if value else Path.home() / ".codex"


def rules_lines():
    """rules.md의 줄들(줄 끝을 뗀 bytes). 못 읽으면 OSError."""
    return RULES.read_bytes().splitlines()


def _find_block(data, body):
    """바이트에서 우리 규칙 한 장 블록을 찾는다.
    돌려주는 값: ("none", 0, 0) 표시가 없음 / ("ok", 시작 줄, 끝 줄) 표시 사이가 body 그대로 / ("broken", 0, 0) 손댄 흔적."""
    lines = data.splitlines(keepends=True)
    begins = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == NOTE_BEGIN.encode("ascii")]
    ends = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == NOTE_END.encode("ascii")]
    if not begins and not ends:
        return "none", 0, 0
    if len(begins) == 1 and len(ends) == 1 and ends[0] > begins[0]:
        inside = [line.rstrip(b"\r\n") for line in lines[begins[0] + 1:ends[0]]]
        if inside == list(body):
            return "ok", begins[0], ends[0]
    return "broken", 0, 0


def add_note(path, body):
    """규칙 한 장을 파일 끝에 넣는다. "added" | "present"(이미 있음, 그대로) | "broken"(표시 사이가 달라 그대로)."""
    path = Path(path)
    data = path.read_bytes() if path.exists() else b""
    kind, _, _ = _find_block(data, body)
    if kind == "ok":
        return "present"
    if kind == "broken":
        return "broken"
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    if data and not data.endswith(b"\n"):
        data += eol
    note = NOTE_BEGIN.encode("ascii") + eol
    for line in body:
        note += line + eol
    note += NOTE_END.encode("ascii") + eol
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data + note)
    return "added"


def remove_note(path, body):
    """표시 사이가 body와 바이트로 같을 때만 블록을 지운다. "removed" | "absent" | "broken"(그대로)."""
    path = Path(path)
    if not path.is_file():
        return "absent"
    data = path.read_bytes()
    kind, start, end = _find_block(data, body)
    if kind == "none":
        return "absent"
    if kind == "broken":
        return "broken"
    lines = data.splitlines(keepends=True)
    path.write_bytes(b"".join(lines[:start] + lines[end + 1:]))
    return "removed"


def _broken_message(path):
    return f"Codex: {path} 의 devkit 표시 사이 글이 지금 규칙 한 장과 달라 손대지 않았습니다. 직접 확인해 주세요."


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:] if argv is None else list(argv)
    parsed = parse_args(args)
    if parsed is None:
        print(__doc__)
        return 1
    mode, scope, whole = parsed
    remove_only = mode == "remove"
    want_note = mode == "note"
    c = _load_conduct()
    if c is None and not remove_only:
        print(f"{Path(HERE) / 'scripts' / 'conduct.py'} 를 읽지 못해 깔지 않았습니다. devkit 폴더를 다시 받아 주세요.")
        return 1
    cwd = os.path.realpath(os.getcwd())
    top = c.git_top(cwd) if c else None
    base = str(top) if top else cwd
    if not remove_only and scope != "user":
        if c.home_or_above(cwd, home_dir()):
            # 홈에서 프로젝트 범위로 깔면 PC 전체가 켜지는 것과 같다
            print("홈 폴더에서는 프로젝트 범위로 깔지 않습니다 — 프로젝트 폴더에서 치세요.")
            return 1
        if c.home_or_above(base, home_dir()):
            # 홈이 git 저장소인 PC — 설정이 홈의 .claude/ 에 적힌다
            print("\n".join(["홈 폴더가 git 저장소라 깔지 않았습니다.",
                             f"지금 폴더: {_tilde(cwd)}",
                             "여기서 깔면 설정이 홈 폴더의 .claude/ 에 적혀 이 PC의 다른 프로젝트에서 연 대화에도 devkit이 켜집니다.",
                             "이 폴더에서만 쓰려면: 이 폴더가 제 git 저장소여야 합니다.",
                             "PC 전체에 켜려면: --scope user 로 칩니다."]))
            return 1
        if top and base != cwd and not whole:
            name = "settings.json" if scope == "project" else "settings.local.json"
            lines = ["이 폴더는 더 큰 git 저장소의 하위 폴더라 깔지 않았습니다.",
                     f"지금 폴더: {_tilde(cwd)}",
                     f"git 저장소 맨 위: {_tilde(base)}",
                     f"여기서 깔면 설정이 {_tilde(base)}/.claude/{name} 에 적히고, 그 저장소 아래 다른 프로젝트 폴더에서 연 대화에도 devkit이 켜집니다(제 git 저장소인 하위 폴더는 빼고)."]
            if scope == "project":
                lines.append("그 설정 파일은 저장소에 올라가므로 함께 쓰는 사람에게도 켜집니다.")
            lines += ["이 폴더에서만 쓰려면: 이 폴더가 제 git 저장소여야 합니다. 바깥 저장소가 이 폴더의 파일을 이미 올려 두었다면 여기서 git init 을 하지 마세요(저장소가 겹칩니다) — 그때는 아래 길뿐입니다.",
                      "저장소 전체에 켜는 줄 알고 깔려면: 같은 명령에 --whole-repo 를 붙여 다시 칩니다.",
                      "어느 길로 갈지는 사람이 고릅니다 — AI 도구가 이 글을 받았다면 --whole-repo 를 스스로 붙이지 말고 이 글을 사용자에게 그대로 보입니다.",
                      "앞 판으로 이 폴더에서 이미 깔았다면 그 설치는 그대로 켜져 있습니다 — 끄려면 이 폴더에서 같은 범위로 --remove 를 칩니다."]
            print("\n".join(lines))
            return 1
    failed = False
    if not remove_only and not RULES.is_file():
        # 규칙 한 장이 없으면 깔아도 대화 시작 때 아무것도 읽히지 않는다 — 깔았다고 말하지 않는다
        print(f"{RULES} 가 없어 깔지 않았습니다. devkit 폴더를 다시 받아 주세요.")
        return 1
    claude = shutil.which("claude")
    codex = shutil.which("codex")
    claude_ok = False
    note_ok = False
    if claude:
        if remove_only:
            ok, out = run(claude, claude_remove(scope)[0])
            if ok:
                print("Claude Code: 지웠습니다.")
                print(f"설정에서 뺀 곳: {where_written(scope, base)}")
            else:
                print(f"Claude Code: 지운 것이 없습니다. 깔려 있지 않았거나 지우지 못했습니다.\n{out}")
            print("마켓 등록은 남겨 둡니다(다른 프로젝트가 쓰고 있을 수 있습니다). "
                  "이 PC에서 devkit을 다 지우려면: `claude plugin marketplace remove devkit` — 모든 프로젝트의 devkit이 함께 빠집니다.")
        else:
            for a in claude_install(scope):
                ok, out = run(claude, a)
                if not ok:
                    failed = True
                    print(f"Claude Code: 깔지 못했습니다. (claude {' '.join(a)})\n{out}")
                    break
            else:
                print("Claude Code: 깔았습니다.")
                print(f"범위: {scope} — {SCOPE_TEXT[scope]}")
                if whole and top and str(top) != cwd:
                    print("넓게 켬: 이 저장소 아래 모든 폴더(--whole-repo)")
                print(f"적힌 곳: {where_written(scope, base)}")
                claude_ok = True
    else:
        print("Claude Code: claude 명령을 찾지 못해 건너뜁니다.")
    agents = codex_home() / "AGENTS.md"
    if remove_only or (want_note and codex):
        try:
            body = rules_lines()
        except OSError:
            print("Codex: rules.md를 읽지 못해 AGENTS.md를 건드리지 않았습니다.")
            failed = True
            body = None
        try:
            status = None if body is None else (remove_note(agents, body) if remove_only else add_note(agents, body))
        except OSError as error:
            print(f"Codex: {agents} 를 읽거나 쓰지 못했습니다. ({error})")
            failed = True
            status = None
        if status is not None:
            if remove_only:
                if status == "removed":
                    print(f"Codex: {agents} 에서 devkit 규칙 한 장을 지웠습니다.")
                elif status == "broken":
                    print(_broken_message(agents))
                    failed = True
            else:
                if status == "added":
                    print(f"Codex: {agents} 에 devkit 규칙 한 장을 넣었습니다.")
                    note_ok = True
                elif status == "present":
                    print(f"Codex: {agents} 에 devkit 규칙 한 장이 이미 있습니다.")
                    note_ok = True
                else:
                    print(_broken_message(agents))
                    failed = True
    elif want_note:
        print("Codex: codex 명령을 찾지 못해 AGENTS.md에 넣지 않았습니다.")
    if not claude and not codex and not remove_only:
        print("Claude Code도 Codex도 찾지 못했습니다. 둘 중 하나를 먼저 설치해 주세요.")
        return 1
    if not remove_only and not failed:
        if claude_ok or note_ok:
            print("새 대화를 열면 적용됩니다. 따로 부를 필요 없이 평소처럼 요청하면 됩니다.")
        if claude_ok:
            print("새 대화에서 `devkit:doctor`를 한 번 돌리면 도구를 맞춥니다.")
        if mode == "install" and codex:
            print(f"Codex에서도 쓰려면 python3 {HERE}/install.py --codex-note{' --whole-repo' if whole else ''} 로 규칙 한 장을 Codex의 AGENTS.md에 넣습니다.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
