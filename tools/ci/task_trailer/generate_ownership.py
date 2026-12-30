"""Generate tools/ci/ownership.toml from the pinned tasks.yaml and plan_gaps.toml (02#30; 01 §15).

Usage: python tools/ci/task_trailer/generate_ownership.py          # write the map
       python tools/ci/task_trailer/generate_ownership.py --check  # fail on a hand edit or a stale map
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tracking as t  # noqa: E402


def expected(tasks: Path, vendored: Path, gaps: Path) -> tuple[str, list[str]]:
    """The map's text, and the findings that stop it being trusted (digest, overlay)."""
    found = t.check_digest(tasks, vendored)
    data, gap_data = t.load_tasks(tasks), t.load_toml(gaps)
    found += t.check_gaps(data, gap_data)
    return t.render_map(data, gap_data, t.load_toml(vendored)), found


def check_generated(ownership: Path, text: str) -> list[str]:
    actual = ownership.read_text(encoding="utf-8").replace("\r\n", "\n") if ownership.exists() else ""
    if actual == text:
        return []
    have, want = actual.splitlines(), text.splitlines()
    for number, (a, b) in enumerate(zip(have, want), start=1):
        if a != b:
            return [f"{ownership.name}:{number}: differs from the generated text (hand edit or stale map)"
                    f"\n    expected: {b}\n    found:    {a}"]
    return [f"{ownership.name}: {len(have)} lines, the generator gives {len(want)} (hand edit or stale map)"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="fail instead of writing")
    parser.add_argument("--tasks", type=Path, default=t.TASKS_FILE)
    parser.add_argument("--vendored", type=Path, default=t.VENDORED_FILE)
    parser.add_argument("--gaps", type=Path, default=t.PLAN_GAPS_FILE)
    parser.add_argument("--ownership", type=Path, default=t.OWNERSHIP_FILE)
    args = parser.parse_args(argv)
    text, found = expected(args.tasks, args.vendored, args.gaps)
    if not found:
        if args.check:
            found = check_generated(args.ownership, text)
        else:
            with args.ownership.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
    for line in found:
        print(f"[generated] {line}")
    if found:
        print(f"{len(found)} finding(s)." + ("" if args.check else " Nothing was written."))
        return 1
    print(f"{args.ownership.name}: " + ("OK" if args.check else "written"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
