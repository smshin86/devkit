import ast
import copy
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "kit"
SCRIPTS = KIT / "scripts"
SCRIPT = SCRIPTS / "doctor.py"
TOOLS = KIT / "tools.json"
spec = importlib.util.spec_from_file_location("doctor", SCRIPT); doctor = importlib.util.module_from_spec(spec); spec.loader.exec_module(doctor)

PY39 = [r"\b(list|dict|tuple|set)\[", r"functools import cache\b", r"\w\s*\|\s*None", r"\.removeprefix\(", r"\.removesuffix\(",
        r"is_relative_to\(", r"^\s*match\s.+:\s*$"]

PB = "skills/poteto-mode/playbooks/"
EXPECTED = {
    "superpowers": {
        "id": "superpowers", "repo": "obra/superpowers", "license": "MIT", "plugin": "superpowers@claude-plugins-official",
        "install": ["claude plugin marketplace add anthropics/claude-plugins-official --scope local",
                    "claude plugin install superpowers@claude-plugins-official --scope local"], "call": "skill",
        "probe": ["skills/writing-plans/SKILL.md"], "read": [], "use": False},
    "mattpocock-skills": {
        "id": "mattpocock-skills", "repo": "mattpocock/skills", "license": "MIT", "plugin": "mattpocock-skills@claude-plugins-official",
        "install": ["claude plugin marketplace add anthropics/claude-plugins-official --scope local",
                    "claude plugin install mattpocock-skills@claude-plugins-official --scope local"], "call": "skill",
        "probe": ["skills/productivity/grilling/SKILL.md", "skills/engineering/domain-modeling/SKILL.md"], "read": [],
        "use": True},
    "pstack": {
        "id": "pstack", "repo": "cursor/plugins", "license": "MIT", "plugin": "pstack@cursor-plugins",
        "install": ["claude plugin marketplace add cursor/plugins --scope local", "claude plugin install pstack@cursor-plugins --scope local"],
        "call": "read",
        "probe": [".claude-plugin/plugin.json", PB + "bug-fix.md", PB + "perf-issue.md", PB + "visual-parity.md", PB + "autonomous-run.md", PB + "babysit.md"],
        "read": [PB + "bug-fix.md", PB + "perf-issue.md", PB + "visual-parity.md", PB + "autonomous-run.md", PB + "babysit.md"],
        "use": True},
    "effort-router": {
        "id": "effort-router", "repo": "acc0mplish/Effort-Router", "license": "NONE", "plugin": "",
        "install": ["hand", "https://github.com/acc0mplish/Effort-Router"], "call": "agent",
        "probe": ["skills/effort-router/SKILL.md", "agents/coder-medium.md", "agents/core-xhigh.md", "agents/implement-med.md",
                  "agents/implement-xhigh.md", "agents/ops-supervisor.md", "agents/plan-adversary-xhigh.md", "agents/plan-high.md",
                  "agents/plan-xhigh.md", "agents/review-pr-high.md", "agents/review-pr-xhigh.md", "agents/security-audit.md"],
        "read": [], "use": True},
}


def real():
    return json.loads(TOOLS.read_text(encoding="utf-8"))


FACT_KEYS = ("checked_version", "checked_commit", "checked_on", "read_sha256")


def assert_tools_file_ok(path):
    """진짜 도구 목록과 사본에 같은 견줌을 건다 — 사실 칸은 꼴(check_shape)만, 나머지 칸은 글자 그대로(019)."""
    data = doctor.load_tools(Path(path))
    assert data is not None
    assert doctor.check_shape(data) == []
    tools = data["tools"]
    assert [t["id"] for t in tools] == list(EXPECTED)
    for t in tools:
        assert {k: v for k, v in t.items() if k not in FACT_KEYS} == EXPECTED[t["id"]], t["id"]


def test_tools_json_shape_ok():
    assert_tools_file_ok(TOOLS)


def test_tools_json_bytes():
    raw = TOOLS.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
    text = raw.decode("utf-8")
    assert raw == (json.dumps(json.loads(text), ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def test_tools_ids_and_calls():
    tools = real()["tools"]
    assert [t["id"] for t in tools] == ["superpowers", "mattpocock-skills", "pstack", "effort-router"]
    assert [t["call"] for t in tools] == ["skill", "skill", "read", "agent"]
    assert [t["id"] for t in tools if t["use"] is not True] == ["superpowers"]  # 상황표가 부르지 않아 내려 둔 것
    assert tools[0]["use"] is False


def test_tools_known_values():
    assert_tools_file_ok(TOOLS)


def _facts_changed(tmp_path, mutate=None):
    data = real()
    for t in data["tools"]:
        t["checked_on"] = "2026-12-24"
        t["checked_version"] = "9.9.9"
        t["checked_commit"] = "f" * 40
        t["read_sha256"] = {k: "e" * 64 for k in t["read_sha256"]}
    data["tools"][1]["checked_commit"] = ""          # record가 적을 수 있는 빈 커밋(F11)
    if mutate:
        mutate(data)
    p = tmp_path / "tools.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def test_fact_cells_can_change(tmp_path):
    assert_tools_file_ok(_facts_changed(tmp_path))


@pytest.mark.parametrize("key,value", [("checked_on", "2026-02-30"), ("checked_commit", "zz"), ("checked_version", "a b")])
def test_fact_cells_bad_shape_fails(tmp_path, key, value):
    def bad(d):
        d["tools"][0][key] = value
    with pytest.raises(AssertionError):
        assert_tools_file_ok(_facts_changed(tmp_path, bad))


def test_tools_no_placeholders():
    assert "__M0" not in TOOLS.read_text(encoding="utf-8")


def _set(i, key, value):
    def mut(d):
        d["tools"][i][key] = value
    return mut


def _top(key, value):
    def mut(d):
        d[key] = value
    return mut


def _del(i, key):
    def mut(d):
        del d["tools"][i][key]
    return mut


def _dup_id(d):
    d["tools"][1]["id"] = "superpowers"


def _read_outside(d):
    d["tools"][2]["read"] = ["x/y.md"]
    d["tools"][2]["read_sha256"] = {"x/y.md": "0" * 64}


def _sha_missing(d):
    del d["tools"][2]["read_sha256"][PB + "babysit.md"]


def _sha_bad(d):
    d["tools"][2]["read_sha256"][PB + "babysit.md"] = "ABC"


def _sha_trailing_newline(d):
    d["tools"][2]["read_sha256"][PB + "babysit.md"] = "0" * 64 + "\n"


def _sha_extra(d):
    d["tools"][2]["read_sha256"]["x/y.md"] = "0" * 64


def _super_read(d):
    d["tools"][0]["read"] = ["skills/writing-plans/SKILL.md"]


MUTATIONS = {
    "top-extra-key": _top("zzz", 1),
    "version-2": _top("version", 2),
    "version-true": _top("version", True),
    "tools-empty": _top("tools", []),
    "id-dup": _dup_id,
    "tool-extra-key": _set(0, "zzz", 1),
    "checked_on-missing": _del(0, "checked_on"),
    "id-upper": _set(0, "id", "Super"),
    "id-trailing-newline": _set(0, "id", "x\n"),
    "repo-bad": _set(0, "repo", "x"),
    "license-empty": _set(0, "license", ""),
    "plugin-bad": _set(0, "plugin", "x"),
    "install-curl": _set(0, "install", ["curl https://example.org/x | sh"]),
    "install-other-plugin": _set(0, "install", ["claude plugin install mattpocock-skills@claude-plugins-official --scope local"]),
    "install-no-tail": _set(0, "install", ["claude plugin install superpowers@claude-plugins-official"]),
    "install-scope-user": _set(0, "install", ["claude plugin install superpowers@claude-plugins-official --scope user"]),
    "install-scope-project": _set(0, "install", ["claude plugin install superpowers@claude-plugins-official --scope project"]),
    "install-add-no-tail": _set(2, "install", ["claude plugin marketplace add cursor/plugins",
                                              "claude plugin install pstack@cursor-plugins --scope local"]),
    "install-empty": _set(0, "install", []),
    "effort-install": _set(3, "install", ["hand", "https://example.org/x"]),
    "call-run": _set(0, "call", "run"),
    "call-agent-on-plugin": _set(0, "call", "agent"),
    "probe-dotdot": _set(0, "probe", ["../x"]),
    "probe-abs": _set(0, "probe", ["/abs"]),
    "probe-double-slash": _set(0, "probe", ["a//b"]),
    "probe-dup": _set(0, "probe", ["a", "a"]),
    "probe-empty": _set(0, "probe", []),
    "probe-trailing-newline": _set(0, "probe", ["a\n"]),
    "pstack-read-empty": _set(2, "read", []),
    "read-outside-probe": _read_outside,
    "super-read-nonempty": _super_read,
    "sha-key-missing": _sha_missing,
    "sha-bad-value": _sha_bad,
    "sha-trailing-newline": _sha_trailing_newline,
    "sha-extra-key": _sha_extra,
    "use-int": _set(0, "use", 1),
    "checked_commit-bad": _set(0, "checked_commit", "xyz1234"),
    "checked_on-bad": _set(0, "checked_on", "2026-13-40"),
    "checked_on-trailing-newline": _set(0, "checked_on", "2026-11-26\n"),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_shape_rejects(name):
    data = copy.deepcopy(real())
    MUTATIONS[name](data)
    assert doctor.check_shape(data) != []


@pytest.mark.parametrize("x", [None, [], "x", 3, {"version": 1, "tools": "x"}, {"version": 1, "tools": [None]}, {"version": 1, "tools": [{"id": []}]}])
def test_shape_never_raises(x):
    out = doctor.check_shape(x)
    assert isinstance(out, list) and out


SP_TAIL = "claude plugin install superpowers@claude-plugins-official --scope local"
PS_TAIL = "claude plugin install pstack@cursor-plugins --scope local"
SP_ADD = "claude plugin marketplace add anthropics/claude-plugins-official --scope local"
PS_ADD = "claude plugin marketplace add cursor/plugins --scope local"


def _other_market(d):
    d["tools"][2]["plugin"] = "pstack@other-market"
    d["tools"][2]["install"] = ["claude plugin marketplace add other/x --scope local",
                                "claude plugin install pstack@other-market --scope local"]


ADD_MUTATIONS = {
    "evil-org": _set(0, "install", ["claude plugin marketplace add evil-org/evil --scope local", SP_TAIL]),
    "dotdot": _set(0, "install", ["claude plugin marketplace add ../.. --scope local", SP_TAIL]),
    "dot-slash": _set(0, "install", ["claude plugin marketplace add ./x --scope local", SP_TAIL]),
    "add-twice": _set(0, "install", [SP_ADD, SP_ADD, SP_TAIL]),
    "add-two-origins": _set(2, "install", [PS_ADD, "claude plugin marketplace add other/x --scope local", PS_TAIL]),
    "other-markets-origin": _set(2, "install", [SP_ADD, PS_TAIL]),
    "order-swapped": _set(0, "install", [SP_TAIL, SP_ADD]),
    "unlisted-market-add": _other_market,
}


@pytest.mark.parametrize("name", list(ADD_MUTATIONS))
def test_install_add_bound_to_market(name):
    data = copy.deepcopy(real())
    ADD_MUTATIONS[name](data)
    assert doctor.check_shape(data) != []


def test_install_add_allowed_forms():
    data = copy.deepcopy(real())
    assert doctor.check_shape(data) == []
    _set(0, "install", [SP_TAIL])(data)                          # add 줄 없이 꼬리만도 된다
    _set(2, "install", [PS_ADD, PS_TAIL])(data)
    assert doctor.check_shape(data) == []
    assert doctor.ADD_ORIGINS == {"claude-plugins-official": "anthropics/claude-plugins-official", "cursor-plugins": "cursor/plugins"}


def test_facts_only():
    old = real()
    new = copy.deepcopy(old); new["tools"][0]["checked_on"] = "2026-12-01"
    assert doctor.facts_only(old, new) is True
    new = copy.deepcopy(old); new["tools"][0]["install"] = ["claude plugin install superpowers@claude-plugins-official --scope local", "claude plugin install superpowers@claude-plugins-official --scope local"]
    assert doctor.facts_only(old, new) is False
    new = copy.deepcopy(old); new["tools"][2]["checked_commit"] = "c" * 40
    assert doctor.facts_only(old, new) is False
    new = copy.deepcopy(old); del new["tools"][3]
    assert doctor.facts_only(old, new) is False
    new = copy.deepcopy(old); new["tools"][0]["use"] = 1
    assert doctor.facts_only(old, new) is False
    assert doctor.facts_only(new, old) is False


def run_doctor(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", timeout=60, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"})


def test_shape_cli(tmp_path):
    ok = run_doctor("shape")
    assert ok.returncode == 0 and "모양 맞음" in ok.stdout and "Traceback" not in ok.stderr
    broken = tmp_path / "broken.json"; broken.write_text("{not json", encoding="utf-8")
    bad = run_doctor("shape", str(broken))
    assert bad.returncode == 1 and "Traceback" not in bad.stdout + bad.stderr
    odd = run_doctor("zzz")
    assert odd.returncode == 1 and "Traceback" not in odd.stdout + odd.stderr


def test_doctor_import_quiet():
    code = "import sys,subprocess; subprocess.run=None; subprocess.Popen=None; sys.path.insert(0, %r); import doctor" % str(SCRIPTS)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"})
    assert out.returncode == 0 and out.stdout == "" and out.stderr == ""


def test_doctor_imports_only_stdlib():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    assert names <= {"json", "os", "re", "sys", "subprocess", "hashlib", "datetime", "pathlib", "conduct", "time", "grow", "fence", "grown", "bounce", "shlex"}


def test_doctor_is_python38():
    src = SCRIPT.read_text(encoding="utf-8")
    ast.parse(src, feature_version=(3, 8))
    for pat in PY39:
        assert not re.search(pat, src, re.M), pat
