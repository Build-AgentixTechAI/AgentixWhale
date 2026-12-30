"""Shared fixtures for the 02#30 change-tracking tests: import paths, planted tasks, throwaway repos."""

from __future__ import annotations

import copy
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))


def _task(tid: str, component: str, paths: list[str], **extra) -> dict:
    return {"id": tid, "title": tid, "phase": "1", "kind": "implementation", "component": component,
            "feature": "foundations", "paths": paths, "interfaces": [], "depends_on": [], "rules": [],
            "tests": ["unit"], "level": 1, **extra}


PLANTED = {
    "version": 1,
    "features": {"foundations": "Foundations"},
    "tasks": [
        _task("02#1", "CI conformance", ["agentixwhale:Cargo.toml", "agentixwhale:.github/workflows/"],
              also_changes="repository root; upstream CLAUDE.md and AGENTS.md replaced by BuildX's"),
        _task("02#4", "Host local link and store",
              ["agentixwhale:contract/host/", "agentixwhale:contract/launcher/"]),
        _task("02#5", "Host local link and store", ["agentixwhale:host/host-store/"]),
        _task("02#8", "Supervisor and governor", ["agentixwhale:host/host-supervisor/"]),
        _task("02#9", "Supervisor and governor", ["agentixwhale:host/host-supervisor/src/governor/"]),
        _task("02#11", "Policy enforcer", ["agentixwhale:host/host-policy/tests/corpus/*.toml"]),
        _task("02#33", "Host local link and store",
              ["agentixwhale:contract/host/schemas/events/provider_call.json"],
              adds_to=["agentixwhale:contract/host/", "contract/host/", "orchestrator/tests/"]),
        _task("03C#1", "CI conformance", ["contract/engine/"]),
    ],
}


@pytest.fixture
def planted() -> dict:
    return copy.deepcopy(PLANTED)


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True,
                              text=True, encoding="utf-8").stdout.strip()

    def commit(self, message: str, files: dict[str, str | None]) -> str:
        for name, text in files.items():
            path = self.root / name
            if text is None:
                self.git("rm", "-q", "--", name)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            self.git("add", "--", name)
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def git_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitRepo:
    """A throwaway repository with no global or system git configuration and a fixed identity."""
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
    root = tmp_path / "repo"
    root.mkdir()
    return GitRepo(root)
