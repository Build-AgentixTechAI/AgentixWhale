"""Lock packages that only workspace dev-dependencies reach, read from `cargo metadata` (02#24, 02 §15.4).

cargo-cyclonedx 0.5.10 leaves dev-dependency edges out of every SBOM (generator.rs `filtered_dependencies`, no
flag turns it off), because they are not in the shipped binaries. The Cargo.lock cross-check of sbom_check.py
therefore needs to know which lock packages are dev-only. That set is computed here from the resolve graph of
`cargo metadata --format-version 1 --all-features --locked` (no --filter-platform, so every target), never from
a hand-written list: walk from the workspace members along normal and build edges (shipped), then along every
edge (dev included). A package reached only by the second walk is dev-only. A package that metadata shows as
shipped stays required in the SBOMs, and a lock package that metadata does not reach at all stays required too.
Dev-only packages are still scanned: cargo-audit and cargo-deny read the whole lock.

Any problem reading the metadata is a finding; the caller then exempts nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

SHIPPED_KINDS = (None, "build")


def _walk(start: list[str], deps: dict[str, list[tuple[str, set]]], kinds: tuple | None) -> set[str]:
    seen: set[str] = set()
    stack = list(start)
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        for pkg, dep_kinds in deps.get(node, []):
            if kinds is None or dep_kinds & set(kinds):
                stack.append(pkg)
    return seen


def _graph(data: object) -> tuple[dict, dict, list[str], list[str]]:
    """(packages by id, deps by id, workspace members, problems)."""
    problems: list[str] = []
    if not isinstance(data, dict):
        return {}, {}, [], ["cargo metadata is not a JSON object"]
    packages = data.get("packages")
    resolve = data.get("resolve")
    members = data.get("workspace_members")
    if not isinstance(packages, list) or not packages:
        problems.append("cargo metadata has no packages")
    if not isinstance(resolve, dict) or not isinstance(resolve.get("nodes"), list):
        problems.append("cargo metadata has no resolve graph (run it without --no-deps)")
    if not isinstance(members, list) or not members or not all(isinstance(m, str) for m in members):
        problems.append("cargo metadata has no workspace_members")
    if problems:
        return {}, {}, [], problems
    by_id = {p["id"]: p for p in packages if isinstance(p, dict) and isinstance(p.get("id"), str)}
    deps: dict[str, list[tuple[str, set]]] = {}
    for node in resolve["nodes"]:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not isinstance(node.get("deps"), list):
            return {}, {}, [], ["cargo metadata has a malformed resolve node"]
        edges = []
        for dep in node["deps"]:
            kinds = dep.get("dep_kinds") if isinstance(dep, dict) else None
            if not isinstance(dep.get("pkg") if isinstance(dep, dict) else None, str) or not isinstance(kinds, list) \
                    or not kinds or not all(isinstance(k, dict) and "kind" in k for k in kinds):
                return {}, {}, [], [f"cargo metadata has a malformed dependency of {node['id']} (no dep_kinds)"]
            edges.append((dep["pkg"], {k["kind"] for k in kinds}))
        deps[node["id"]] = edges
    missing = [m for m in members if m not in deps or m not in by_id]
    if missing:
        return {}, {}, [], [f"cargo metadata: workspace member {missing[0]} is not in the resolve graph"]
    return by_id, deps, members, []


def _keys(ids: set[str], by_id: dict) -> set[tuple[str, str]]:
    keys = set()
    for pkg_id in ids:
        pkg = by_id.get(pkg_id)
        if isinstance(pkg, dict) and pkg.get("source"):
            keys.add((str(pkg.get("name")), str(pkg.get("version"))))
    return keys


def dev_only(metadata: Path) -> tuple[frozenset[tuple[str, str]], list[str]]:
    """(name, version) of every registry/git package reached only through workspace dev-dependencies, and the
    problems reading the metadata (with any problem the set is empty)."""
    name = metadata.as_posix()
    try:
        data = json.loads(metadata.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return frozenset(), [f"{name}: cannot read cargo metadata: {error}"]
    by_id, deps, members, problems = _graph(data)
    if problems:
        return frozenset(), [f"{name}: {line}" for line in problems]
    shipped = _keys(_walk(members, deps, SHIPPED_KINDS), by_id)
    every = _keys(_walk(members, deps, None), by_id)
    return frozenset(every - shipped), []
