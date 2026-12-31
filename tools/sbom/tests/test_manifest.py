"""Attach an SBOM to the provisional release manifest by hash, then verify it; tampering fails."""

from __future__ import annotations

import json
import shutil

import pytest
from conftest import FIXTURES, load_json, write_json

import manifest

HOST = "buildx-host-x86_64-unknown-linux-gnu"
CLI = "codewhale-x86_64-unknown-linux-gnu"


@pytest.fixture
def release(tmp_path):
    shutil.copy(FIXTURES / "release_manifest.json", tmp_path / "manifest.json")
    (tmp_path / "sbom").mkdir()
    shutil.copy(FIXTURES / "sbom_valid.json", tmp_path / "sbom" / "host.cdx.json")
    shutil.copy(FIXTURES / "sbom_valid.json", tmp_path / "sbom" / "cli.cdx.json")
    return tmp_path


def attach_both(root):
    manifest.attach(root / "manifest.json", HOST, root / "sbom" / "host.cdx.json")
    return manifest.attach(root / "manifest.json", CLI, root / "sbom" / "cli.cdx.json")


def test_attach_then_verify_passes(release):
    digest = attach_both(release)
    assert digest == manifest.sha256(release / "sbom" / "cli.cdx.json")
    entry = json.loads((release / "manifest.json").read_text())["artifacts"][1]["sbom"]
    assert entry == {"path": "sbom/cli.cdx.json", "sha256": digest, "format": "cyclonedx-1.5"}
    assert manifest.verify(release / "manifest.json") == ([], 2)


def test_a_tampered_sbom_fails(release):
    attach_both(release)
    path = release / "sbom" / "host.cdx.json"
    path.write_text(path.read_text().replace("1.6.0", "1.6.1"))
    [line] = manifest.verify(release / "manifest.json")[0]
    assert line.startswith(f"artifact {HOST}: sbom sbom/host.cdx.json has sha256 ") and "the manifest says" in line


def test_a_tampered_hash_in_the_manifest_fails(release):
    attach_both(release)
    data = json.loads((release / "manifest.json").read_text())
    data["artifacts"][0]["sbom"]["sha256"] = "0" * 64
    write_json(release / "manifest.json", data)
    assert "the manifest says 0000" in manifest.verify(release / "manifest.json")[0][0]


def test_a_missing_sbom_entry_fails(release):
    manifest.attach(release / "manifest.json", HOST, release / "sbom" / "host.cdx.json")
    assert manifest.verify(release / "manifest.json")[0] == [f"artifact {CLI}: no sbom entry"]


def test_a_missing_sbom_file_and_bad_entries_fail(release):
    attach_both(release)
    (release / "sbom" / "cli.cdx.json").unlink()
    data = json.loads((release / "manifest.json").read_text())
    data["artifacts"][0]["sbom"].update(path="../outside.json", format="spdx")
    write_json(release / "manifest.json", data)
    findings = manifest.verify(release / "manifest.json")[0]
    assert any("format is 'spdx'" in line for line in findings)
    assert any("resolves to" in line and "outside the manifest's folder" in line for line in findings)
    assert any(f"artifact {CLI}: sbom file sbom/cli.cdx.json is missing" == line for line in findings)


def test_an_attached_sbom_that_later_fails_the_check_fails(release):
    attach_both(release)
    bom = load_json("sbom_valid.json")
    bom["specVersion"] = "1.4"
    write_json(release / "sbom" / "cli.cdx.json", bom)
    data = json.loads((release / "manifest.json").read_text())
    data["artifacts"][1]["sbom"]["sha256"] = manifest.sha256(release / "sbom" / "cli.cdx.json")
    write_json(release / "manifest.json", data)
    assert any("specVersion is '1.4'" in line for line in manifest.verify(release / "manifest.json")[0])


def test_attach_refuses_bad_input(release, tmp_path_factory):
    with pytest.raises(manifest.ManifestError, match="0 artifacts named 'nope'"):
        manifest.attach(release / "manifest.json", "nope", release / "sbom" / "host.cdx.json")
    bom = load_json("sbom_valid.json")
    bom["metadata"].pop("component")
    write_json(release / "sbom" / "bad.json", bom)
    with pytest.raises(manifest.ManifestError, match="SBOM fails the check"):
        manifest.attach(release / "manifest.json", HOST, release / "sbom" / "bad.json")
    outside = tmp_path_factory.mktemp("elsewhere") / "x.json"
    shutil.copy(FIXTURES / "sbom_valid.json", outside)
    with pytest.raises(manifest.ManifestError, match="not under the manifest's folder"):
        manifest.attach(release / "manifest.json", HOST, outside)
    (release / "manifest.json").write_text('{"artifacts": []}')
    with pytest.raises(manifest.ManifestError, match="no non-empty `artifacts` list"):
        manifest.verify(release / "manifest.json")


def test_a_symlink_out_of_the_manifest_folder_fails(release, tmp_path_factory):
    attach_both(release)
    outside = tmp_path_factory.mktemp("outside") / "host.cdx.json"
    shutil.copy(release / "sbom" / "host.cdx.json", outside)
    (release / "sbom" / "host.cdx.json").unlink()
    (release / "sbom" / "host.cdx.json").symlink_to(outside)
    [line] = manifest.verify(release / "manifest.json")[0]
    assert line.startswith(f"artifact {HOST}: sbom path 'sbom/host.cdx.json' resolves to ")
    assert line.endswith("outside the manifest's folder")


def test_an_absolute_sbom_path_fails(release):
    attach_both(release)
    data = json.loads((release / "manifest.json").read_text())
    data["artifacts"][0]["sbom"]["path"] = str(release / "sbom" / "host.cdx.json")
    write_json(release / "manifest.json", data)
    assert "is not a relative path" in manifest.verify(release / "manifest.json")[0][0]


def test_an_sbom_without_components_needs_dependency_free(release):
    bom = load_json("sbom_valid.json")
    bom["components"] = []
    write_json(release / "sbom" / "host.cdx.json", bom)
    attach_both(release)
    findings, _ = manifest.verify(release / "manifest.json")
    assert len(findings) == 1 and "lists no components" in findings[0]
    data = json.loads((release / "manifest.json").read_text())
    data["artifacts"][0]["dependency_free"] = True
    write_json(release / "manifest.json", data)
    assert manifest.verify(release / "manifest.json") == ([], 2)
