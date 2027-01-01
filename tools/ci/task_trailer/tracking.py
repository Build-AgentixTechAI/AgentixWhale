"""Change tracking for AgentixWhale (02#30; 01 §15): the pinned `tasks.yaml`, the ownership map, and
the trailer and scope checks (the contract-version check is in contracts.py).

BuildX's `tasks.yaml` reaches this repository as a vendored copy (`tasks.yaml` next to this file) whose
SHA-256 is recorded in `VENDORED.toml`. `tools/ci/ownership.toml` is generated from it, plus the
recorded plan gaps of `plan_gaps.toml`, and is never written by hand. The shape follows BuildX's own
change-tracking tools (03C#51); nothing here imports from the BuildX repository.

Python 3.12, the standard library and PyYAML.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
TASKS_FILE = HERE / "tasks.yaml"
VENDORED_FILE = HERE / "VENDORED.toml"
PLAN_GAPS_FILE = HERE / "plan_gaps.toml"
EXCEPTIONS_FILE = HERE / "exceptions.toml"
OWNERSHIP_FILE = REPO / "tools/ci/ownership.toml"

PREFIX = "agentixwhale:"
# 01 §15: an AgentixWhale commit carries `Task: 02#<n>`.
TASK_ID = re.compile(r"^02#[1-9][0-9]*$")
WAIVABLE = ("trailer", "scope", "contract")

# `also_changes` names places in words (01 §15). Each pattern below resolves to the AgentixWhale path
# it names; a backticked path in the text resolves to itself. "repository root" means the files at the
# top level of the repository (a path without '/'), carried as `root_files = true` in the map.
ROOT = "repository root"
PLACES = {
    r"\brepository root\b": ROOT,
    r"\bCLAUDE\.md\b": "CLAUDE.md",
    r"\bAGENTS\.md\b": "AGENTS.md",
    r"\bCI workflows\b": ".github/workflows/",
}


# --- the vendored tasks.yaml -------------------------------------------------------------------------

def digest(path: Path) -> str:
    """`sha256:` of the file with CRLF normalised to LF, so a Windows checkout gives the same digest."""
    return "sha256:" + hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_toml(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def check_digest(tasks: Path = TASKS_FILE, vendored: Path = VENDORED_FILE) -> list[str]:
    record = load_toml(vendored)
    actual = digest(tasks)
    if actual != record.get("sha256"):
        return [f"{tasks.name}: digest {actual} differs from {record.get('sha256')} recorded in "
                f"{vendored.name} (BuildX {str(record.get('buildx_commit'))[:10]}); re-vendor the file "
                "from a BuildX commit and update the record, never edit the copy"]
    return []


def load_tasks(path: Path = TASKS_FILE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# --- the path matcher --------------------------------------------------------------------------------

def _glob(entry: str) -> re.Pattern[str]:
    return re.compile("".join("[^/]*" if part == "*" else re.escape(part)
                              for part in re.split(r"(\*)", entry)) + r"\Z")


def covers(entry: str, path: str) -> bool:
    """True when `entry` contains `path`: a directory ending in '/' by prefix, a pattern with '*' (one
    path segment) by match, a file by equality."""
    if entry.endswith("/"):
        return path.startswith(entry)
    if "*" in entry:
        return _glob(entry).match(path) is not None
    return path == entry


def _local(paths: list[str]) -> list[str]:
    """The AgentixWhale paths of a list, prefix stripped; BuildX paths (no prefix) are left out."""
    return [p[len(PREFIX):] for p in paths if p.startswith(PREFIX)]


# --- the ownership map -------------------------------------------------------------------------------

def resolve_also_changes(text: str) -> tuple[list[str], bool, list[str]]:
    """The paths one `also_changes` entry names, whether it names the repository root, and each
    clause (text between ';') that names no place."""
    paths, root, unresolved = set(), False, []
    for clause in (part.strip() for part in text.split(";")):
        if not clause:
            continue
        found = {place for pattern, place in PLACES.items() if re.search(pattern, clause)}
        found.update(p.removeprefix(PREFIX) for p in re.findall(r"`([^`]+)`", clause)
                     if "/" in p or "." in p)
        if ROOT in found:
            root = True
            found.discard(ROOT)
            if not found:
                continue
        paths.update(found)
        if not found:
            unresolved.append(clause)
    return sorted(paths), root, unresolved


def _gaps_for(tid: str, gaps: dict) -> dict:
    return gaps.get("gaps", {}).get(tid, {})


def check_gaps(data: dict, gaps: dict) -> list[str]:
    """An overlay entry must name a known task and add only what the pinned tasks.yaml lacks."""
    by_id = {t["id"]: t for t in data["tasks"]}
    found = []
    for tid, gap in gaps.get("gaps", {}).items():
        if tid not in by_id:
            found.append(f"plan_gaps.toml: {tid} is not a task id in tasks.yaml")
            continue
        task = by_id[tid]
        for key, have in (("paths", _local(task["paths"])), ("adds_to", _local(task.get("adds_to", [])))):
            found += [f"plan_gaps.toml: {tid} {key} `{p}` is already in tasks.yaml; remove the gap entry"
                      for p in gap.get(key, []) if p in have]
        if not gap.get("note"):
            found.append(f"plan_gaps.toml: {tid} has no `note` naming the decision")
    return found


def build_map(data: dict, gaps: dict) -> dict:
    """The ownership map: for each task with AgentixWhale paths, its component, its paths less the more
    specific paths other tasks own inside them (`except`, the most specific path wins), its adds_to,
    its resolved also_changes, and the recorded plan gaps."""
    tasks = [t for t in data["tasks"] if _local(t["paths"] + t.get("adds_to", []))]
    owned = [(p, t["id"]) for t in tasks
             for p in _local(t["paths"]) + _gaps_for(t["id"], gaps).get("paths", [])]
    out = {}
    for task in tasks:
        tid, gap = task["id"], _gaps_for(task["id"], gaps)
        paths = _local(task["paths"])
        adds_to = _local(task.get("adds_to", []))
        own_dirs = [p for p in paths + gap.get("paths", []) if p.endswith("/")]
        extends = adds_to + gap.get("adds_to", [])
        excepted = {p: o for d in own_dirs for p, o in owned
                    if o != tid and p != d and p.startswith(d) and not any(covers(e, p) for e in extends)}
        entry: dict = {"component": task["component"]}
        if paths:
            entry["paths"] = paths
        if adds_to:
            entry["adds_to"] = adds_to
        if task.get("also_changes"):
            places, root, unresolved = resolve_also_changes(task["also_changes"])
            if places:
                entry["also_changes"] = places
            if root:
                entry["root_files"] = True
            if unresolved:
                entry["not_ready"] = unresolved
        for key in ("paths", "adds_to"):
            if gap.get(key):
                entry[f"gap_{key}"] = list(gap[key])
        if gap.get("note"):
            entry["gap_note"] = gap["note"]
        if excepted:
            entry["except"] = dict(sorted(excepted.items()))
        out[tid] = entry
    return out


def _value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


HEADER = """\
# GENERATED by tools/ci/task_trailer/generate_ownership.py (02#30). Do not edit by hand: CI regenerates
# this file and fails on any difference. Source: tools/ci/task_trailer/tasks.yaml (BuildX {commit},
# {digest}) plus the recorded gaps of tools/ci/task_trailer/plan_gaps.toml (gap_* keys).
# A commit of a task may change: its paths except the more specific paths under `except` (owned by the
# task named there); its adds_to, gap_paths, gap_adds_to and also_changes; and, with root_files, the
# files at the repository's top level. A task with `not_ready` names a place that is not a path yet.
"""


def render_map(data: dict, gaps: dict, vendored: dict) -> str:
    lines = [HEADER.format(commit=str(vendored["buildx_commit"])[:10], digest=vendored["sha256"]),
             "version = 1", f"source_sha256 = {_value(vendored['sha256'])}",
             f"buildx_commit = {_value(vendored['buildx_commit'])}"]
    for tid, entry in build_map(data, gaps).items():
        lines += ["", f"[tasks.{_value(tid)}]"]
        lines += [f"{key} = {_value(v)}" for key, v in entry.items() if key != "except"]
        if "except" in entry:
            lines += ["", f"[tasks.{_value(tid)}.except]"]
            lines += [f"{_value(p)} = {_value(o)}" for p, o in entry["except"].items()]
    return "\n".join(lines) + "\n"


def in_scope(path: str, entry: dict) -> bool:
    """True when a commit of the task with map `entry` may change `path` (D-IMP-12: inside its own
    paths the most specific entry wins; a more specific path under `except` is another task's)."""
    if entry.get("root_files") and "/" not in path:
        return True
    extensions = entry.get("adds_to", []) + entry.get("gap_adds_to", []) + entry.get("also_changes", [])
    if any(covers(e, path) for e in extensions):
        return True
    own = [len(p) for p in entry.get("paths", []) + entry.get("gap_paths", []) if covers(p, path)]
    others = [len(p) for p in entry.get("except", {}) if covers(p, path)]
    return bool(own) and max(own) > max(others, default=-1)


def owner_of(path: str, tasks: dict) -> str:
    """The most specific task owning `path` in the map, with its component; 'no owning task' if none."""
    best = max(((len(p), tid) for tid, e in tasks.items()
                for p in e.get("paths", []) + e.get("gap_paths", []) if covers(p, path)), default=None)
    if best is None:
        return "no owning task"
    return f"owned by {best[1]} ({tasks[best[1]]['component']})"


# --- commits -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Commit:
    sha: str
    subject: str
    message: str
    paths: tuple[str, ...]
    task_ids: tuple[str, ...] = field(default=())

    def label(self) -> str:
        return f"commit {self.sha[:10]} ({self.subject})"


_CHERRY_PICK = "(cherry picked from commit "
_TRAILER_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*)\s*:\s*(.*)$")


def parse_trailers(message: str, key: str = "Task") -> tuple[str, ...]:
    """The values of `key` in the message's trailer block: its last paragraph, when every line of it is
    a `Key: value` line (keys compared case-insensitively, as git does), a continuation line starting
    with whitespace, or the line `git cherry-pick -x` adds."""
    paragraphs = [p for p in re.split(r"\n\s*\n", message.strip()) if p.strip()]
    if len(paragraphs) < 2:
        return ()
    lines = paragraphs[-1].splitlines()
    if not all(_TRAILER_LINE.match(line) or line[:1].isspace() or line.startswith(_CHERRY_PICK)
               for line in lines):
        return ()
    return tuple(m.group(2).strip() for m in map(_TRAILER_LINE.match, lines)
                 if m and m.group(1).lower() == key.lower())


def git(repo: Path, *args: str, missing_ok: bool = False) -> str | None:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                            encoding="utf-8", check=False)
    if result.returncode == 0:
        return result.stdout
    if missing_ok:
        return None
    raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")


_REC, _FLD = "\x1e", "\x1f"


def read_commits(repo: Path, base: str, head: str, upstream_base: str | None) -> list[Commit]:
    """The non-merge commits in base..head that are not reachable from `upstream_base`, oldest first."""
    stop = [f"^{upstream_base}"] if upstream_base else []
    out = git(repo, "-c", "core.quotePath=false", "log", "--reverse", "--no-merges", "--no-renames", "--name-only",
              f"--format={_REC}%H{_FLD}%s{_FLD}%B{_FLD}", head, f"^{base}", *stop, "--")
    commits = []
    for record in filter(None, out.split(_REC)):
        sha, subject, message, files = record.split(_FLD)
        commits.append(Commit(sha, subject, message, tuple(f for f in files.splitlines() if f.strip()),
                              parse_trailers(message)))
    return commits


def check_exceptions(exceptions: dict, repo: Path | None = None) -> list[str]:
    """Each recorded exception names a full commit (one that exists in `repo`, when given), known
    checks and its decision."""
    found = []
    for entry in exceptions.get("commit", []):
        sha = str(entry.get("sha", ""))
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            found.append(f"exceptions.toml: `{sha}` is not a full commit sha")
        elif repo is not None and git(repo, "cat-file", "-e", f"{sha}^{{commit}}", missing_ok=True) is None:
            found.append(f"exceptions.toml: {sha[:10]} is not a commit in this repository")
        found += [f"exceptions.toml: {sha[:10]} waives unknown check `{w}`"
                  for w in entry.get("waives", []) if w not in WAIVABLE]
        if not entry.get("decision"):
            found.append(f"exceptions.toml: {sha[:10]} names no decision")
    return found


def waived(commit: Commit, check: str, exceptions: dict) -> bool:
    return any(commit.sha.startswith(e["sha"]) or e["sha"].startswith(commit.sha)
               for e in exceptions.get("commit", []) if check in e.get("waives", []))


# --- the checks --------------------------------------------------------------------------------------

def trailer_finding(ids: tuple[str, ...], known: set[str]) -> str | None:
    if not ids:
        return "no `Task: 02#<n>` trailer"
    if len(ids) > 1:
        return f"{len(ids)} `Task:` trailers ({', '.join(ids)}); a commit belongs to one task"
    if not TASK_ID.match(ids[0]):
        return f"`Task: {ids[0]}` is not in the format `Task: 02#<n>` (01 §15)"
    if ids[0] not in known:
        return f"`Task: {ids[0]}` is not a task id in tasks.yaml"
    return None


def check_trailers(commits: list[Commit], known: set[str], exceptions: dict) -> list[str]:
    found = []
    for commit in commits:
        if not waived(commit, "trailer", exceptions):
            problem = trailer_finding(commit.task_ids, known)
            if problem:
                found.append(f"[trailer] {commit.label()}: {problem}")
    return found


def check_scope(commits: list[Commit], tasks: dict, known: set[str], exceptions: dict) -> list[str]:
    """Every changed path outside its commit's task, named with the path's owning task. A commit
    without one known trailer is left to the trailer check; a known task with no AgentixWhale paths
    owns nothing here, so every path it changes is out of scope."""
    found = []
    for commit in commits:
        if waived(commit, "scope", exceptions) or len(commit.task_ids) != 1:
            continue
        tid = commit.task_ids[0]
        if tid not in known:
            continue
        entry = tasks.get(tid, {"component": "no AgentixWhale paths"})
        if entry.get("not_ready"):
            found.append(f"[scope] {commit.label()}: {tid} is not ready to start; its also_changes names "
                         f"no path: {'; '.join(entry['not_ready'])} (D-IMP-13)")
        for path in commit.paths:
            if not in_scope(path, entry):
                found.append(f"[scope] {commit.label()}: `{path}` is outside the paths of {tid} "
                             f"({entry['component']}); it is {owner_of(path, tasks)}")
    return found
