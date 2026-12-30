"""The contract-version check of AgentixWhale (02#30; 01 §15).

A schema change in the change set bumps the contract's VERSION, or, while VERSION is still 1.0 (before
the Phase 1 freeze), adds a CHANGELOG "1.0 amendment" entry; and the same change set updates that
contract's tests. Each finding names the commit, the path and the owning task.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import tracking as t


@dataclass(frozen=True)
class Contract:
    name: str
    root: str
    schemas: tuple[str, ...]
    version_file: str
    changelog: str
    tests: tuple[str, ...]


CONTRACTS = (
    Contract("atrium-host/1", "contract/host/",
             ("contract/host/schemas/", "contract/host/*.schema.json", "contract/host/export/",
              "contract/host/artifacts/"),
             "contract/host/VERSION", "contract/host/CHANGELOG.md", ("contract/host/conformance/",)),
    Contract("launcher-pipe/1", "contract/launcher/", ("contract/launcher/*.schema.json",),
             "contract/launcher/VERSION", "contract/launcher/CHANGELOG.md", ("contract/launcher/tests/",)),
)


def _version(repo: Path, rev: str, path: str) -> str | None:
    text = t.git(repo, "show", f"{rev}:{path}", missing_ok=True)
    return text.strip() if text is not None else None


def _adds_amendment(repo: Path, commit: t.Commit, changelog: str) -> bool:
    if changelog not in commit.paths:
        return False
    diff = t.git(repo, "show", "--format=", commit.sha, "--", changelog) or ""
    return any(line.startswith("+") and not line.startswith("+++") and "1.0 amendment" in line
               for line in diff.splitlines())


def check_contracts(repo: Path, base: str, head: str, commits: list[t.Commit], tasks: dict,
                    exceptions: dict, contracts: tuple[Contract, ...] = CONTRACTS) -> list[str]:
    """01 §15: a schema change in the change set (base..head) bumps the contract's VERSION, or, while
    VERSION is still 1.0 (before the Phase 1 freeze), adds a CHANGELOG "1.0 amendment" entry; and the
    same change set updates the contract tests. A contract new in the range needs neither."""
    checked = [c for c in commits if not t.waived(c, "contract", exceptions)]
    found = []
    for contract in contracts:
        touches = [(c, p) for c in checked for p in c.paths if any(t.covers(s, p) for s in contract.schemas)]
        if not touches:
            continue
        before = _version(repo, base, contract.version_file)
        if before is None:
            continue
        after = _version(repo, head, contract.version_file)
        bumped = after is not None and after != before  # a deleted VERSION is not a bump
        amended = (not bumped and before.endswith("/1.0")
                   and any(_adds_amendment(repo, c, contract.changelog) for c in checked))
        tested = any(t.covers(d, p) for c in checked for p in c.paths for d in contract.tests)
        for commit, path in touches:
            who = t.owner_of(path, tasks)
            if not (bumped or amended):
                found.append(f"[contract] {commit.label()}: `{path}` changes {contract.name} without a "
                             f"version bump in {contract.version_file} (now {before}) or a "
                             f"{contract.changelog} \"1.0 amendment\" entry (allowed only at 1.0); {who}")
            if not tested:
                found.append(f"[contract] {commit.label()}: `{path}` changes {contract.name} but the change "
                             f"set updates no contract tests under {', '.join(contract.tests)}; {who}")
    return found
