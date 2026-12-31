"""The separate dev-only SBOM: every lock package is in a shipped SBOM or in it, and it holds exactly the
dev-only set of the same lock's cargo metadata (false, missing and mislabelled entries fail)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from conftest import CHECK, write_json
from test_dev_only import LOCKED, SHIPPED, _bom, _broken, _lock, _meta

import dev_only
import dev_sbom
import sbom_check

DEV = ["devchild", "devonly"]


def _dev(tmp_path, mutate=None):
    bom, problems = dev_sbom.build(_meta(tmp_path), _lock(tmp_path, LOCKED),
                                   serial="urn:uuid:3e671687-395b-41f5-a30f-a58921a69b80",
                                   timestamp="2026-12-31T00:00:00Z")
    assert problems == []
    if mutate:
        mutate(bom)
    return write_json(tmp_path / dev_sbom.FILENAME, bom)


def _check(tmp_path, dev_path, shipped=SHIPPED, locked=LOCKED, dev=None):
    if dev is None:
        dev, problems = dev_only.dev_only(_meta(tmp_path), _lock(tmp_path, locked))
        assert problems == []
    return sbom_check.check([_bom(tmp_path, shipped)], _lock(tmp_path, locked), None, dev_path, dev)[0]


def test_the_dev_sbom_is_valid_cyclonedx_with_exactly_the_dev_only_packages(tmp_path):
    bom = json.loads(_dev(tmp_path).read_text(encoding="utf-8"))
    assert sbom_check.check_bom(bom, "dev").findings == []
    assert dev_sbom.is_dev_sbom(bom)
    assert [c["name"] for c in bom["components"]] == DEV
    assert all(c["scope"] == "excluded" and c["purl"] == f"pkg:cargo/{c['name']}@1.0.0" for c in bom["components"])


def test_shipped_and_dev_sboms_together_cover_the_lock(tmp_path):
    assert _check(tmp_path, _dev(tmp_path)) == []


def test_without_the_dev_sbom_the_dev_only_packages_fail(tmp_path):
    findings = sbom_check.check([_bom(tmp_path, SHIPPED)], _lock(tmp_path, LOCKED))[0]
    assert sorted(f.split(": ")[1].split(" ")[0] for f in findings) == DEV


@pytest.mark.parametrize("dropped", SHIPPED)
def test_a_shipped_package_missing_from_the_shipped_sboms_fails(tmp_path, dropped):
    findings = _check(tmp_path, _dev(tmp_path), shipped=[n for n in SHIPPED if n != dropped])
    assert findings == [f"{tmp_path.as_posix()}/Cargo.lock: {dropped} 1.0.0 is not in the SBOM "
                        f"(no purl pkg:cargo/{dropped}@1.0.0)"]


def _add(name):
    return lambda b: b["components"].append(
        {"type": "library", "name": name, "version": "1.0.0", "scope": "excluded", "purl": f"pkg:cargo/{name}@1.0.0",
         "properties": [{"name": dev_sbom.DEP_KIND, "value": dev_sbom.MARK}]})


@pytest.mark.parametrize("mutate, message", [
    (_add("smallvec"), "pkg:cargo/smallvec@1.0.0 is not dev-only by cargo metadata (false entry)"),
    (_add("ghost"), "pkg:cargo/ghost@1.0.0 is not dev-only by cargo metadata (false entry)"),
    (lambda b: b["components"].pop(0), "dev-only pkg:cargo/devchild@1.0.0 is missing"),
    (lambda b: b.update(components=[]), "dev-only pkg:cargo/devonly@1.0.0 is missing"),
    (lambda b: b["components"][0].update(scope="required"), "scope is 'required', not 'excluded'"),
    (lambda b: b["components"][0].pop("scope"), "scope is None, not 'excluded'"),
    (lambda b: b["components"][0].update(properties=[]), "no property buildx:dependency-kind = dev-only"),
    (lambda b: b["metadata"].pop("properties"), "not the dev-only SBOM"),
    (lambda b: b["components"][0].update(components=[{"name": "x", "version": "1", "purl": "pkg:cargo/x@1"}]),
     "nested components are not allowed"),
    (lambda b: b.update(specVersion="1.4"), "specVersion is '1.4', not '1.5'"),
    (lambda b: b["components"][0].update(purl="pkg:cargo/devchild@9.9.9"), "devchild@9.9.9 is not dev-only"),
    # From the second review: a false name, version, qualifier, bom-ref or a repeated entry.
    (lambda b: b["components"][0].update(name="openssl", version="0.0.1"),
     "purl 'pkg:cargo/devchild@1.0.0' is not exactly 'pkg:cargo/openssl@0.0.1'"),
    (lambda b: b["components"][0].update(purl="pkg:cargo/devchild@1.0.0?repository_url=https://evil.invalid"),
     "(name, version, no qualifiers)"),
    (lambda b: b["components"][0].update(**{"bom-ref": "x"}), "bom-ref 'x' is not <lock source>#devchild@1.0.0"),
    (lambda b: b["components"][0].update(**{"bom-ref": "evil#devchild@1.0.0"}), "bom-ref 'evil#devchild@1.0.0'"),
    (lambda b: b["components"].append(dict(b["components"][0])), "purl 'pkg:cargo/devchild@1.0.0' is listed twice"),
    (lambda b: b["components"][1].update(**{"bom-ref": b["components"][0]["bom-ref"]}), "is listed twice"),
])
def test_a_wrong_dev_sbom_fails_and_its_packages_are_then_uncovered(tmp_path, mutate, message):
    findings = _check(tmp_path, _dev(tmp_path, mutate))
    assert any(message in line for line in findings), findings
    # A broken dev SBOM covers nothing: the dev-only lock packages fail as not in any SBOM.
    assert sum("is not in the SBOM (no purl" in line for line in findings) == 2


def test_a_dev_entry_that_a_shipped_sbom_contains_fails_independently_of_metadata(tmp_path):
    # Metadata that wrongly calls smallvec dev-only (as a bug in dev_only.py would): cargo-cyclonedx still ships it.
    dev = frozenset({("devonly", "1.0.0"), ("devchild", "1.0.0"), ("smallvec", "1.0.0")})
    findings = _check(tmp_path, _dev(tmp_path, _add("smallvec")), dev=dev)
    assert any("smallvec@1.0.0 is listed as dev-only but a shipped SBOM (cargo-cyclonedx) contains it" in line
               for line in findings), findings
    # The dev SBOM then covers nothing: both dev-only lock packages are uncovered.
    assert sum("is not in the SBOM (no purl" in line for line in findings) == 2


def test_the_dev_sbom_given_as_a_shipped_sbom_fails(tmp_path):
    dev_path = _dev(tmp_path)
    findings = sbom_check.check([_bom(tmp_path, SHIPPED), dev_path], _lock(tmp_path, LOCKED))[0]
    assert any("the dev-only SBOM (or a dev-only component) is given as a" in line for line in findings), findings


def test_a_shipped_sbom_with_a_dev_only_component_fails(tmp_path):
    bom = json.loads(_bom(tmp_path, SHIPPED).read_text(encoding="utf-8"))
    bom["components"][0]["properties"] = [{"name": dev_sbom.DEP_KIND, "value": dev_sbom.MARK}]
    findings = sbom_check.check([write_json(tmp_path / "s.json", bom)], _lock(tmp_path, SHIPPED))[0]
    assert any("a dev-only component) is given as a shipped SBOM" in line for line in findings), findings


def test_a_nested_dev_only_component_in_a_shipped_sbom_fails(tmp_path):
    bom = json.loads(_bom(tmp_path, SHIPPED).read_text(encoding="utf-8"))
    bom["components"][0]["components"] = [{"name": "devonly", "version": "1.0.0", "purl": "pkg:cargo/devonly@1.0.0",
                                           "properties": [{"name": dev_sbom.DEP_KIND, "value": dev_sbom.MARK}]}]
    findings = sbom_check.check([write_json(tmp_path / "s.json", bom)], _lock(tmp_path, SHIPPED))[0]
    assert any("a dev-only component) is given as a shipped SBOM" in line for line in findings), findings


def test_a_failed_dev_sbom_run_removes_an_earlier_file(tmp_path):
    out = _dev(tmp_path)
    result = run("dev-sbom", "--metadata", str(_meta(tmp_path)), "--lock", str(_lock(tmp_path, LOCKED + ["x"])),
                 "--out", str(out))
    assert result.returncode == 1 and not out.exists()


def test_no_dev_sbom_is_built_from_bad_or_foreign_metadata(tmp_path):
    bom, problems = dev_sbom.build(_meta(tmp_path, _broken(lambda d: d.update(resolve=None))),
                                   _lock(tmp_path, LOCKED))
    assert bom is None and "no resolve graph" in problems[0]
    bom, problems = dev_sbom.build(_meta(tmp_path), _lock(tmp_path, LOCKED + ["stray"]))
    assert bom is None and "the metadata was not made from this lock" in problems[0]


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), *args], capture_output=True, text=True, check=False)


def test_cli_writes_the_dev_sbom_and_the_check_passes_with_it(tmp_path):
    lock, meta, out = _lock(tmp_path, LOCKED), _meta(tmp_path), tmp_path / "dev" / dev_sbom.FILENAME
    result = run("dev-sbom", "--metadata", str(meta), "--lock", str(lock), "--out", str(out))
    assert result.returncode == 0, result.stdout + result.stderr
    result = run("sbom", str(_bom(tmp_path, SHIPPED)), "--lock", str(lock), "--dev-sbom", str(out),
                 "--metadata", str(meta))
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ("supply chain sbom: OK (1 SBOMs, 4 components, 6 lock packages "
                             "(2 of them in the dev-only SBOM))\n")


def test_cli_dev_sbom_fails_and_writes_nothing_on_foreign_metadata(tmp_path):
    out = tmp_path / dev_sbom.FILENAME
    result = run("dev-sbom", "--metadata", str(_meta(tmp_path)), "--lock", str(_lock(tmp_path, LOCKED + ["x"])),
                 "--out", str(out))
    assert result.returncode == 1 and not out.exists()


def test_cli_with_bad_metadata_fails_strictly(tmp_path):
    lock, out = _lock(tmp_path, LOCKED), _dev(tmp_path)
    bad = write_json(tmp_path / "bad.json", _broken(lambda d: d.update(resolve=None)))
    result = run("sbom", str(_bom(tmp_path, SHIPPED)), "--lock", str(lock), "--dev-sbom", str(out),
                 "--metadata", str(bad))
    assert result.returncode == 1
    assert "no resolve graph" in result.stdout.splitlines()[0]
    assert sum("is not in the SBOM (no purl" in line for line in result.stdout.splitlines()) == 2


@pytest.mark.parametrize("extra", [["--metadata", "m.json"], ["--dev-sbom", "d.json"]])
def test_cli_dev_sbom_and_metadata_go_together(tmp_path, extra):
    result = run("sbom", str(_bom(tmp_path, SHIPPED)), "--lock", str(_lock(tmp_path, LOCKED)), *extra)
    assert result.returncode == 2

