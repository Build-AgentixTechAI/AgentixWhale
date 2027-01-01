"""The command line, run as CI runs it: a fake repo with planted spawns and links, and the real repository."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys

from conftest import CHECK, FIXTURES, REAL_REPO

import check_codewhale_in_job

SPAWN = FIXTURES / "spawn"
TAIL = "outside host/host-session/ (R5, 02#29)"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), *args], capture_output=True, text=True, check=False)


def fake_repo(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(FIXTURES / "fake_repo", root)
    return root, ["--root", str(root), "--metadata", str(root / "metadata.json")]


def test_the_fake_repo_is_clean_with_the_engine_spawned_in_host_session(tmp_path):
    root, args = fake_repo(tmp_path)
    assert "buildx-engine.exe" in (root / "host/host-session/src/engine.rs").read_text()
    result = run(*args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "codewhale-in-job check: OK (3 host crates, 4 files)\n"


def test_a_planted_spawn_fails_with_file_and_line(tmp_path):
    root, args = fake_repo(tmp_path)
    shutil.copy(SPAWN / "session_spawn.rs", root / "host/host-worker/src/engine.rs")
    (root / "host/host-bin/tests").mkdir()
    shutil.copy(SPAWN / "codewhale_spawns.rs", root / "host/host-bin/tests/cli.rs")
    (root / "crates/tools/src/engine.rs").write_text('fn f() {\n    std::process::Command::new("buildx-engine");\n}\n')
    result = run(*args)
    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        *[f"host/host-bin/tests/cli.rs:{line}: spawns codewhale {TAIL}" for line in (9, 10, 11, 12)],
        f"host/host-worker/src/engine.rs:7: spawns buildx-engine {TAIL}",
        f"crates/tools/src/engine.rs:2: spawns buildx-engine {TAIL}",
    ]
    assert "6 finding(s)" in result.stderr


def test_a_planted_link_fails_naming_the_crate(tmp_path):
    root, args = fake_repo(tmp_path)
    result = run("--root", str(root), "--metadata", str(FIXTURES / "metadata/violations.json"))
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert len(lines) == 8
    assert lines[0] == ("host/host-bin/Cargo.toml: host crate buildx-host-bin links codewhale-engine (normal); "
                        "only host/host-worker/ may (R5, 02#29)")
    assert run(*args[:2], "--metadata", str(FIXTURES / "metadata/allowed.json")).returncode == 0


def test_usage_and_read_errors_exit_2(tmp_path):
    assert run("--no-such-flag").returncode == 2
    assert run("--root", str(tmp_path / "missing")).returncode == 2
    (tmp_path / "bad.json").write_text("{")
    assert run("--root", str(tmp_path), "--metadata", str(tmp_path / "bad.json")).returncode == 2
    assert run("--root", str(tmp_path)).returncode == 2  # cargo metadata fails: no workspace here


def test_main_returns_the_exit_code(tmp_path, capsys):
    _, args = fake_repo(tmp_path)
    assert check_codewhale_in_job.main(args) == 0
    assert "OK (3 host crates" in capsys.readouterr().out


def test_the_real_repository_is_clean():
    if shutil.which("cargo") is None:
        raise AssertionError("cargo is needed: the check reads cargo metadata of the real workspace")
    result = run("--root", str(REAL_REPO))
    assert result.returncode == 0, result.stdout + result.stderr
    match = re.fullmatch(r"codewhale-in-job check: OK \((\d+) host crates, (\d+) files\)\n", result.stdout)
    assert match, result.stdout
    crates, files = map(int, match.groups())
    assert crates >= 1 and files >= 1
