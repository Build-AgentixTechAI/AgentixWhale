"""The pinned Codewhale tree and its patch set (02#2; 02 §2.2, §5.9).

`engine/codewhale.lock` names the pinned upstream commit, the engine path (`library`, or `acp` for a fallback
release), the toolchain, the five patches with the files each changes under `crates/`, the digest of the
patched files, and the per-platform checksum of `buildx-engine.exe` once CI has built it. `check` fails when:

- the lock is unreadable, its commit is not a full 40-hex id, is not in this clone, or is not an ancestor of the
  checked revision;
- the patches are not exactly 1 to 5, a patch's status is not `applied` or `pending`, or a file is outside
  `crates/`;
- a file under `crates/` differs from the pin but belongs to no applied patch (a sixth patch, or a stray edit),
  or a file an applied patch lists is unchanged;
- `patch_digest` is not the SHA-256 of the patched files at the checked revision (each line
  `<path> <git blob id>`, sorted, LF), so the lock moves with every patch commit;
- `path` is not `library` or `acp`, or a recorded checksum is not 64 lowercase hex;
- `engine/PATCHES.md` does not have a `## Patch <n>` section for each patch, or does not name an applied
  patch's file;
- a build input outside `crates/` (`BUILD_INPUTS`: the workspace manifest and lock, the toolchain file,
  `.cargo/`, `vendor/`, `patches/`, a root `build.rs`) differs from the pin, unless a `[[build_input]]` of the
  lock names that path and its exact git blob id at the checked revision with a reason. A further change to an
  allowed file changes its blob id and fails until the lock records it, where review sees it.

Pending patches and missing checksums are reported as notes, never as a pass of the thing they stand for.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PATCH_NUMBERS = (1, 2, 3, 4, 5)
STATUSES = ("applied", "pending")
PATHS = ("library", "acp")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
LOCK = Path("engine/codewhale.lock")
BUILD_INPUTS = ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", ".cargo/", "vendor/", "patches/", "build.rs")
PATCHES_DOC = Path("engine/PATCHES.md")


@dataclass
class Report:
    findings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def git(repo: Path, *args: str, check: bool = True) -> str | None:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        if check:
            raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
        return None
    return result.stdout


def changed_crate_files(repo: Path, pin: str, rev: str) -> list[str]:
    """Files under crates/ that differ between the pin and `rev` (added, changed, deleted or renamed)."""
    return _changed(repo, pin, rev, ("crates/",))


def _changed(repo: Path, pin: str, rev: str, paths: tuple[str, ...]) -> list[str]:
    out = git(repo, "-c", "core.quotePath=false", "diff", "--no-renames", "--name-only", pin, rev, "--",
              *paths) or ""
    return sorted(line for line in out.splitlines() if line)


def blob(repo: Path, rev: str, path: str) -> str:
    entry = git(repo, "ls-tree", rev, "--", path) or ""
    return entry.split()[2] if entry.strip() else "deleted"


def patch_digest(repo: Path, rev: str, files: list[str]) -> str:
    """SHA-256 over `<path> <blob id or 'deleted'>` lines of `files` at `rev`, sorted, LF-joined."""
    lines = []
    for path in sorted(files):
        lines.append(f"{path} {blob(repo, rev, path)}")
    return hashlib.sha256(("\n".join(lines) + "\n").encode("utf-8")).hexdigest()


def read_lock(repo: Path, rev: str) -> tuple[dict | None, str | None]:
    text = git(repo, "show", f"{rev}:{LOCK.as_posix()}", check=False)
    if text is None:
        return None, f"{LOCK}: not in {rev}"
    try:
        return tomllib.loads(text), None
    except tomllib.TOMLDecodeError as error:
        return None, f"{LOCK}: cannot be parsed: {error}"


def _patches(lock: dict, report: Report) -> dict[int, dict]:
    raw = lock.get("patch")
    if not isinstance(raw, list):
        report.findings.append(f"{LOCK}: no [[patch]] tables")
        return {}
    patches: dict[int, dict] = {}
    for entry in raw:
        number = entry.get("number") if isinstance(entry, dict) else None
        if not isinstance(number, int) or number in patches:
            report.findings.append(f"{LOCK}: a patch has no number, or a number is used twice: {entry!r}")
            continue
        patches[number] = entry
        if entry.get("status") not in STATUSES:
            report.findings.append(f"{LOCK}: patch {number} status {entry.get('status')!r} is not applied or pending")
        files = entry.get("files")
        if not isinstance(files, list) or not files or not all(isinstance(f, str) and f for f in files):
            report.findings.append(f"{LOCK}: patch {number} lists no files")
            entry["files"] = []
            continue
        for path in files:
            if not path.startswith("crates/") or ".." in Path(path).parts:
                report.findings.append(f"{LOCK}: patch {number} file {path} is not under crates/")
    if tuple(sorted(patches)) != PATCH_NUMBERS:
        report.findings.append(f"{LOCK}: the patches are {sorted(patches)}, not exactly 1 to 5 (02 §5.9)")
    return patches


def check(repo: Path, rev: str = "HEAD") -> Report:
    report = Report()
    lock, problem = read_lock(repo, rev)
    if lock is None:
        report.findings.append(problem or f"{LOCK}: unreadable")
        return report
    pin = lock.get("commit")
    if not isinstance(pin, str) or not COMMIT.match(pin):
        report.findings.append(f"{LOCK}: commit {pin!r} is not a full 40-hex commit id")
        return report
    if git(repo, "cat-file", "-e", f"{pin}^{{commit}}", check=False) is None:
        report.findings.append(f"{LOCK}: commit {pin[:10]} is not in this clone; fetch full history")
        return report
    if git(repo, "merge-base", "--is-ancestor", pin, rev, check=False) is None:
        report.findings.append(f"{LOCK}: commit {pin[:10]} is not an ancestor of {rev}")
        return report
    if lock.get("path") not in PATHS:
        report.findings.append(f"{LOCK}: path {lock.get('path')!r} is not library or acp")
    patches = _patches(lock, report)
    applied = {f for p in patches.values() if p.get("status") == "applied" for f in p["files"]}
    for number, entry in sorted(patches.items()):
        if entry.get("status") == "pending":
            report.notes.append(f"patch {number} ({entry.get('title', '')}) is pending: not written yet")
    changed = changed_crate_files(repo, pin, rev)
    for path in changed:
        if path not in applied:
            report.findings.append(f"crates/: {path} differs from {pin[:10]} but no applied patch lists it")
    for path in sorted(applied - set(changed)):
        report.findings.append(f"{LOCK}: {path} is listed by an applied patch but equals {pin[:10]}")
    digest = patch_digest(repo, rev, changed)
    if lock.get("patch_digest") != digest:
        report.findings.append(f"{LOCK}: patch_digest {lock.get('patch_digest')!r} is not {digest}, the digest of "
                               f"the {len(changed)} patched files at {rev}")
    checksums = lock.get("checksums", {})
    if not isinstance(checksums, dict):
        report.findings.append(f"{LOCK}: checksums is not a table")
    elif not checksums:
        report.notes.append("no buildx-engine checksum recorded: not built by CI yet")
    else:
        for platform, value in checksums.items():
            if not isinstance(value, str) or not SHA256.match(value):
                report.findings.append(f"{LOCK}: checksum of {platform} is not 64 lowercase hex")
    _check_build_inputs(repo, pin, rev, lock, report)
    _check_doc(repo, rev, patches, report)
    return report


def _object_id(repo: Path, rev: str, path: str) -> str:
    """The git object id of a file (blob) or a directory (tree, `path` ending in `/`) at `rev`, or 'deleted'."""
    found = git(repo, "rev-parse", "--verify", "-q", f"{rev}:{path.rstrip('/')}", check=False)
    return found.strip() if found else "deleted"


def _check_build_inputs(repo: Path, pin: str, rev: str, lock: dict, report: Report) -> None:
    """A file entry (`path`, `blob`) pins one file; a directory entry (`path` ending in `/`, `tree`) pins every
    file under it by the directory's tree id, so any change inside it fails until the lock records it."""
    files: dict[str, str] = {}
    dirs: dict[str, str] = {}
    entries = lock.get("build_input", [])
    for entry in entries if isinstance(entries, list) else [None]:
        path = entry.get("path") if isinstance(entry, dict) else None
        key = "tree" if isinstance(path, str) and path.endswith("/") else "blob"
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) and entry.get(k)
                                                  for k in ("path", key, "reason")):
            report.findings.append(f"{LOCK}: a [[build_input]] needs path, {key} and reason: {entry!r}")
            continue
        if not path.startswith(BUILD_INPUTS) and path not in BUILD_INPUTS:
            report.findings.append(f"{LOCK}: [[build_input]] {path} is not a build input ({', '.join(BUILD_INPUTS)})")
            continue
        (dirs if key == "tree" else files)[path] = entry[key]
    for path, tree in sorted(dirs.items()):
        now = _object_id(repo, rev, path)
        if now != tree:
            report.findings.append(f"build input {path} changed since its [[build_input]] (tree {tree[:10]}, "
                                   f"now {now[:10]})")
    for path in _changed(repo, pin, rev, BUILD_INPUTS):
        if path in files:
            now = blob(repo, rev, path)
            if files[path] != now:
                report.findings.append(f"build input {path} changed since its [[build_input]] (blob "
                                       f"{files[path][:10]}, now {now[:10]})")
        elif not any(path.startswith(d) for d in dirs):
            report.findings.append(f"build input {path} differs from {pin[:10]} and no [[build_input]] allows it")


def _check_doc(repo: Path, rev: str, patches: dict[int, dict], report: Report) -> None:
    text = git(repo, "show", f"{rev}:{PATCHES_DOC.as_posix()}", check=False)
    if text is None:
        report.findings.append(f"{PATCHES_DOC}: not in {rev}")
        return
    for number, entry in sorted(patches.items()):
        if not re.search(rf"^## Patch {number}\b", text, re.MULTILINE):
            report.findings.append(f"{PATCHES_DOC}: no '## Patch {number}' section")
        if entry.get("status") == "applied":
            for path in entry["files"]:
                if f"`{path}`" not in text:
                    report.findings.append(f"{PATCHES_DOC}: patch {number}'s file `{path}` is not named")
