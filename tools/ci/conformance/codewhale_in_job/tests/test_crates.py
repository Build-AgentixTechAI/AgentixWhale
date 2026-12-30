"""The link rule on canned cargo metadata: only host/host-worker/ links codewhale-engine."""

from __future__ import annotations

import json

import pytest
from conftest import FIXTURES

import cj_crates

TAIL = "; only host/host-worker/ may (R5, 02#29)"


def load(name: str) -> dict:
    return cj_crates.read_metadata(FIXTURES / "metadata" / name)


def finding(folder: str, package: str, how: str) -> str:
    return f"{folder}/Cargo.toml: host crate {package} links codewhale-engine ({how}){TAIL}"


@pytest.fixture(scope="module")
def violations() -> list[str]:
    return cj_crates.link_findings(load("violations.json"))


def test_host_bin_depending_on_the_engine_directly_fails(violations):
    assert finding("host/host-bin", "buildx-host-bin", "normal") in violations


def test_a_build_dependency_fails(violations):
    assert finding("host/host-x", "buildx-host-x", "build") in violations


def test_an_upstream_crate_that_links_the_engine_fails(violations):
    assert finding("host/host-y", "buildx-host-y", "normal via codewhale-tui") in violations


def test_a_dev_dependency_fails_outside_the_worker(violations):
    assert finding("host/host-z", "buildx-host-z", "dev") in violations
    assert finding("host/host-c", "buildx-host-c", "dev via codewhale-cli -> codewhale-tui") in violations


def test_the_engine_is_matched_by_name_and_by_path(violations):
    assert finding("host/host-r", "buildx-host-r", "normal") in violations  # no path: by package name
    assert finding("host/host-p", "buildx-host-p", "normal") in violations  # other name: by path


def test_crates_are_told_apart_by_manifest_path_not_name(violations):
    assert finding("host/not-the-worker", "buildx-host-worker", "normal") in violations


def test_every_planted_violation_and_nothing_else(violations):
    assert len(violations) == 8
    assert not any(line.startswith(("crates/", "host/host-worker/")) for line in violations)


def test_the_worker_and_reach_through_it_are_allowed():
    metadata = load("allowed.json")
    assert cj_crates.link_findings(metadata) == []
    folders = [crate.folder for crate in cj_crates.host_crates(cj_crates.workspace_crates(metadata))]
    assert folders == ["host/host-bin", "host/host-session", "host/host-worker"]


def test_non_members_and_paths_outside_the_workspace_are_ignored():
    metadata = load("violations.json")
    metadata["workspace_members"] = [p["id"] for p in metadata["packages"] if p["name"] != "buildx-host-bin"]
    metadata["packages"].append({"name": "buildx-host-far", "id": "far", "manifest_path": "/elsewhere/Cargo.toml",
                                 "dependencies": []})
    lines = cj_crates.link_findings(metadata)
    assert len(lines) == 7 and not any("host-bin" in line for line in lines)


def test_unreadable_metadata_is_an_error(tmp_path):
    (tmp_path / "bad.json").write_text("{")
    (tmp_path / "list.json").write_text(json.dumps([1]))
    for name in ["bad.json", "list.json", "missing.json"]:
        with pytest.raises(cj_crates.MetadataError):
            cj_crates.read_metadata(tmp_path / name)


def test_cargo_failure_is_an_error(tmp_path):
    with pytest.raises(cj_crates.MetadataError):
        cj_crates.run_metadata(tmp_path)  # no Cargo.toml here (or no cargo at all)


def test_rust_files_include_tests_and_skip_build_output(tmp_path):
    for rel in ["host/a/src/lib.rs", "host/a/tests/t.rs", "host/a/target/debug/build/x.rs", "host/a/README.md"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    assert cj_crates.rust_files(tmp_path, "host") == ["host/a/src/lib.rs", "host/a/tests/t.rs"]
    assert cj_crates.rust_files(tmp_path, "nowhere") == []
