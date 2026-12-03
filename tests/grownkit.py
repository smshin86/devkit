"""grown.py 시험의 도우미(`test_` 접두사가 아니라 pytest가 모으지 않는다).

가짜 홈 · 가짜 설정 폴더 · 가짜 프로젝트만 만든다. 진짜 홈 · `~/.claude` · `~/.devkit-grow` · 망 · 진짜 `claude`에 닿지 않는다.
"""
import contextlib
import importlib.util
import io
import os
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
