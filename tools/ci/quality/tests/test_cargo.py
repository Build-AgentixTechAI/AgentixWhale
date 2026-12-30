"""Tests of the 02#32 cargo lints: the report parsers on canned output, and clippy and machete on planted
throwaway crates. Without cargo or cargo-machete those skip locally; CI sets BUILDX_QUALITY_REQUIRE_TOOLS=1,
which turns a missing tool into a failure, so a planted violation can never pass unnoticed there."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from conftest import HERE, REAL_REPO, plant

import quality_cargo as cargo

LONG_TOML = '[package]\nname = "buildx-host-long"\nversion = "0.1.0"\nedition = "2024"\n\n[workspace]\n'


def require(tool: str, found: object) -> None:
    if not found:
        if os.environ.get("BUILDX_QUALITY_REQUIRE_TOOLS") == "1":
            pytest.fail(f"{tool} is not installed")
        pytest.skip(f"{tool} is not installed")


def function(name: str, statements: int) -> str:
    """A function whose body has `statements` + 2 lines of code (clippy counts the body's code lines)."""
    return (f"pub fn {name}() -> u64 {{\n    let mut v = 0;\n"
            + "".join(f"    v += {i};\n" for i in range(statements)) + "    v\n}\n")


def test_clippy_messages_map_too_many_lines_to_function_length(tmp_path):
    span = {"is_primary": True, "file_name": "host/a/src/lib.rs", "line_start": 3}
    rows = [{"reason": "compiler-message", "message": {"level": "error", "message": "too many lines (90/80)",
                                                       "code": {"code": "clippy::too_many_lines"}, "spans": [span]}},
            {"reason": "compiler-message", "message": {"level": "error", "message": "unused variable",
                                                       "code": {"code": "unused_variables"}, "spans": [span]}},
            {"reason": "compiler-message", "message": {"level": "error", "message": "aborting", "spans": []}},
            {"reason": "build-finished", "success": False}]
    found = cargo.clippy_messages(tmp_path, "\n".join(map(json.dumps, rows)) + "\nnot json\n")
    assert [(f.path, f.line, f.rule) for f in found] == [("host/a/src/lib.rs", 3, "function-length"),
                                                           ("host/a/src/lib.rs", 3, "clippy")]


def test_machete_report_names_the_manifest_line(tmp_path):
    plant(tmp_path, {"host/a/Cargo.toml": '[package]\nname = "a"\n\n[dependencies]\nserde = "1"\nfoo = "1"\n'})
    report = ("Analyzing dependencies of crates in host/a...\ncargo-machete found the following unused "
              "dependencies in host/a:\na -- host/a/Cargo.toml:\n\tfoo\n\nIf you believe ...\n\tprost\nDone!\n")
    assert [(f.path, f.line, f.rule) for f in cargo.machete_findings(tmp_path, report)] == [
        ("host/a/Cargo.toml", 6, "unused-dependency")]


def test_a_missing_machete_is_a_finding(monkeypatch, tmp_path):
    monkeypatch.setattr(cargo, "machete_command", lambda: None)
    assert [f.rule for f in cargo.run_machete(tmp_path, ["host/a"])] == ["unused-dependency"]


@pytest.fixture
def crate(tmp_path: Path) -> Path:
    """A throwaway crate (its own workspace) on the repository's toolchain."""
    require("cargo", shutil.which("cargo"))
    plant(tmp_path, {"Cargo.toml": LONG_TOML,
                     "rust-toolchain.toml": (REAL_REPO / "rust-toolchain.toml").read_text(encoding="utf-8")})
    return tmp_path


def test_clippy_honours_the_80_line_threshold_from_clippy_toml(crate):
    plant(crate, {"src/lib.rs": function("short", 78) + function("long", 79)})
    found = cargo.run_clippy(crate, ".", "buildx-host-long", HERE, locked=False)
    assert [(f.path, f.line, f.rule) for f in found] == [("src/lib.rs", 83, "function-length")]
    assert "(81/80)" in found[0].message  # `short` has 80 lines of code and passes
    (crate / "no-conf").mkdir()
    assert cargo.run_clippy(crate, ".", "buildx-host-long", crate / "no-conf", locked=False) == []  # default 100


def test_clippy_warnings_fail(crate):
    plant(crate, {"src/lib.rs": "pub fn f() {\n    let unused = 1;\n}\n"})
    found = cargo.run_clippy(crate, ".", "buildx-host-long", HERE, locked=False)
    assert [(f.path, f.line, f.rule) for f in found] == [("src/lib.rs", 2, "clippy")]


def test_machete_finds_a_planted_unused_dependency(tmp_path):
    require("cargo-machete", cargo.machete_command())
    plant(tmp_path, {"host/a/Cargo.toml": '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2024"\n\n'
                                          '[dependencies]\nanyhow = "1"\nserde = "1"\n',
                     "host/a/src/lib.rs": "pub fn f() -> anyhow::Result<()> { Ok(()) }\n"})
    found = cargo.run_machete(tmp_path, ["host/a"])
    assert [(f.path, f.line, f.rule) for f in found] == [("host/a/Cargo.toml", 8, "unused-dependency")]
