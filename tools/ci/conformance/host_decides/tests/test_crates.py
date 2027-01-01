"""Host crates and their orchestrator dependencies, read from canned cargo metadata (02#28, D-IMP-71)."""

from __future__ import annotations

import json

import pytest
from conftest import FIXTURES

import hd_crates


def metadata(name: str) -> dict:
    return hd_crates.read_metadata(FIXTURES / "metadata" / name)


def test_host_crates_are_the_members_under_host():
    crates = hd_crates.host_crates(hd_crates.workspace_crates(metadata("orchestrator_deps.json")))
    assert [c.folder for c in crates] == ["host/host-a", "host/host-b", "host/host-c", "host/host-d"]


def test_dev_dependencies_and_non_host_crates_are_allowed():
    assert hd_crates.dependency_findings(metadata("clean.json")) == []


def test_normal_build_path_and_transitive_dependencies_fail():
    assert hd_crates.dependency_findings(metadata("orchestrator_deps.json")) == [
        "host/host-a/Cargo.toml: host crate buildx-host-a depends on orchestrator package simulated-orchestrator "
        "(normal) (R2, 02#28)",
        "host/host-b/Cargo.toml: host crate buildx-host-b depends on orchestrator package orchestrator-client "
        "(build) (R2, 02#28)",
        "host/host-c/Cargo.toml: host crate buildx-host-c depends on orchestrator package sim-harness "
        "(normal) (R2, 02#28)",
        "host/host-d/Cargo.toml: host crate buildx-host-d depends on orchestrator package simulated-orchestrator "
        "(normal via shared) (R2, 02#28)",
    ]


def test_the_orchestrator_package_rule():
    assert hd_crates.is_orchestrator("buildx-orchestrator-client", None)
    assert hd_crates.is_orchestrator("Orchestrator", None)
    assert hd_crates.is_orchestrator("harness", "testing/simulated-orchestrator")
    assert hd_crates.is_orchestrator("harness", "testing/simulated-orchestrator/harness")
    assert not hd_crates.is_orchestrator("harness", "testing/simulated-orchestrator-x")
    assert not hd_crates.is_orchestrator("buildx-host-store", "host/host-store")


def test_rust_files_skip_tests_benches_and_examples(tmp_path):
    for rel in ["src/lib.rs", "src/a/b.rs", "build.rs", "tests/t.rs", "benches/b.rs", "examples/e.rs"]:
        (tmp_path / "host/host-x" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "host/host-x" / rel).write_text("")
    crate = hd_crates.Crate("buildx-host-x", "host/host-x")
    assert hd_crates.rust_files(tmp_path, crate) == [
        "host/host-x/build.rs", "host/host-x/src/a/b.rs", "host/host-x/src/lib.rs"]


@pytest.mark.parametrize("text", ["{not json", "[]", json.dumps({"packages": []})])
def test_unreadable_metadata_is_an_error(tmp_path, text):
    path = tmp_path / "metadata.json"
    path.write_text(text)
    with pytest.raises(hd_crates.MetadataError):
        hd_crates.read_metadata(path)
