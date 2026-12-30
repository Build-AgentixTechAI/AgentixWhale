"""The link rule of 02#29 (R5): among the host crates only host/host-worker/ links codewhale-engine.

Reads `cargo metadata --format-version 1 --no-deps --locked` (offline first): the workspace members and each
one's declared `dependencies`. A host crate is a member whose manifest is under host/. The engine is the
package `codewhale-engine` at crates/engine (a dependency matches by its package name or by a path resolving to
crates/engine). A host crate other than host/host-worker may not depend on the engine directly (normal, build or
dev), nor on a non-host workspace crate that links it through normal or build edges (an upstream wrapper such as
codewhale-tui). The walk stops at host crates: host-bin -> host-worker -> engine is the intended shape, and
host-x -> host-y -> engine is reported on host-y. Paths are relative to the metadata's workspace_root.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

ENGINE_NAME = "codewhale-engine"
ENGINE_FOLDER = "crates/engine"
WORKER_FOLDER = "host/host-worker"
SESSION_FOLDER = "host/host-session"
RULE = "(R5, 02#29)"


class MetadataError(Exception):
    """cargo metadata could not be run or read; the check exits 2."""


@dataclass(frozen=True)
class Crate:
    name: str
    folder: str  # relative to the workspace root, e.g. host/host-bin
    deps: list[dict] = field(default_factory=list)

    @property
    def manifest(self) -> str:
        return f"{self.folder}/Cargo.toml"

    @property
    def is_host(self) -> bool:
        return self.folder.startswith("host/")


def run_metadata(root: Path) -> dict:
    """Offline first (no network, nothing fetched); without --offline only if that fails."""
    base = ["cargo", "metadata", "--format-version", "1", "--no-deps", "--locked"]
    error = ""
    for command in (base + ["--offline"], base):
        try:
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
        except OSError as failure:
            raise MetadataError(f"cannot run cargo metadata: {failure}") from failure
        if result.returncode == 0:
            return _parse(result.stdout, "cargo metadata")
        error = result.stderr.strip()
    raise MetadataError(f"cargo metadata failed: {error}")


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
    return sorted(crates, key=lambda c: c.folder)


def host_crates(crates: list[Crate]) -> list[Crate]:
    return [c for c in crates if c.is_host]


def _dep_folder(dep: dict, root: str) -> str | None:
    return _relative(dep["path"], root) if dep.get("path") else None


def is_engine(dep: dict, root: str) -> bool:
    """By package name (cargo reports the package name even for a renamed dependency) or by path."""
    return dep.get("name") == ENGINE_NAME or _dep_folder(dep, root) == ENGINE_FOLDER


def _links_engine(crate: Crate, by_folder: dict[str, Crate], root: str, seen: set[str]) -> list[str] | None:
    """The chain of non-host workspace crates from `crate` to the engine through normal and build edges
    (empty when `crate` depends on it directly), or None when it does not link it."""
    linked = [dep for dep in crate.deps if (dep.get("kind") or "normal") != "dev"]  # dev deps do not link in
    if any(is_engine(dep, root) for dep in linked):
        return []
    for dep in linked:
        inner = by_folder.get(_dep_folder(dep, root) or "")
        if inner is None or inner.is_host or inner.folder in seen:
            continue
        seen.add(inner.folder)
        chain = _links_engine(inner, by_folder, root, seen)
        if chain is not None:
            return [inner.name, *chain]
    return None


def _crate_findings(crate: Crate, by_folder: dict[str, Crate], root: str) -> list[str]:
    lines = []
    for dep in crate.deps:
        kind = dep.get("kind") or "normal"
        if is_engine(dep, root):
            how = kind
        else:
            inner = by_folder.get(_dep_folder(dep, root) or "")
            if inner is None or inner.is_host:
                continue
            chain = _links_engine(inner, by_folder, root, {crate.folder, inner.folder})
            if chain is None:
                continue
            how = f"{kind} via {' -> '.join([inner.name, *chain])}"
        lines.append(f"{crate.manifest}: host crate {crate.name} links {ENGINE_NAME} ({how}); "
                     f"only {WORKER_FOLDER}/ may {RULE}")
    return lines


def link_findings(metadata: dict) -> list[str]:
    crates = workspace_crates(metadata)
    by_folder = {c.folder: c for c in crates}
    root = metadata["workspace_root"]
    lines = []
    for crate in host_crates(crates):
        if crate.folder != WORKER_FOLDER:
            lines += _crate_findings(crate, by_folder, root)
    return sorted(set(lines))


def rust_files(root: Path, folder: str) -> list[str]:
    """Every .rs file under `folder` (tests, benches and examples included), relative to `root`; build output
    (`target/`) is skipped."""
    base = root / folder
    if not base.is_dir():
        return []
    files = []
    for path in sorted(base.rglob("*.rs")):
        if "target" in path.relative_to(base).parts[:-1]:
            continue
        files.append(path.relative_to(root).as_posix())
    return files
