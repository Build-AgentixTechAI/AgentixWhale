"""The command line, run as CI runs it: a fake repo with a planted host module, and the real repository."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys

from conftest import CHECK, FIXTURES, REAL_REPO

import check_host_decides

FINDING = re.compile(r"^host/[\w/.-]+\.rs:\d+: constructs command type \w+ \([\w.]+\); "
                     r"the host executes, never decides \(R2, 02#28\)$")


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), *args], capture_output=True, text=True, check=False)


def fake_repo(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(FIXTURES / "fake_repo", root)
    return root, ["--root", str(root), "--metadata", str(root / "metadata.json")]


def test_the_fake_repo_is_clean(tmp_path):
    _, args = fake_repo(tmp_path)
    result = run(*args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "host decides check: OK (1 crates, 1 files, 3 command types)"


def test_a_planted_host_module_fails_with_file_and_line(tmp_path):
    root, args = fake_repo(tmp_path)
    for name in ["step_start_module.rs", "timer_check.rs"]:
        shutil.copy(FIXTURES / "violations" / name, root / "host/host-x/src" / name)
    result = run(*args)
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert lines == [
        "host/host-x/src/step_start_module.rs:5: constructs command type StepStart (step.start); "
        "the host executes, never decides (R2, 02#28)",
        "host/host-x/src/timer_check.rs:8: constructs command type CheckRun (check.run); "
        "the host executes, never decides (R2, 02#28)",
    ]
    assert all(FINDING.match(line) for line in lines)


def test_a_planted_dependency_fails(tmp_path):
    result = run("--root", str(tmp_path), "--metadata", str(FIXTURES / "metadata/orchestrator_deps.json"),
                 "--contract", str(FIXTURES / "fake_repo/contract/host"))
    assert result.returncode == 1
    assert len(result.stdout.splitlines()) == 4
    assert "host/host-a/Cargo.toml: host crate buildx-host-a depends on orchestrator package" in result.stdout


def test_usage_and_read_errors_exit_2(tmp_path):
    assert run("--no-such-flag").returncode == 2
    assert run("--root", str(tmp_path / "missing")).returncode == 2
    _, args = fake_repo(tmp_path)
    assert run(*args, "--contract", str(tmp_path / "nowhere")).returncode == 2
    (tmp_path / "bad.json").write_text("{")
    assert run(*args[:2], "--metadata", str(tmp_path / "bad.json")).returncode == 2


def test_main_returns_the_exit_code(tmp_path, capsys):
    _, args = fake_repo(tmp_path)
    assert check_host_decides.main(args) == 0
    assert "OK (1 crates" in capsys.readouterr().out


def test_the_real_repository_is_clean():
    if shutil.which("cargo") is None:
        raise AssertionError("cargo is needed: the check reads cargo metadata of the real workspace")
    result = run("--root", str(REAL_REPO))
    assert result.returncode == 0, result.stdout + result.stderr
    match = re.fullmatch(r"host decides check: OK \((\d+) crates, (\d+) files, (\d+) command types\)\n",
                         result.stdout)
    assert match, result.stdout
    crates, files, types = map(int, match.groups())
    schemas = len(list((REAL_REPO / "contract/host/schemas/commands").glob("*.json")))
    assert crates >= 1 and files >= 1 and types == schemas
