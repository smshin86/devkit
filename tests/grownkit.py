"""grown.py 시험의 도우미(`test_` 접두사가 아니라 pytest가 모으지 않는다).

가짜 홈 · 가짜 설정 폴더 · 가짜 프로젝트만 만든다. 진짜 홈 · `~/.claude` · `~/.devkit-grow` · 망 · 진짜 `claude`에 닿지 않는다.
"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
GROWN = SCRIPTS / "grown.py"
_MODS = ("grown_under_test", "grown", "conduct", "doctor", "results")


@contextlib.contextmanager
def loaded():
    """grown.py를 새로 들여온다. 끝나면 `sys.path` · `sys.modules`를 되돌린다(형제 모듈을 함수 안에서 들여온 것까지)."""
    saved_path = list(sys.path)
    saved_mods = {k: sys.modules.get(k) for k in _MODS}
    try:
        spec = importlib.util.spec_from_file_location("grown_under_test", str(GROWN))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["grown_under_test"] = mod
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.path[:] = saved_path
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def load_grown():
    """되돌림 없이 한 번 들여온 모듈(스크립트 글만 볼 때)."""
    spec = importlib.util.spec_from_file_location("grown_loaded_once", str(GROWN))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def world(tmp_path):
    """{"home", "cfg", "proj", "env"} — 모두 tmp_path 아래. env는 HOME · CLAUDE_CONFIG_DIR · PATH · PYTHONDONTWRITEBYTECODE뿐."""
    home = Path(tmp_path) / "fakehome"
    cfg = home / ".claude"
    proj = Path(tmp_path) / "workdir"
    for d in (home, cfg, proj):
        d.mkdir(parents=True, exist_ok=True)
    env = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(cfg), "PATH": os.environ.get("PATH", ""),
           "PYTHONDONTWRITEBYTECODE": "1"}
    assert home != Path.home() and cfg != Path.home() / ".claude"
    return {"home": home, "cfg": cfg, "proj": proj, "env": env}


def write_skill(folder, files):
    """files: {상대 길: 글 또는 bytes}. 폴더를 만들고 쓴다. 쓴 폴더(Path)를 돌려준다."""
    folder = Path(folder)
    for rel, data in files.items():
        p = folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return folder


def run(G, argv, w, **kw):
    """G.main(argv, …)을 돌려 (종료 코드, stdout 글)을 돌려준다. stdout은 `io`로 바꿔 끼워 받는다."""
    sink = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n", write_through=True)
    saved = sys.stdout
    sys.stdout = sink
    try:
        kw.setdefault("env", w["env"])
        kw.setdefault("cwd", str(w["proj"]))
        rc = G.main(list(argv), **kw)
    finally:
        sys.stdout = saved
    return rc, sink.buffer.getvalue().decode("utf-8")


SHA_A = "a" * 64
COMMIT_A = "1" * 40


def tool_cells(name="example-notes", when="2026-12-01 09:00:00Z", sort="찾은 스킬", source="example-org/example-notes",
               folder="skills/example-notes", commit=COMMIT_A, sha=SHA_A, installs="1200", lic="LICENSE", state="씀"):
    if sort == "만든 스킬":
        source = folder = commit = installs = lic = "-"
    return (when, name, sort, source, folder, commit, sha, installs, lic, state)


def row_cells(when="2026-12-01 09:00:00Z", at="줄 2", tool="example-notes", state="씀", why="-"):
    return (when, at, tool, state, why)


def put_list(w, which, lines):
    """가짜 홈의 tools.md · rows.md에 줄(글)들을 그대로 쓴다."""
    p = Path(w["home"]) / ".devkit-grow" / "tools" / which
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(l + "\n" for l in lines), encoding="utf-8")
    return p


# ---------- 시험용 git 원본 ----------

ORIGIN_LICENSE = "MIT License\n\n지어낸 시험용 글\n"
ORIGIN_SUBMODULE = "skills/example-notes/example-sub"


def git_test_env(tmp_path):
    """시험이 원본을 만들 때 쓰는 git 환경(진짜 홈 · 사용자 설정에 닿지 않는다)."""
    cfg = Path(tmp_path) / "git-test-config"
    if not cfg.exists():
        cfg.write_text("", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_GLOBAL": str(cfg), "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "example", "GIT_AUTHOR_EMAIL": "example@example.invalid",
                "GIT_COMMITTER_NAME": "example", "GIT_COMMITTER_EMAIL": "example@example.invalid", "GIT_TERMINAL_PROMPT": "0"})
    return env


def _git(tmp_path, *args):
    r = subprocess.run(["git"] + list(args), env=git_test_env(tmp_path), stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.decode("utf-8").strip()


def _origin_paths(tmp_path, source):
    base = Path(tmp_path) / "origins"
    return base, base / (source + ".git"), Path(tmp_path) / "origin-work" / source


def _commit(tmp_path, gd, work, files, exec_paths, links, submodule, root_files, delete):
    for rel in delete:
        (work / rel).unlink()
    allf = dict(root_files if root_files is not None else {"LICENSE": ORIGIN_LICENSE})
    allf.update(files)
    for rel, data in allf.items():
        p = work / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    for rel in exec_paths:
        os.chmod(str(work / rel), 0o755)
    for rel, target in links:
        p = work / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, str(p))
    g = ["-c", "core.bare=false", "--git-dir", str(gd), "--work-tree", str(work)]
    _git(tmp_path, *(g + ["add", "-A"]))
    if submodule:
        path = ORIGIN_SUBMODULE if submodule is True else submodule
        _git(tmp_path, *(g + ["update-index", "--add", "--cacheinfo", "160000,%s,%s" % ("2" * 40, path)]))
    _git(tmp_path, *(g + ["commit", "-q", "-m", "example"]))
    return _git(tmp_path, "--git-dir", str(gd), "rev-parse", "HEAD")


def origin(tmp_path, source, files, exec_paths=(), links=(), submodule=False, root_files=None, any_sha=True):
    """`<tmp>/origins/<source>.git`에 시험용 원본을 만든다 → (base_url, 첫 커밋). files = {저장소 안 길: 글 또는 bytes}.

    root_files가 None이면 뿌리에 LICENSE를 둔다({}면 뿌리 파일 없음). links = [(길, 가리키는 곳)]. submodule은 True(고정 자리) 또는 길."""
    base, gd, work = _origin_paths(tmp_path, source)
    gd.parent.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(gd))
    _git(tmp_path, "config", "--file", str(gd / "config"), "uploadpack.allowAnySHA1InWant", "true" if any_sha else "false")
    commit = _commit(tmp_path, gd, work, files, exec_paths, links, submodule, root_files, ())
    return "file://" + str(base) + "/", commit


def origin_add(tmp_path, source, files, delete=(), exec_paths=()):
    """이미 있는 원본에 커밋 하나를 더한다 → 새 커밋."""
    _base, gd, work = _origin_paths(tmp_path, source)
    return _commit(tmp_path, gd, work, files, exec_paths, (), False, {}, delete)


def git_wrapper(tmp_path, mode="record"):
    """`git=`에 넘길 가짜: 받은 인자를 JSON 한 줄씩 기록하고 진짜 git으로 넘긴다. mode `no-depth`면 `--depth`가 든 부름은 1로 끝낸다.
    → (argv 머리, 기록 파일 길)."""
    script = Path(tmp_path) / "git_wrapper.py"
    log = Path(tmp_path) / "git_wrapper.log"
    script.write_text(
        "import json, os, sys\n"
        "log, mode, args = sys.argv[1], sys.argv[2], sys.argv[3:]\n"
        "with open(log, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps({'args': args, 'cwd': os.getcwd()}) + '\\n')\n"
        "if mode == 'no-depth' and '--depth' in args:\n"
        "    sys.exit(1)\n"
        "os.execvp('git', ['git'] + args)\n", encoding="utf-8")
    return [sys.executable, "-B", str(script), str(log), mode], log


def git_calls(log):
    """기록 파일의 부름들 → [(하위 명령, 인자 목록 · `-c`와 `--git-dir`를 뺀 것)]."""
    out = []
    if not Path(log).exists():
        return out
    for line in Path(log).read_text(encoding="utf-8").splitlines():
        args = json.loads(line)["args"]
        rest, i = [], 0
        while i < len(args):
            if args[i] in ("-c", "--git-dir"):
                i += 2
                continue
            rest.append(args[i])
            i += 1
        out.append((rest[0], rest[1:]))
    return out


# ---------- 가짜 claude ----------

def fake_claude(tmp_path, w, fail=()):
    """`claude=`에 넘길 가짜 → argv 머리. 받은 인자와 cwd를 JSON 한 줄씩 `<tmp>/claude_calls.log`에 적고,
    마켓 등록 파일 · 깔린 기록 · 그 프로젝트의 로컬 설정만 쓴다(진짜 설정 폴더 · 홈에 닿지 않는다).
    `fail`에 든 하위 명령(`marketplace add` · `install` · `update` · `enable` · `disable`)은 아무것도 쓰지 않고 1로 끝난다."""
    script = Path(tmp_path) / "fake_claude.py"
    state = Path(tmp_path) / "fake_claude_state.json"
    state.write_text(json.dumps({"cfg": str(w["cfg"]), "log": str(Path(tmp_path) / "claude_calls.log"), "fail": list(fail),
                                 "tools": str(Path(w["home"]) / ".devkit-grow" / "tools" / "tools.md")}), encoding="utf-8")
    script.write_text(
        "import json, os, sys\n"
        "state = json.load(open(sys.argv[1], encoding='utf-8'))\n"
        "args = sys.argv[2:]\n"
        "with open(state['log'], 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps({'args': args, 'cwd': os.getcwd(), 'tools_md': os.path.exists(state['tools'])}) + '\\n')\n"
        "key = ' '.join(args[1:3]) if args[1:2] == ['marketplace'] else (args[1] if len(args) > 1 else '')\n"
        "if key in state['fail']:\n"
        "    sys.exit(1)\n"
        "cwd = os.getcwd()\n"
        "pdir = os.path.join(state['cfg'], 'plugins')\n"
        "settings = os.path.join(cwd, '.claude', 'settings.local.json')\n"
        "def load(p, default):\n"
        "    try:\n"
        "        with open(p, encoding='utf-8') as f:\n"
        "            return json.load(f)\n"
        "    except FileNotFoundError:\n"
        "        return default\n"
        "def save(p, obj):\n"
        "    os.makedirs(os.path.dirname(p), exist_ok=True)\n"
        "    with open(p, 'w', encoding='utf-8') as f:\n"
        "        json.dump(obj, f)\n"
        "if key == 'marketplace add':\n"
        "    path = args[3]\n"
        "    km = load(os.path.join(pdir, 'known_marketplaces.json'), {})\n"
        "    km['devkit-shelf'] = {'source': {'source': 'directory', 'path': path}, 'installLocation': path}\n"
        "    save(os.path.join(pdir, 'known_marketplaces.json'), km)\n"
        "    s = load(settings, {})\n"
        "    s.setdefault('extraKnownMarketplaces', {})['devkit-shelf'] = {'source': {'source': 'directory', 'path': path}}\n"
        "    save(settings, s)\n"
        "elif key == 'install':\n"
        "    ip = load(os.path.join(pdir, 'installed_plugins.json'), {'version': 2, 'plugins': {}})\n"
        "    recs = ip['plugins'].setdefault(args[2], [])\n"
        "    recs[:] = [r for r in recs if not (r.get('scope') == 'local' and r.get('projectPath') == cwd)]\n"
        "    recs.append({'scope': 'local', 'projectPath': cwd, 'installPath': os.path.join(pdir, 'cache', args[2]), 'version': '0.0.1'})\n"
        "    save(os.path.join(pdir, 'installed_plugins.json'), ip)\n"
        "    s = load(settings, {})\n"
        "    s.setdefault('enabledPlugins', {})[args[2]] = True\n"
        "    save(settings, s)\n"
        "elif key in ('enable', 'disable'):\n"
        "    s = load(settings, {})\n"
        "    s.setdefault('enabledPlugins', {})[args[2]] = key == 'enable'\n"
        "    save(settings, s)\n", encoding="utf-8")
    return [sys.executable, "-B", str(script), str(state)]


def claude_fail(claude, fail):
    """이미 만든 가짜의 `fail` 목록을 바꾼다."""
    p = Path(claude[3])
    data = json.loads(p.read_text(encoding="utf-8"))
    data["fail"] = list(fail)
    p.write_text(json.dumps(data), encoding="utf-8")


def claude_calls(tmp_path):
    """→ [(인자 목록, cwd)] — 가짜 claude가 받은 부름들."""
    log = Path(tmp_path) / "claude_calls.log"
    if not log.exists():
        return []
    out = []
    for line in log.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        out.append((d["args"], d["cwd"]))
    return out


def claude_records(tmp_path):
    """→ [{"args", "cwd", "tools_md"}] — 부름마다, 그 부름이 들어온 순간 tools.md가 있었는지까지."""
    log = Path(tmp_path) / "claude_calls.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def read_json_file(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
