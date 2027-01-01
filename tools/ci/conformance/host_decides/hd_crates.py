"""The host crates and their dependencies, from `cargo metadata --no-deps` (02#28, D-IMP-71).

A host crate is a workspace member whose manifest is under host/. An orchestrator package is any crate under
testing/simulated-orchestrator/ or whose name contains "orchestrator". A host crate may not depend on one as a
normal or build dependency (a dev-dependency is allowed: tests may play the orchestrator). Dependencies on other
workspace members are followed by path, so host -> shared crate -> orchestrator is found too.
Paths are taken relative to the metadata's own workspace_root, so canned metadata works against any --root.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

ORCHESTRATOR_DIR = "testing/simulated-orchestrator/"
SKIPPED_DIRS = {"tests", "benches", "examples", "target"}
RULE = "(R2, 02#28)"


class MetadataError(Exception):
    """cargo metadata could not be run or read; the check exits 2."""


@dataclass(frozen=True)
class Crate:
    name: str
    folder: str  # relative to the repository root, e.g. host/host-bin
    deps: list[dict] = field(default_factory=list)

    @property
    def manifest(self) -> str:
        return f"{self.folder}/Cargo.toml"


def run_metadata(root: Path) -> dict:
    command = ["cargo", "metadata", "--format-version", "1", "--no-deps", "--locked"]
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
    except OSError as error:
        raise MetadataError(f"cannot run cargo metadata: {error}") from error
    if result.returncode != 0:
        raise MetadataError(f"cargo metadata failed: {result.stderr.strip()}")
    return _parse(result.stdout, "cargo metadata")


def read_metadata(path: Path) -> dict:
    try:
        return _parse(path.read_text(encoding="utf-8"), str(path))
    except OSError as error:
        raise MetadataError(f"{path}: {error}") from error


def _parse(text: str, where: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError as error:
        raise MetadataError(f"{where}: not JSON: {error}") from error
    if not isinstance(data, dict) or "packages" not in data or "workspace_root" not in data:
        raise MetadataError(f"{where}: not cargo metadata (no packages or workspace_root)")
    return data


def _relative(path: str, workspace_root: str) -> str | None:
    try:
        return PurePosixPath(Path(path).as_posix()).relative_to(Path(workspace_root).as_posix()).as_posix()
    except ValueError:
        return None


def workspace_crates(metadata: dict) -> list[Crate]:
    members = set(metadata.get("workspace_members") or [])
    root = metadata["workspace_root"]
    crates = []
    for package in metadata["packages"]:
        if members and package.get("id") not in members:
            continue
        manifest = _relative(package["manifest_path"], root)
        if manifest is None:
            continue
        folder = str(PurePosixPath(manifest).parent)
        crates.append(Crate(package["name"], folder, list(package.get("dependencies") or [])))
    return crates


def host_crates(crates: list[Crate]) -> list[Crate]:
    return sorted((c for c in crates if c.folder.startswith("host/")), key=lambda c: c.folder)


def _dep_folder(dep: dict, root: str) -> str | None:
    return _relative(dep["path"], root) if dep.get("path") else None


def is_orchestrator(name: str, folder: str | None) -> bool:
    inside = folder is not None and (folder + "/").startswith(ORCHESTRATOR_DIR)
    return "orchestrator" in name.lower() or inside


def _orchestrators_below(crate: Crate, by_folder: dict[str, Crate], root: str, seen: set[str]) -> list[tuple]:
    """(orchestrator name, kind of the first edge, via chain) for each one reached by normal or build deps."""
    found = []
    for dep in crate.deps:
        kind = dep.get("kind") or "normal"
        if kind == "dev":
            continue
        folder = _dep_folder(dep, root)
        if is_orchestrator(dep["name"], folder):
            found.append((dep["name"], kind, []))
            continue
        inner = by_folder.get(folder) if folder else None
        if inner is None or inner.folder in seen:
            continue
        seen.add(inner.folder)
        found += [(name, kind, [inner.name, *via])
                  for name, _, via in _orchestrators_below(inner, by_folder, root, seen)]
    return found


def dependency_findings(metadata: dict) -> list[str]:
    crates = workspace_crates(metadata)
    by_folder = {c.folder: c for c in crates}
    lines = []
    for crate in host_crates(crates):
        hits = _orchestrators_below(crate, by_folder, metadata["workspace_root"], {crate.folder})
        for name, kind, via in hits:
            how = f"{kind} via {' -> '.join(via)}" if via else kind
            lines.append(f"{crate.manifest}: host crate {crate.name} depends on orchestrator package {name} "
                         f"({how}) {RULE}")
    return sorted(set(lines))


def rust_files(root: Path, crate: Crate) -> list[str]:
    """The crate's shipped .rs files, relative to `root`: src/ and build.rs, not tests/, benches/ or examples/."""
    base = root / crate.folder
    if not base.is_dir():
        return []
    files = []
    for path in sorted(base.rglob("*.rs")):
        parts = path.relative_to(base).parts
        if parts and parts[0] in SKIPPED_DIRS:
            continue
        files.append(path.relative_to(root).as_posix())
    return files
