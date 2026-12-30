"""CI check 02#31 (rule R6): only the effect executor, host/host-effects/, calls the code host.

Scans every `.rs` file and every Cargo.toml under host/, except host/host-effects/ itself and build output
(a `target/` folder directly under host/ or a crate). Tests count: a test that pushes is still a push.
Each call site is printed as one line (the rules and wording are in effects_rules.py):
`<file>:<line>: <what> outside the effect executor (R6, 02#31): only host/host-effects/ may call the code host`
Exit codes: 0 clean (`effects-only check: OK (<n> files scanned)`), 1 on any finding, 2 on a usage error
(an unknown option, or a --root without a host/ folder).
Usage: python tools/ci/arch/effects_only/check_effects_only.py [--root <repo>]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from effects_rules import EXECUTOR, Finding, manifest_findings, rust_findings

REPO = Path(__file__).resolve().parents[4]


def scanned_files(root: Path) -> list[Path]:
    """The host's `.rs` files and manifests, outside the executor and build output, sorted."""
    executor = Path(*EXECUTOR.strip("/").split("/"))
    files = []
    for path in (root / "host").rglob("*"):
        rel = path.relative_to(root)
        build_output = "target" in rel.parts[1:3]  # host/target/ or host/<crate>/target/
        if not path.is_file() or build_output or rel.parts[:2] == executor.parts:
            continue
        if path.suffix == ".rs" or path.name == "Cargo.toml":
            files.append(path)
    return sorted(files)


def scan(root: Path) -> tuple[int, list[Finding]]:
    files, found = scanned_files(root), []
    for path in files:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        found += manifest_findings(rel, text) if path.name == "Cargo.toml" else rust_findings(rel, text)
    return len(files), sorted(found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO, help="the repository to check (default: this one)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not (root / "host").is_dir():
        print(f"effects-only check: usage error: {root} has no host/ folder", file=sys.stderr)
        return 2
    count, found = scan(root)
    for finding in found:
        print(finding.message())
    if found:
        print(f"effects-only check: {len(found)} call site(s) outside {EXECUTOR}", file=sys.stderr)
        return 1
    print(f"effects-only check: OK ({count} files scanned)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
