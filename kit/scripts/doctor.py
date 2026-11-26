"""devkit doctor: 도구 목록(kit/tools.json)을 읽고 그 모양을 검사한다.

이 몫은 `shape [<경로>]`만 한다. 들여올 때는 아무것도 돌리지 않고 아무것도 찍지 않으며,
파일은 읽기만 한다. 파이썬 3.8 · 기본 모듈만.
"""
import sys

sys.dont_write_bytecode = True

import datetime
import json
import re
from pathlib import Path

TOOL_KEYS = ("id", "repo", "license", "plugin", "install", "call", "probe", "read", "read_sha256", "use",
             "checked_version", "checked_commit", "checked_on")
CHECKED = ("checked_version", "checked_commit", "checked_on")
CALLS = ("skill", "read", "agent")

MAX_BYTES = 1000000
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "tools.json"

RE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
RE_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
RE_LICENSE = re.compile(r"[A-Za-z0-9.+-]{1,40}")
RE_PLUGIN = re.compile(r"[a-z0-9][a-z0-9-]*@[a-z0-9][a-z0-9-]*")
RE_ADD = re.compile(r"claude plugin marketplace add [A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+ --scope local")
RE_PROBE = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
RE_SHA = re.compile(r"[0-9a-f]{64}")
RE_VERSION = re.compile(r"[A-Za-z0-9._+-]{0,40}")
RE_COMMIT = re.compile(r"[0-9a-f]{7,40}")
RE_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def load_tools(path):
    """읽어 json.loads. 못 읽거나 깨지면 None. 1 MB 넘으면 None."""
    try:
        with open(str(path), "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def _is_str(x):
    return isinstance(x, str)


def _str_list(x):
    return isinstance(x, list) and all(_is_str(i) for i in x)


def _ok(rx, x):
    return _is_str(x) and rx.fullmatch(x) is not None


def _check_tool(t, n):
    out = []
    tag = "도구 %d" % n
    if not isinstance(t, dict):
        return ["%s: 객체가 아님" % tag]
    keys = set(t)
    if not all(_is_str(k) for k in keys):
        return ["%s: 열쇠가 글이 아님" % tag]
    if keys != set(TOOL_KEYS):
        extra = sorted(keys - set(TOOL_KEYS)); lack = sorted(set(TOOL_KEYS) - keys)
        return ["%s: 열쇠가 다름(덤 %s · 빠짐 %s)" % (tag, extra, lack)]
    tag = "도구 %d(%s)" % (n, t["id"] if _is_str(t["id"]) else "?")
    if not _ok(RE_ID, t["id"]):
        out.append("%s: id 꼴이 틀림" % tag)
    if not _ok(RE_REPO, t["repo"]):
        out.append("%s: repo 꼴이 틀림" % tag)
    if not _ok(RE_LICENSE, t["license"]):
        out.append("%s: license 꼴이 틀림" % tag)
    plugin = t["plugin"]
    plugin_ok = plugin == "" or _ok(RE_PLUGIN, plugin)
    if not plugin_ok:
        out.append("%s: plugin 꼴이 틀림" % tag)
    install = t["install"]
    if not _str_list(install) or not install:
        out.append("%s: install이 비었거나 글 목록이 아님" % tag)
    elif plugin_ok:
        if plugin == "":
            if not _is_str(t["repo"]) or install != ["hand", "https://github.com/" + t["repo"]]:
                out.append("%s: 손 도구의 install은 [\"hand\", 저장소 주소]여야 함" % tag)
        else:
            tail = "claude plugin install " + plugin + " --scope local"
            for line in install:
                if not (RE_ADD.fullmatch(line) or line == tail):
                    out.append("%s: install 줄 꼴이 틀림(--scope local 꼬리 필요): %s" % (tag, line[:80]))
            if install[-1] != tail:
                out.append("%s: install 마지막 줄이 %s 가 아님" % (tag, tail))
    call = t["call"]
    if not _is_str(call) or call not in CALLS:
        out.append("%s: call이 %s 가운데 하나가 아님" % (tag, "/".join(CALLS)))
    elif call == "agent" and plugin != "":
        out.append("%s: agent 도구는 손 도구(plugin 빈 글)여야 함" % tag)
    probe = t["probe"]
    probe_ok = _str_list(probe) and bool(probe)
    if not probe_ok:
        out.append("%s: probe가 비었거나 글 목록이 아님" % tag)
    else:
        if len(set(probe)) != len(probe):
            out.append("%s: probe에 겹침" % tag)
        for p in probe:
            if not RE_PROBE.fullmatch(p) or any(seg in (".", "..") for seg in p.split("/")):
                out.append("%s: probe 길 꼴이 틀림: %s" % (tag, p[:80]))
    read = t["read"]
    read_ok = _str_list(read)
    if not read_ok:
        out.append("%s: read가 글 목록이 아님" % tag)
    else:
        if probe_ok and not set(read) <= set(probe):
            out.append("%s: read가 probe에 없는 길을 가짐" % tag)
        if call == "read" and not read:
            out.append("%s: read 도구인데 read가 빔" % tag)
        if call != "read" and read:
            out.append("%s: read 도구가 아닌데 read가 안 빔" % tag)
    sha = t["read_sha256"]
    if not isinstance(sha, dict):
        out.append("%s: read_sha256이 객체가 아님" % tag)
    else:
        if read_ok and set(sha) != set(read):
            out.append("%s: read_sha256 열쇠가 read와 다름" % tag)
        for k, v in sha.items():
            if not _ok(RE_SHA, v):
                out.append("%s: read_sha256 값 꼴이 틀림" % tag)
    if not isinstance(t["use"], bool):
        out.append("%s: use가 참/거짓이 아님" % tag)
    if not _ok(RE_VERSION, t["checked_version"]):
        out.append("%s: checked_version 꼴이 틀림" % tag)
    if not (t["checked_commit"] == "" or _ok(RE_COMMIT, t["checked_commit"])):
        out.append("%s: checked_commit 꼴이 틀림" % tag)
    on = t["checked_on"]
    if not _ok(RE_DATE, on):
        out.append("%s: checked_on 꼴이 틀림" % tag)
    else:
        try:
            datetime.date.fromisoformat(on)
        except Exception:
            out.append("%s: checked_on이 없는 날짜" % tag)
    return out


def check_shape(data):
    """틀린 곳마다 한 줄. 빈 목록 = 맞음. 어떤 입력에도 예외 없음."""
    try:
        if not isinstance(data, dict):
            return ["맨 위가 객체가 아님"]
        out = []
        if not all(_is_str(k) for k in data) or set(data) != {"version", "tools"}:
            return ["맨 위 열쇠가 version·tools 둘이 아님"]
        if type(data["version"]) is not int or data["version"] != 1:
            out.append("version이 1이 아님")
        tools = data["tools"]
        if not isinstance(tools, list) or not tools:
            out.append("tools가 비었거나 목록이 아님")
            return out
        ids = []
        for n, t in enumerate(tools):
            out.extend(_check_tool(t, n))
            if isinstance(t, dict) and _is_str(t.get("id")):
                ids.append(t["id"])
        if len(set(ids)) != len(ids):
            out.append("id가 겹침")
        return out
    except Exception as e:
        return ["검사 중 예기치 못한 오류: %s" % type(e).__name__]


def facts_only(old, new):
    """둘 다 모양이 맞고, id·차례가 같고, skill·agent 도구는 CHECKED 밖이, read 도구는 모든 칸이 같다."""
    try:
        if check_shape(old) or check_shape(new):
            return False
        if len(old["tools"]) != len(new["tools"]):
            return False
        for a, b in zip(old["tools"], new["tools"]):
            if a["id"] != b["id"]:
                return False
            if a["call"] == "read":
                if a != b:
                    return False
            else:
                skip = set(CHECKED)
                if {k: v for k, v in a.items() if k not in skip} != {k: v for k, v in b.items() if k not in skip}:
                    return False
        return True
    except Exception:
        return False


def main(argv):
    if argv and argv[0] == "shape" and len(argv) <= 2:
        path = argv[1] if len(argv) == 2 else DEFAULT_PATH
        data = load_tools(path)
        if data is None:
            print("도구 목록을 읽지 못함: %s" % path)
            return 1
        problems = check_shape(data)
        if problems:
            for line in problems:
                print(line)
            return 1
        print("모양 맞음")
        return 0
    print("쓰는 법: doctor.py shape [<경로>]")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
