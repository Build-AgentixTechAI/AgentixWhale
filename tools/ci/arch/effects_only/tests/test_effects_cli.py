"""Integration tests of the 02#31 CLI as a subprocess: a merge request (a branch on a throwaway git repository)
that adds a `git push` outside the effect executor fails naming the file and line; this repository passes."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from conftest import HERE, PLANTED, REAL_REPO, plant

SCRIPT = HERE / "check_effects_only.py"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   cwd=root, check=True, capture_output=True)


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


def test_a_merge_request_adding_a_git_push_outside_the_executor_fails(repo):
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    clean = run("--root", str(repo))
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert clean.stdout.startswith("effects-only check: OK (")
    git(repo, "checkout", "-q", "-b", "topic")
    plant(repo, {"host/host-a/src/publish.rs": (PLANTED / "command_chain.rs").read_text(encoding="utf-8")})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "planted")
    result = run("--root", str(repo))
    assert result.returncode == 1
    assert result.stdout == ("host/host-a/src/publish.rs:7: git push outside the effect executor (R6, 02#31): "
                             "only host/host-effects/ may call the code host\n")
    assert "1 call site(s) outside host/host-effects/" in result.stderr
    git(repo, "checkout", "-q", "main")
    assert run("--root", str(repo)).returncode == 0


def test_the_same_push_inside_the_executor_passes(repo):
    plant(repo, {"host/host-effects/src/publish.rs": (PLANTED / "command_chain.rs").read_text(encoding="utf-8")})
    assert run("--root", str(repo)).returncode == 0


def test_this_repository_passes():
    result = run("--root", str(REAL_REPO))
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith("effects-only check: OK (")


def test_a_usage_error_exits_2(tmp_path):
    assert run("--root", str(tmp_path)).returncode == 2
    assert run("--no-such-option").returncode == 2
