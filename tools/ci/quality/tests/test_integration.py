"""Integration tests: a merge request (a branch on a throwaway git repository) with a planted violation fails
the CLI, which names the file, the line and the rule; the clean base passes."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from conftest import REAL_REPO, plant
from test_cargo import LONG_TOML, function, require

import quality_cargo as cargo


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                   capture_output=True)


def merge_request(root: Path, files: dict[str, str]) -> None:
    """Commit the clean tree on main, then the planted files on a topic branch, which stays checked out."""
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    git(root, "checkout", "-q", "-b", "topic")
    plant(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "planted")


def cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = root / "tools/ci/quality/check_quality.py"
    return subprocess.run([sys.executable, str(script), *args], cwd=root, capture_output=True, text=True,
                          check=False, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


def test_a_merge_request_with_a_planted_violation_fails_naming_file_line_and_rule(repo):
    assert cli(repo).returncode == 0
    merge_request(repo, {"host/host-a/src/b.rs": "pub fn f() {\n    println!(\"x\");\n}\n"})
    result = cli(repo)
    assert result.returncode == 1
    assert "host/host-a/src/b.rs:2: logging: `println!` outside the command-line output files" in result.stdout
    assert "crates/up" not in result.stdout
    git(repo, "checkout", "-q", "main")
    assert cli(repo).returncode == 0


def test_a_merge_request_with_a_long_function_fails_with_cargo(tmp_path):
    require("cargo", shutil.which("cargo"))
    require("cargo-machete", cargo.machete_command())
    root = tmp_path / "repo"
    shutil.copytree(REAL_REPO / "tools/ci/quality", root / "tools/ci/quality",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"))
    toml = LONG_TOML.replace("\n[workspace]\n", "")
    plant(root, {"Cargo.toml": '[workspace]\nmembers = ["host/host-long"]\nresolver = "2"\n',
                 "rust-toolchain.toml": (REAL_REPO / "rust-toolchain.toml").read_text(encoding="utf-8"),
                 "contract/host/schemas/codes.json": (REAL_REPO / "contract/host/schemas/codes.json").read_text(),
                 "host/host-long/Cargo.toml": toml, "host/host-long/src/lib.rs": function("ok", 10)})
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=root, check=True, capture_output=True)
    assert cli(root, "--cargo").returncode == 0
    merge_request(root, {"host/host-long/src/lib.rs": function("ok", 10) + function("long", 79)})
    result = cli(root, "--cargo")
    assert result.returncode == 1
    assert "host/host-long/src/lib.rs:15: function-length: this function has too many lines (81/80)" in result.stdout
