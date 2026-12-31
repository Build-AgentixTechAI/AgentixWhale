"""The dev-only exemption of the Cargo.lock cross-check: computed from cargo metadata, and it fails closed."""

from __future__ import annotations

import copy
import json
import subprocess
import sys

import pytest
from conftest import CHECK, write_json

import dev_only
import sbom_check

REG = "registry+https://github.com/rust-lang/crates.io-index"


def _pkg(name: str, version: str = "1.0.0", source: str | None = REG) -> dict:
    return {"id": f"{name}@{version}", "name": name, "version": version, "source": source}


def _dep(pkg: str, *kinds: str | None, target: str | None = None) -> dict:
    return {"name": pkg.split("@")[0], "pkg": pkg, "dep_kinds": [{"kind": k, "target": target} for k in kinds]}


# app and lib are workspace members. app: smallvec (normal), cc (build), winapi (normal, windows only),
# devonly (dev) which needs devchild (normal); lib: shared (dev) which app also needs (normal).
METADATA = {
    "packages": [_pkg("app", "0.1.0", None), _pkg("lib", "0.1.0", None), _pkg("smallvec"), _pkg("cc"),
                 _pkg("winapi"), _pkg("devonly"), _pkg("devchild"), _pkg("shared")],
    "workspace_members": ["app@0.1.0", "lib@0.1.0"],
    "resolve": {"nodes": [
        {"id": "app@0.1.0", "deps": [_dep("smallvec@1.0.0", None), _dep("cc@1.0.0", "build"),
                                     _dep("winapi@1.0.0", None, target="cfg(windows)"),
                                     _dep("devonly@1.0.0", "dev"), _dep("shared@1.0.0", None)]},
        {"id": "lib@0.1.0", "deps": [_dep("shared@1.0.0", "dev")]},
        {"id": "smallvec@1.0.0", "deps": []}, {"id": "cc@1.0.0", "deps": []}, {"id": "winapi@1.0.0", "deps": []},
        {"id": "devonly@1.0.0", "deps": [_dep("devchild@1.0.0", None)]}, {"id": "devchild@1.0.0", "deps": []},
        {"id": "shared@1.0.0", "deps": []},
    ]},
}
LOCKED = ["smallvec", "cc", "winapi", "devonly", "devchild", "shared"]
SHIPPED = ["smallvec", "cc", "winapi", "shared"]


def _lock(tmp_path, names):
    text = 'version = 4\n\n[[package]]\nname = "app"\nversion = "0.1.0"\n'
    for name in names:
        text += f'\n[[package]]\nname = "{name}"\nversion = "1.0.0"\nsource = "{REG}"\n'
    path = tmp_path / "Cargo.lock"
    path.write_text(text, encoding="utf-8")
    return path


def _bom(tmp_path, names):
    bom = {"bomFormat": "CycloneDX", "specVersion": "1.5",
           "serialNumber": "urn:uuid:3e671687-395b-41f5-a30f-a58921a69b79",
           "metadata": {"component": {"name": "app", "version": "0.1.0"}},
           "components": [{"name": n, "version": "1.0.0", "purl": f"pkg:cargo/{n}@1.0.0"} for n in names]}
    return write_json(tmp_path / "app.cdx.json", bom)


def _meta(tmp_path, data=None):
    return write_json(tmp_path / "metadata.json", METADATA if data is None else data)


def test_dev_only_is_what_only_dev_edges_reach(tmp_path):
    exempt, problems = dev_only.dev_only(_meta(tmp_path))
    assert problems == []
    # shared is a dev-dependency of lib but a normal one of app: shipped. Build and target-only edges ship.
    assert exempt == {("devonly", "1.0.0"), ("devchild", "1.0.0")}


def test_with_metadata_dev_only_packages_are_notes_and_the_rest_passes(tmp_path):
    exempt, _ = dev_only.dev_only(_meta(tmp_path))
    notes: list[str] = []
    findings, _, packages = sbom_check.check([_bom(tmp_path, SHIPPED)], _lock(tmp_path, LOCKED), None, exempt, notes)
    assert findings == [] and packages == 6
    assert len(notes) == 2 and all("only workspace dev-dependencies reach it" in n for n in notes)


@pytest.mark.parametrize("dropped", SHIPPED)
def test_a_shipped_package_missing_from_the_sboms_still_fails(tmp_path, dropped):
    exempt, _ = dev_only.dev_only(_meta(tmp_path))
    bom = _bom(tmp_path, [n for n in SHIPPED if n != dropped])
    findings, _, _ = sbom_check.check([bom], _lock(tmp_path, LOCKED), None, exempt, [])
    assert findings == [f"{tmp_path.as_posix()}/Cargo.lock: {dropped} 1.0.0 is not in the SBOM "
                        f"(no purl pkg:cargo/{dropped}@1.0.0)"]


def test_a_lock_package_that_metadata_does_not_reach_still_fails(tmp_path):
    exempt, _ = dev_only.dev_only(_meta(tmp_path))
    findings, _, _ = sbom_check.check([_bom(tmp_path, SHIPPED)], _lock(tmp_path, LOCKED + ["stray"]), None, exempt,
                                      [])
    assert len(findings) == 1 and "stray 1.0.0 is not in the SBOM" in findings[0]


def test_without_metadata_every_lock_package_is_required(tmp_path):
    findings, _, _ = sbom_check.check([_bom(tmp_path, SHIPPED)], _lock(tmp_path, LOCKED))
    assert sorted(f.split(": ")[1].split(" ")[0] for f in findings) == ["devchild", "devonly"]


def _broken(mutate):
    data = copy.deepcopy(METADATA)
    mutate(data)
    return data


@pytest.mark.parametrize("data, message", [
    ("not json", "cannot read cargo metadata"),
    ([], "not a JSON object"),
    (_broken(lambda d: d.update(resolve=None)), "no resolve graph"),
    (_broken(lambda d: d.pop("resolve")), "no resolve graph"),
    (_broken(lambda d: d.update(workspace_members=[])), "no workspace_members"),
    (_broken(lambda d: d.update(packages=[])), "no packages"),
    (_broken(lambda d: d["resolve"]["nodes"].pop(0)), "workspace member app@0.1.0 is not in the resolve graph"),
    (_broken(lambda d: d["resolve"]["nodes"][0]["deps"][0].pop("dep_kinds")), "malformed dependency"),
    (_broken(lambda d: d["resolve"]["nodes"][0]["deps"][0].update(dep_kinds=[])), "malformed dependency"),
    (_broken(lambda d: d["resolve"]["nodes"][0]["deps"][0].update(dep_kinds=[{}])), "malformed dependency"),
    (_broken(lambda d: d["resolve"]["nodes"][0].pop("deps")), "malformed resolve node"),
    # Wrong values, not only missing fields (independent review): each would exempt a shipped package.
    (_broken(lambda d: d["resolve"]["nodes"][0]["deps"][0]["dep_kinds"][0].update(kind="normal")),
     "dependency kind 'normal' of app@0.1.0 is not normal (null), build or dev"),
    (_broken(lambda d: d["resolve"]["nodes"].pop(2)), "dependency smallvec@1.0.0 is not a resolve node"),
    (_broken(lambda d: d["resolve"]["nodes"][0]["deps"].append(_dep("ghost@1.0.0", None))),
     "dependency ghost@1.0.0 is not a resolve node"),
    (_broken(lambda d: d["resolve"]["nodes"].append({"id": "smallvec@1.0.0", "deps": []})),
     "lists the resolve node smallvec@1.0.0 twice"),
    (_broken(lambda d: d["packages"].append(_pkg("smallvec", source="git+https://example.invalid/x#1"))),
     "one id listed twice"),
    (_broken(lambda d: d["packages"].append({"name": "noid"})), "a package without an id"),
])
def test_unreadable_metadata_is_a_problem_and_exempts_nothing(tmp_path, data, message):
    path = tmp_path / "metadata.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    exempt, problems = dev_only.dev_only(path)
    assert exempt == frozenset() and len(problems) == 1 and message in problems[0], problems


def test_missing_metadata_file_is_a_problem(tmp_path):
    exempt, problems = dev_only.dev_only(tmp_path / "absent.json")
    assert exempt == frozenset() and "cannot read cargo metadata" in problems[0]


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), *args], capture_output=True, text=True, check=False)


def test_cli_with_metadata_passes_and_names_the_dev_only_packages(tmp_path):
    result = run("sbom", str(_bom(tmp_path, SHIPPED)), "--lock", str(_lock(tmp_path, LOCKED)),
                 "--metadata", str(_meta(tmp_path)))
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "supply chain sbom: OK (1 SBOMs, 4 components, 6 lock packages (2 dev-only, not shipped))\n"
    assert result.stderr.count("only workspace dev-dependencies reach it") == 2


def test_cli_with_bad_metadata_fails_on_it_and_applies_the_strict_rule(tmp_path):
    bad = write_json(tmp_path / "metadata.json", _broken(lambda d: d.update(resolve=None)))
    result = run("sbom", str(_bom(tmp_path, SHIPPED)), "--lock", str(_lock(tmp_path, LOCKED)), "--metadata", str(bad))
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert "no resolve graph" in lines[0]
    assert sum("is not in the SBOM (no purl" in line for line in lines) == 2


def test_cli_metadata_needs_lock(tmp_path):
    result = run("sbom", str(_bom(tmp_path, SHIPPED)), "--metadata", str(_meta(tmp_path)))
    assert result.returncode == 2


def test_a_dev_and_build_edge_ships(tmp_path):
    data = _broken(lambda d: d["resolve"]["nodes"][0]["deps"][3]["dep_kinds"].append({"kind": "build", "target": None}))
    exempt, problems = dev_only.dev_only(_meta(tmp_path, data))
    # app -> devonly is both dev and build, so devonly and what it needs ship.
    assert problems == [] and exempt == frozenset()


def test_metadata_must_match_the_lock(tmp_path):
    exempt, problems = dev_only.dev_only(_meta(tmp_path), _lock(tmp_path, LOCKED))
    assert problems == [] and len(exempt) == 2


@pytest.mark.parametrize("names, source, message", [
    (LOCKED + ["stray"], REG, "stray 1.0.0 (" + REG + ") is not in the metadata"),
    ([n for n in LOCKED if n != "devonly"], REG, "devonly 1.0.0 (" + REG + ") is not in"),
    (LOCKED, "registry+https://example.invalid/index", "is not in the metadata"),
])
def test_metadata_from_another_lock_is_a_problem(tmp_path, names, source, message):
    lock = _lock(tmp_path, names)
    lock.write_text(lock.read_text(encoding="utf-8").replace(REG, source), encoding="utf-8")
    exempt, problems = dev_only.dev_only(_meta(tmp_path), lock)
    # A changed source differs both ways: one problem for each direction.
    assert exempt == frozenset() and problems and any(message in line for line in problems), problems
    assert all("the metadata was not made from this lock" in line for line in problems)


def test_cli_with_metadata_of_another_lock_fails_strictly(tmp_path):
    result = run("sbom", str(_bom(tmp_path, SHIPPED)), "--lock", str(_lock(tmp_path, LOCKED + ["stray"])),
                 "--metadata", str(_meta(tmp_path)))
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert "the metadata was not made from this lock" in lines[0]
    assert sum("is not in the SBOM (no purl" in line for line in lines) == 3
