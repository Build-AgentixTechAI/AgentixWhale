"""CI check 02#29, rule R5: Codewhale runs only inside a host worker, under policy (static part).

- Link rule: among the host crates (workspace members under host/), only host/host-worker/ links
  codewhale-engine (crates/engine), directly or through a non-host crate that links it (cj_crates.py).
- Spawn rule: no .rs file under host/ outside host/host-session/ starts buildx-engine(.exe) or the upstream
  `codewhale` binary by name, and no .rs file anywhere else in the repository passes a `buildx-engine` literal to
  Command::new or .join (cj_spawn.py). Test code is scanned too.
Exit 0 when clean, 1 on any finding (one line each), 2 on a usage or metadata error. The integration half (a
process monitor during integration and end-to-end runs) is pending; see README.md.

    python tools/ci/conformance/codewhale_in_job/check_codewhale_in_job.py [--root <repo>] [--metadata <file>]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cj_crates  # noqa: E402
import cj_spawn  # noqa: E402

REPO = Path(__file__).resolve().parents[4]
SESSION = cj_crates.SESSION_FOLDER + "/"
RULE = "(R5, 02#29)"
SKIPPED_DIRS = {".git", "target", "node_modules"}
OWN_FIXTURES = "tools/ci/conformance/codewhale_in_job/tests/fixtures"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="02#29: Codewhale only inside a host worker, under policy.")
    parser.add_argument("--root", type=Path, default=REPO, help="the repository (default: this checkout)")
    parser.add_argument("--metadata", type=Path, help="cargo metadata JSON to read instead of running cargo")
    return parser.parse_args(argv)


def host_files(root: Path) -> list[str]:
    """Every .rs file under host/ except host/host-session/: these get the full spawn rule."""
    return [rel for rel in cj_crates.rust_files(root, "host") if not rel.startswith(SESSION)]


def other_files(root: Path) -> list[str]:
    """Every other .rs file of the repository (not host/, not build output, not this check's own fixtures)."""
    files = []
    for folder, dirs, names in os.walk(root):
        rel_folder = Path(folder).relative_to(root).as_posix()
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS
                         and (f"{rel_folder}/{d}" if rel_folder != "." else d) not in ("host", OWN_FIXTURES))
        for name in sorted(names):
            if name.endswith(".rs"):
                files.append(name if rel_folder == "." else f"{rel_folder}/{name}")
    return files


def spawn_findings(root: Path) -> tuple[list[str], int]:
    lines, scanned = [], 0
    for rel, full in [(rel, True) for rel in host_files(root)] + [(rel, False) for rel in other_files(root)]:
        scanned += 1
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        for line, program in cj_spawn.file_findings(text, full):
            lines.append(f"{rel}:{line}: spawns {program} outside {SESSION} {RULE}")
    return lines, scanned


def run(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if not root.is_dir():
        print(f"codewhale-in-job check: --root {root} is not a folder", file=sys.stderr)
        return 2
    try:
        metadata = cj_crates.read_metadata(args.metadata) if args.metadata else cj_crates.run_metadata(root)
    except cj_crates.MetadataError as error:
        print(f"codewhale-in-job check: {error}", file=sys.stderr)
        return 2
    crates = cj_crates.host_crates(cj_crates.workspace_crates(metadata))
    findings = cj_crates.link_findings(metadata)
    spawns, files = spawn_findings(root)
    findings += spawns
    for line in findings:
        print(line)
    if findings:
        print(f"codewhale-in-job check: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(f"codewhale-in-job check: OK ({len(crates)} host crates, {files} files)")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as stop:  # argparse exits 2 on a usage error and 0 on --help
        return int(stop.code or 0)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
