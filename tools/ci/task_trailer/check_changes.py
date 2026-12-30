"""The change-tracking check of AgentixWhale (02#30; 01 §15).

Fails the merge request (or push) when: the vendored tasks.yaml's digest differs from VENDORED.toml;
tools/ci/ownership.toml differs from a fresh generation; a commit lacks exactly one `Task: 02#<n>`
trailer with an id in tasks.yaml; a commit changes a path outside its task's paths, adds_to and
also_changes; or the change set changes a contract schema without a version bump (or, at 1.0, a
CHANGELOG "1.0 amendment" entry) or without updating that contract's tests. Each finding names the
commit, the path and the owning task and component.

Merge commits are skipped. Commits reachable from the Codewhale base (`upstream_base` in
exceptions.toml) are upstream history and never checked; the commits listed there waive the named
checks under their recorded decision.

Usage: python tools/ci/task_trailer/check_changes.py --base <rev> [--head HEAD]
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import contracts  # noqa: E402
import generate_ownership as gen  # noqa: E402
import tracking as t  # noqa: E402


def run(repo: Path, base: str, head: str, data: dict, ownership: dict, exceptions: dict,
        upstream_base: str | None) -> tuple[list[str], int]:
    """The findings over base..head, and the number of commits checked."""
    known = {task["id"] for task in data["tasks"]}
    commits = t.read_commits(repo, base, head, upstream_base)
    tasks = ownership["tasks"]
    found = t.check_trailers(commits, known, exceptions)
    found += t.check_scope(commits, tasks, known, exceptions)
    found += contracts.check_contracts(repo, base, head, commits, tasks, exceptions)
    return found, len(commits)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", required=True, help="the merge base, or the push's `before`")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--repo", type=Path, default=t.REPO)
    parser.add_argument("--tasks", type=Path, default=t.TASKS_FILE)
    parser.add_argument("--vendored", type=Path, default=t.VENDORED_FILE)
    parser.add_argument("--gaps", type=Path, default=t.PLAN_GAPS_FILE)
    parser.add_argument("--ownership", type=Path, default=t.OWNERSHIP_FILE)
    parser.add_argument("--exceptions", type=Path, default=t.EXCEPTIONS_FILE)
    parser.add_argument("--upstream-base", help="default: `upstream_base` in the exceptions file")
    args = parser.parse_args(argv)
    text, found = gen.expected(args.tasks, args.vendored, args.gaps)
    found = [f"[generated] {line}" for line in found + gen.check_generated(args.ownership, text)]
    exceptions = t.load_toml(args.exceptions)
    found += [f"[exceptions] {line}" for line in t.check_exceptions(exceptions, args.repo)]
    upstream = args.upstream_base or exceptions.get("upstream_base")
    if upstream and t.git(args.repo, "cat-file", "-e", f"{upstream}^{{commit}}", missing_ok=True) is None:
        found.append(f"[history] the upstream base {upstream[:10]} is not in this clone; fetch full history")
        upstream = None
    checked = 0
    if not found:
        more, checked = run(args.repo, args.base, args.head, t.load_tasks(args.tasks),
                            tomllib.loads(text), exceptions, upstream)
        found += more
    for line in found:
        print(line)
    if found:
        print(f"{len(found)} finding(s). Each commit carries `Task: 02#<n>` and changes only its task's "
              "paths; a schema change bumps its VERSION and updates its contract tests (01 §15).")
        return 1
    print(f"Change tracking: OK ({checked} commit(s) checked, {args.base[:10]}..{args.head})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
