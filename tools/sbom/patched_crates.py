"""Every path-patched crate is recorded and equals its upstream outside its recorded changes (02#24, D-IMP-137).

A `[patch.crates-io]` entry with a `path` replaces a crates.io crate with a copy under `patches/`. Cargo.lock
then lists it with no `source` and no `checksum`, so nothing in the lock ties the copy to what it claims to
be. `tools/sbom/patched_crates.toml` records each patched crate:
- `name`, `version` and `dir`;
- `checksum`, the crates.io sha256 of the crate the copy starts from;
- with `verify_files = true`, the sha256 of every file of that crate (`[crate.pristine]`) and the files the
  patch changes (`changed`).

`patches/PATCHES.md` is the human record (D-IMP-137).

The check fails when:
- a path patch of the root Cargo.toml is not recorded, or a recorded crate is not patched;
- the copy's Cargo.toml names another package or version;
- Cargo.lock has no source-less `name version` entry for it;
- PATCHES.md does not name the crate, its version and its checksum;
- for `verify_files` crates: a pristine file is missing, a file differs without being listed in `changed`,
  a listed change is missing, or the copy holds a file that is neither pristine nor a recorded change.

Whether the recorded hashes equal the real crates.io crate is `patched_download`'s job (network). Which
patched crates the workspace reaches, shipped or dev-only, is `patched_sbom`'s (cargo metadata).
"""

from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path

RULE = "a path-patched crate must be recorded and equal its upstream outside its recorded changes (02#24)"
RECORD = Path(__file__).resolve().parent / "patched_crates.toml"
HUMAN = "patches/PATCHES.md"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _toml(path: Path) -> tuple[dict | None, str | None]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return None, f"{path.as_posix()}: cannot read: {error}"


def load_record(path: Path = RECORD) -> tuple[list[dict], list[str]]:
    data, problem = _toml(path)
    if problem:
        return [], [problem]
    crates = data.get("crate")
    if not isinstance(crates, list) or not crates:
        return [], [f"{path.as_posix()}: no [[crate]] entries"]
    problems = []
    for index, crate in enumerate(crates):
        for key, kind in (("name", str), ("version", str), ("dir", str), ("checksum", str), ("verify_files", bool)):
            if not isinstance(crate.get(key), kind):
                problems.append(f"{path.as_posix()}: crate {index} has no valid `{key}`")
        if crate.get("verify_files") is True and not (isinstance(crate.get("pristine"), dict) and crate["pristine"]
                                                      and isinstance(crate.get("changed"), list)):
            problems.append(f"{path.as_posix()}: crate {crate.get('name')} verifies files but has no "
                            f"`pristine` table or `changed` list")
    return crates, problems


def patch_paths(root: Path) -> tuple[dict[str, str], list[str]]:
    """{crate name: patch directory relative to root} for every `[patch.*]` entry with a `path`."""
    data, problem = _toml(root / "Cargo.toml")
    if problem:
        return {}, [problem]
    found: dict[str, str] = {}
    for entries in (data.get("patch") or {}).values():
        for name, spec in (entries or {}).items():
            if isinstance(spec, dict) and isinstance(spec.get("path"), str):
                found[spec.get("package", name)] = spec["path"].rstrip("/")
    return found, []


def sourceless(root: Path) -> tuple[set[tuple[str, str]], list[str]]:
    data, problem = _toml(root / "Cargo.lock")
    if problem:
        return set(), [problem]
    return {(str(p.get("name")), str(p.get("version"))) for p in data.get("package", [])
            if isinstance(p, dict) and "source" not in p}, []


def check_files(crate: dict, directory: Path) -> list[str]:
    name, pristine, changed = crate["name"], crate["pristine"], set(crate["changed"])
    findings = []
    for rel in sorted(changed):
        if not (directory / rel).is_file():
            findings.append(f"{name}: recorded change {rel} is missing")
    for rel, digest in sorted(pristine.items()):
        file = directory / rel
        if not file.is_file():
            if rel not in changed:
                findings.append(f"{name}: pristine file {rel} is missing")
        elif rel not in changed and sha256(file.read_bytes()) != digest:
            findings.append(f"{name}: {rel} differs from upstream and is not a recorded change")
    for file in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = file.relative_to(directory).as_posix()
        if rel not in pristine and rel not in changed:
            findings.append(f"{name}: {rel} is neither an upstream file nor a recorded change")
    return findings


def check_one(crate: dict, root: Path, patched: dict[str, str], locked: set[tuple[str, str]], human: str) -> list[str]:
    name, version, rel = crate["name"], crate["version"], crate["dir"].rstrip("/")
    if patched.get(name) != rel:
        return [f"{name}: recorded at {rel}, but the root Cargo.toml patches it at {patched.get(name)!r}"]
    directory = root / rel
    if not directory.is_dir():
        return [f"{name}: {rel} is not a directory"]
    findings = []
    manifest, problem = _toml(directory / "Cargo.toml")
    package = (manifest or {}).get("package", {})
    if problem or (package.get("name"), package.get("version")) != (name, version):
        findings.append(problem or f"{name}: {rel}/Cargo.toml is {package.get('name')} {package.get('version')}, "
                                   f"recorded {name} {version}")
    if (name, version) not in locked:
        findings.append(f"{name}: Cargo.lock has no source-less entry {name} {version}")
    if not all(part in human for part in (name, version, crate["checksum"])):
        findings.append(f"{name}: {HUMAN} does not name {name} {version} with its checksum")
    if crate["verify_files"]:
        findings += check_files(crate, directory)
    return findings


def verified_count(record: Path = RECORD) -> int:
    """How many recorded crates are compared file by file (`verify_files = true`)."""
    crates, problems = load_record(record)
    return 0 if problems else sum(1 for c in crates if c.get("verify_files") is True)


def check(root: Path, record: Path = RECORD) -> tuple[list[str], int]:
    """(findings, number of patched crates checked)."""
    crates, findings = load_record(record)
    patched, problems = patch_paths(root)
    findings += problems
    locked, problems = sourceless(root)
    findings += problems
    try:
        human = (root / HUMAN).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        human = ""
        findings.append(f"{HUMAN}: cannot read: {error}")
    if findings:
        return [f"{f} ({RULE})" for f in findings], 0
    names = {c["name"] for c in crates}
    for name in sorted(set(patched) - names):
        findings.append(f"{name}: patched at {patched[name]} but not recorded in {record.name}")
    for crate in crates:
        findings += check_one(crate, root, patched, locked, human)
    return [f"{f} ({RULE})" for f in findings], len(crates)
