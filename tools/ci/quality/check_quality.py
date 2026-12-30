"""The code-quality lints over BuildX's own crates (02#32; 01 §15). Upstream's crates are never linted.

Scope: the members of the workspace Cargo.toml whose path starts with a [scope] root of quality.toml (`host/`).
Rules, each finding printed as `<file>:<line>: <rule>: <message>`, any finding exits 1:
- file-length (> 500 lines), logging, error-reason-code: source_rules.py, on every `.rs` of each host crate.
- dependency-reason: each [dependencies], [dev-dependencies] and [build-dependencies] entry of a host crate
  (target-specific tables too) needs a reason in deps.toml `[<package>] <dep> = "why"`; a reason for a dependency
  the crate no longer has, or for a package that is not a host crate, fails too (stale).
- logging (manifests): a host crate outside the logging module may not depend on a logging crate.
- with --cargo (quality_cargo.py): `cargo clippy -D warnings` per host crate, with clippy.toml here setting
  function length (clippy::too_many_lines, threshold 80: clippy counts the body's code lines, without blank and
  comment lines) and `cargo machete` (unused-dependency).
Reason codes are codes.json's `$defs.reason_code.enum` plus reason_codes_pending.toml (codes agreed in the plan
but not yet in codes.json); a pending code that codes.json already has fails, so the overlay is removed.
Usage: python tools/ci/quality/check_quality.py [--repo PATH] [--cargo]
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

from quality_common import DEP_SECTIONS, DEPS_PATH, Finding, header_line, key_line
from source_rules import crate_findings

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CONFIG_DIR = "tools/ci/quality"


def load_toml(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def host_crates(repo: Path, roots: list[str]) -> dict[str, str]:
    """{crate folder: package name} for the workspace members under a scope root."""
    members = load_toml(repo / "Cargo.toml")["workspace"]["members"]
    folders = [m.rstrip("/") for m in members if any(f"{m.rstrip('/')}/".startswith(root) for root in roots)]
    return {folder: load_toml(repo / folder / "Cargo.toml")["package"]["name"] for folder in sorted(folders)}


def rust_files(repo: Path, folder: str) -> list[str]:
    return sorted(path.relative_to(repo).as_posix() for path in (repo / folder).rglob("*.rs")
                  if "target" not in path.relative_to(repo / folder).parts)


def reason_codes(repo: Path, config: dict) -> tuple[frozenset[str], list[Finding]]:
    """The allowed codes, and a finding for each pending code that codes.json already has."""
    settings = config["reason_codes"]
    known = frozenset(json.loads((repo / settings["codes_file"]).read_text(encoding="utf-8"))
                      ["$defs"]["reason_code"]["enum"])
    pending_path = repo / settings["pending"]
    pending = load_toml(pending_path).get("pending", {}) if pending_path.is_file() else {}
    text = pending_path.read_text(encoding="utf-8") if pending else ""
    stale = [Finding(settings["pending"], key_line(text, code, ["pending"]), "error-reason-code",
                     f"`{code}` is in {settings['codes_file']} now; remove it from the pending overlay")
             for code in sorted(set(pending) & known)]
    return known | frozenset(pending), stale


def manifest_dependencies(manifest: dict) -> dict[str, tuple[str, ...]]:
    """{dependency: (sections it appears in)} over the top-level and target-specific dependency tables."""
    tables = [manifest] + list(manifest.get("target", {}).values())
    found: dict[str, tuple[str, ...]] = {}
    for table in tables:
        for section in DEP_SECTIONS:
            for name in table.get(section, {}):
                found[name] = found.get(name, ()) + (section,)
    return found


def dependency_findings(repo: Path, crates: dict[str, str], config: dict, deps_text: str) -> list[Finding]:
    """A reason in deps.toml for each host dependency; no stale reasons; logging crates only in the module."""
    reasons, found, logging = tomllib.loads(deps_text), [], config["logging"]
    for folder, package in crates.items():
        rel = f"{folder}/Cargo.toml"
        text = (repo / rel).read_text(encoding="utf-8")
        used = manifest_dependencies(tomllib.loads(text))
        why = reasons.get(package, {})
        for name, sections in sorted(used.items()):
            line = key_line(text, name, DEP_SECTIONS)
            if not str(why.get(name, "")).strip():
                found.append(Finding(rel, line, "dependency-reason",
                                     f"`{name}` ({sections[0]}) has no reason in {DEPS_PATH} [{package}]"))
            in_module = any(f"{folder}/".startswith(root) for root in logging["logging_module"])
            if name in logging["logging_crates"] and not in_module:
                found.append(Finding(rel, line, "logging", f"depends on the logging crate `{name}`; only "
                                     f"the logging module ({', '.join(logging['logging_module'])}) may"))
        found += [Finding(DEPS_PATH, key_line(deps_text, name, [package]), "dependency-reason",
                          f"[{package}] `{name}` is not a dependency of {rel} any more; remove the line")
                  for name in sorted(set(why) - set(used))]
    found += [Finding(DEPS_PATH, header_line(deps_text, package), "dependency-reason",
                      f"[{package}] is not a host crate; remove the section")
              for package in sorted(set(reasons) - set(crates.values()))]
    return found


def clippy_threshold(repo: Path, config: dict) -> list[Finding]:
    """clippy.toml's too-many-lines-threshold is the function-length limit of quality.toml."""
    rel, limit = f"{CONFIG_DIR}/clippy.toml", config["limits"]["max_function_lines"]
    text = (repo / rel).read_text(encoding="utf-8")
    value = tomllib.loads(text).get("too-many-lines-threshold")
    return [] if value == limit else [Finding(rel, key_line(text, "too-many-lines-threshold"), "function-length",
                                              f"too-many-lines-threshold is {value}; quality.toml says {limit}")]


def source_findings(repo: Path, config: dict) -> list[Finding]:
    crates = host_crates(repo, config["scope"]["roots"])
    codes, found = reason_codes(repo, config)
    found += clippy_threshold(repo, config)
    for folder in crates:
        found += crate_findings(repo, rust_files(repo, folder), codes, config)
    deps_text = (repo / DEPS_PATH).read_text(encoding="utf-8")
    return found + dependency_findings(repo, crates, config, deps_text)


def run(repo: Path, with_cargo: bool) -> list[Finding]:
    config = load_toml(repo / CONFIG_DIR / "quality.toml")
    found = source_findings(repo, config)
    if with_cargo:
        from quality_cargo import cargo_findings
        found += cargo_findings(repo, host_crates(repo, config["scope"]["roots"]), repo / CONFIG_DIR)
    return sorted(set(found))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=REPO, help="the repository root (default: this checkout)")
    parser.add_argument("--cargo", action="store_true", help="also run cargo clippy and cargo machete")
    args = parser.parse_args(argv)
    found = run(args.repo.resolve(), args.cargo)
    if found:
        print("\n".join(map(str, found)))
        print(f"{len(found)} finding(s) (02#32). An exception needs a plan-change proposal.")
        return 1
    print("Code quality: OK (host crates)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
