"""CycloneDX 1.5 SBOM validation and the Cargo.lock cross-check, with adversarial SBOMs."""

from __future__ import annotations

import pytest
from conftest import FIXTURES, PLANTED, load_json, write_json

import sbom_check


def check(tmp_path, bom, lock=None):
    return sbom_check.check([write_json(tmp_path / "bom.json", bom)], lock)[0]


def test_the_valid_sbom_passes_with_the_planted_lock():
    findings, components, packages = sbom_check.check([FIXTURES / "sbom_valid.json"], PLANTED / "Cargo.lock")
    assert (findings, components, packages) == ([], 1, 1)


@pytest.mark.parametrize("mutate, message", [
    (lambda b: b.update(specVersion="1.4"), "specVersion is '1.4', not '1.5'"),
    (lambda b: b.update(specVersion=1.5), "specVersion is 1.5, not '1.5'"),
    (lambda b: b.update(bomFormat="SPDX"), "bomFormat is 'SPDX'"),
    (lambda b: b.update(serialNumber="3e671687-395b-41f5-a30f-a58921a69b79"), "serialNumber"),
    (lambda b: b.update(serialNumber="urn:uuid:3E671687-395B-41F5-A30F-A58921A69B79"), "serialNumber"),
    (lambda b: b.pop("serialNumber"), "serialNumber None"),
    (lambda b: b["metadata"].pop("component"), "metadata.component with a name is missing"),
    (lambda b: b.pop("metadata"), "metadata.component with a name is missing"),
    (lambda b: b.update(components={}), "components is not a list"),
    (lambda b: b["components"][0].pop("purl"), "(smallvec): component has no purl"),
    (lambda b: b["components"][0].pop("version"), "(smallvec): component has no version"),
    (lambda b: b["components"][0].update(purl="pkg:npm/smallvec@1.6.0"), "is not pkg:cargo/<name>@<version>"),
    (lambda b: b["components"][0].update(purl="pkg:cargo/smallvec"), "is not pkg:cargo/<name>@<version>"),
    (lambda b: b["components"][0].update(purl="pkg:cargo/smallvec@"), "is not pkg:cargo/<name>@<version>"),
    (lambda b: b["components"][0].update(purl="pkg:cargo/@1.6.0"), "is not pkg:cargo/<name>@<version>"),
    (lambda b: b["components"][0].update(purl="pkg:cargo/"), "is not pkg:cargo/<name>@<version>"),
    (lambda b: b["components"][0].update(purl="pkg:cargo/a%2Fb@1.0"), "is not pkg:cargo/<name>@<version>"),
    (lambda b: b["components"][0].update(name=""), "component has no name"),
    (lambda b: b["components"].append("smallvec"), "components[1]: not an object"),
])
def test_a_broken_sbom_fails_naming_what_is_wrong(tmp_path, mutate, message):
    bom = load_json("sbom_valid.json")
    mutate(bom)
    findings = check(tmp_path, bom)
    assert any(message in line for line in findings), findings


def test_a_nested_component_without_purl_fails(tmp_path):
    bom = load_json("sbom_valid.json")
    bom["components"][0]["components"] = [{"name": "inner", "version": "1.0.0"}]
    assert any("components[0] (inner): component has no purl" in line for line in check(tmp_path, bom))


def test_an_sbom_missing_a_lock_package_fails(tmp_path):
    bom = load_json("sbom_valid.json")
    bom["components"][0]["purl"] = "pkg:cargo/smallvec@1.6.1"
    [line] = check(tmp_path, bom, PLANTED / "Cargo.lock")
    assert line.endswith("Cargo.lock: smallvec 1.6.0 is not in the SBOM (no purl pkg:cargo/smallvec@1.6.0)")


def test_purl_qualifiers_and_encoding_are_ignored_in_the_cross_check(tmp_path):
    bom = load_json("sbom_valid.json")
    bom["components"][0]["purl"] = "pkg:cargo/smallvec@1.6.0?download_url=https%3A%2F%2Fx#sub"
    assert check(tmp_path, bom, PLANTED / "Cargo.lock") == []


def test_path_packages_need_no_sbom_entry(tmp_path):
    lock = tmp_path / "Cargo.lock"
    lock.write_text((PLANTED / "Cargo.lock").read_text() + '[[package]]\nname = "local"\nversion = "0.1.0"\n')
    assert check(tmp_path, load_json("sbom_valid.json"), lock) == []


def test_a_lock_with_only_path_packages_fails(tmp_path):
    lock = tmp_path / "Cargo.lock"
    lock.write_text('version = 4\n[[package]]\nname = "local"\nversion = "0.1.0"\n')
    [line] = check(tmp_path, load_json("sbom_valid.json"), lock)
    assert line.endswith("Cargo.lock: no registry, sparse or git package to check the SBOMs against")


@pytest.mark.parametrize("source", ["sparse+https://index.crates.io/", "git+https://example.com/repo#abc123"])
def test_sparse_and_git_packages_must_be_in_the_sbom(tmp_path, source):
    lock = tmp_path / "Cargo.lock"
    lock.write_text((PLANTED / "Cargo.lock").read_text()
                    + f'[[package]]\nname = "extra"\nversion = "0.2.0"\nsource = "{source}"\n')
    [line] = check(tmp_path, load_json("sbom_valid.json"), lock)
    assert line.endswith("extra 0.2.0 is not in the SBOM (no purl pkg:cargo/extra@0.2.0)")
    bom = load_json("sbom_valid.json")
    bom["components"].append({"name": "extra", "version": "0.2.0", "purl": "pkg:cargo/extra@0.2.0?vcs_url=x"})
    assert check(tmp_path, bom, lock) == []


@pytest.mark.parametrize("mutate", [lambda b: b.update(components=[]), lambda b: b.pop("components")])
def test_a_crate_without_dependencies_passes_with_empty_components(tmp_path, mutate):
    """host-bin has no dependencies; completeness comes from the Cargo.lock cross-check, not from components."""
    bom = load_json("sbom_valid.json")
    mutate(bom)
    assert check(tmp_path, bom) == []
    [line] = check(tmp_path, bom, PLANTED / "Cargo.lock")
    assert "smallvec 1.6.0 is not in the SBOM" in line


def test_an_sbom_without_metadata_component_still_fails_with_empty_components(tmp_path):
    bom = load_json("sbom_valid.json")
    bom["components"] = []
    bom["metadata"].pop("component")
    assert check(tmp_path, bom) == [f"{(tmp_path / 'bom.json').as_posix()}: metadata.component with a name is missing"]


def test_required_crates_need_an_sbom_by_component_name(tmp_path):
    path = write_json(tmp_path / "bom.json", load_json("sbom_valid.json"))
    assert sbom_check.check([path], None, ["buildx-planted-vulnerable"])[0] == []
    assert sbom_check.check([path], None, ["buildx-host-bin", "codewhale-cli"])[0] == [
        "no SBOM describes the required crate buildx-host-bin (metadata.component.name)",
        "no SBOM describes the required crate codewhale-cli (metadata.component.name)"]


def test_unreadable_inputs_fail(tmp_path):
    (tmp_path / "bad.json").write_text("{")
    assert "cannot be parsed as JSON" in sbom_check.check([tmp_path / "bad.json"])[0][0]
    assert "cannot be parsed as JSON" in sbom_check.check([tmp_path / "missing.json"])[0][0]
    assert sbom_check.check([])[0] == ["no SBOM given"]
    (tmp_path / "Cargo.lock").write_text("version = 4\n")
    assert "no [[package]] entries" in check(tmp_path, load_json("sbom_valid.json"), tmp_path / "Cargo.lock")[0]


def test_several_sboms_cover_the_lock_together(tmp_path):
    lock = tmp_path / "Cargo.lock"
    lock.write_text('version = 4\n'
                    '[[package]]\nname = "a"\nversion = "1.0.0"\nsource = "registry+https://x"\n'
                    '[[package]]\nname = "b"\nversion = "2.0.0"\nsource = "registry+https://x"\n')
    boms = []
    for name, version in [("a", "1.0.0"), ("b", "2.0.0")]:
        bom = load_json("sbom_valid.json")
        bom["components"][0].update(name=name, version=version, purl=f"pkg:cargo/{name}@{version}")
        boms.append(write_json(tmp_path / f"{name}.json", bom))
    assert sbom_check.check(boms, lock)[0] == []
    assert len(sbom_check.check(boms[:1], lock)[0]) == 1


def test_a_percent_encoded_at_sign_is_not_a_version_separator(tmp_path):
    bom = load_json("sbom_valid.json")
    bom["components"][0]["purl"] = "pkg:cargo/smallvec%401.6.0"
    assert any("is not pkg:cargo/<name>@<version>" in line for line in check(tmp_path, bom))
