"""CI check 02#28, rule R2 (atrium-host/1 1.0): the host executes, never decides.

Static part: host code (the .rs files of the workspace members under host/) constructs no command type of
contract/host/schemas/commands/ (event and result types are fine, and so is decoding and matching on commands),
and no host crate depends on an orchestrator package as a normal or build dependency (D-IMP-71).
Exit 0 when clean, 1 on any finding (one line each, file:line), 2 on a usage, contract or metadata read error.

    python tools/ci/conformance/host_decides/check_host_decides.py [--root <repo>] [--metadata <file>]
        [--contract <dir>]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hd_construct  # noqa: E402
import hd_contract  # noqa: E402
import hd_crates  # noqa: E402

REPO = Path(__file__).resolve().parents[4]
RULE = "the host executes, never decides (R2, 02#28)"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="02#28: the host executes, never decides.")
    parser.add_argument("--root", type=Path, default=REPO, help="the repository (default: this checkout)")
    parser.add_argument("--metadata", type=Path, help="cargo metadata JSON to read instead of running cargo")
    parser.add_argument("--contract", type=Path, help="the atrium-host contract folder (default: <root>/contract/host)")
    return parser.parse_args(argv)


def source_findings(root: Path, crates: list[hd_crates.Crate], commands: hd_contract.Commands) -> tuple[list[str], int]:
    lines, count = [], 0
    wires = commands.wire_names()
    for crate in crates:
        for rel in hd_crates.rust_files(root, crate):
            count += 1
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            for line, title, wire in hd_construct.file_findings(text, commands.by_title, wires):
                lines.append(f"{rel}:{line}: constructs command type {title} ({wire}); {RULE}")
    return lines, count


def run(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if not root.is_dir():
        print(f"host decides check: --root {root} is not a folder", file=sys.stderr)
        return 2
    try:
        commands = hd_contract.load(args.contract or root / "contract" / "host")
        metadata = hd_crates.read_metadata(args.metadata) if args.metadata else hd_crates.run_metadata(root)
    except (hd_contract.ContractError, hd_crates.MetadataError) as error:
        print(f"host decides check: {error}", file=sys.stderr)
        return 2
    crates = hd_crates.host_crates(hd_crates.workspace_crates(metadata))
    findings, files = source_findings(root, crates, commands)
    findings += hd_crates.dependency_findings(metadata)
    for line in findings:
        print(line)
    if findings:
        print(f"host decides check: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(f"host decides check: OK ({len(crates)} crates, {files} files, {len(commands.by_title)} command types)")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as stop:  # argparse exits 2 on a usage error and 0 on --help
        return int(stop.code or 0)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
