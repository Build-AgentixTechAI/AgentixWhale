"""CI checks of the pinned Codewhale tree (02#2; 02 §2.2, §5.9).

    python tools/build-codewhale/check.py patches [--rev HEAD]   # engine/codewhale.lock against crates/
    python tools/build-codewhale/check.py fields                 # EngineConfig against engine/engine-config.fields
    python tools/build-codewhale/check.py fields --write         # rewrite the record (a pin move or a patch)
    python tools/build-codewhale/check.py digest [--rev HEAD]    # print the patch digest the lock must carry

Exit 0 when clean, 1 on any finding (one line each), 2 on a usage error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_config_fields  # noqa: E402
import patch_check  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def _report(name: str, findings: list[str], notes: list[str], ok: str) -> int:
    for line in notes:
        print(f"note: {line}", file=sys.stderr)
    for line in findings:
        print(line)
    if findings:
        print(f"build-codewhale {name}: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(f"build-codewhale {name}: OK ({ok})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=REPO)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("patches", "digest"):
        subs.add_parser(name).add_argument("--rev", default="HEAD")
    subs.add_parser("fields").add_argument("--write", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code or 0)
    if args.command == "patches":
        report = patch_check.check(args.repo, args.rev)
        return _report("patches", report.findings, report.notes, "the lock matches crates/ and PATCHES.md")
    if args.command == "digest":
        lock, problem = patch_check.read_lock(args.repo, args.rev)
        if lock is None or not isinstance(lock.get("commit"), str):
            print(problem or "engine/codewhale.lock has no commit", file=sys.stderr)
            return 1
        files = patch_check.changed_crate_files(args.repo, lock["commit"], args.rev)
        print(patch_check.patch_digest(args.repo, args.rev, files))
        return 0
    if args.write:
        pairs = engine_config_fields.fields((args.repo / engine_config_fields.SOURCE).read_text(encoding="utf-8"))
        (args.repo / engine_config_fields.RECORD).write_text(
            "# The fields of Codewhale's EngineConfig at the pin (02#2 drift test, upstream half).\n"
            "# Regenerate with: python tools/build-codewhale/check.py fields --write\n"
            + engine_config_fields.render(pairs), encoding="utf-8", newline="\n")
        print(f"build-codewhale fields: wrote {len(pairs)} fields")
        return 0
    findings = engine_config_fields.check(args.repo)
    return _report("fields", findings, [], "EngineConfig matches engine/engine-config.fields")


if __name__ == "__main__":
    sys.exit(main())
