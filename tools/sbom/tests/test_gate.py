"""The required-results gate: missing, skipped, wrong or inconsistent results and jobs fail."""

from __future__ import annotations

import json

import pytest
from conftest import HERE

import gate

PINS = gate.load_pins(HERE / "pins.toml")
TOOLS = PINS["gate"]["tools"]
ALL_SUCCESS = {job: {"result": "success", "outputs": {}} for job in PINS["gate"]["required_jobs"]}


def version_output(tool: str) -> str:
    pin = PINS["tools"].get(tool)
    return f"{tool} {pin['version']}" if pin else "repo"


def write_all(folder, **overrides):
    folder.mkdir(exist_ok=True)
    for name in PINS["gate"]["required"]:
        result = gate.make_result(name, TOOLS[name], version_output(TOOLS[name]), 0, [], "workspace")
        result.update(overrides.get(name, {}))
        (folder / f"{name}.result.json").write_text(json.dumps(result))
    return folder


def run(folder, needs=None):
    return gate.run(folder, PINS, json.dumps(needs if needs is not None else ALL_SUCCESS))[0]


def test_all_pass_passes(tmp_path):
    findings, count = gate.run(write_all(tmp_path / "r"), PINS, json.dumps(ALL_SUCCESS))
    assert findings == [] and count == len(PINS["gate"]["required"]) + len(PINS["gate"]["required_jobs"])


def test_the_pins_require_the_workspace_results_and_jobs():
    required = {"sbom-workspace", "cargo-deny", "cargo-audit", "deny-waivers", "patched-sbom"}
    assert required <= set(PINS["gate"]["required"])
    assert set(PINS["gate"]["required_jobs"]) == {"selftest", "planted", "workspace-scan", "patched"}


def test_a_missing_result_fails(tmp_path):
    folder = write_all(tmp_path / "r")
    (folder / "cargo-audit.result.json").unlink()
    [line] = run(folder)
    assert line.startswith("cargo-audit: required result cargo-audit.result.json is missing")


def test_a_missing_results_folder_fails_every_result(tmp_path):
    assert len(run(tmp_path / "nowhere")) == len(PINS["gate"]["required"])


@pytest.mark.parametrize("override, message", [
    ({"outcome": "skipped"}, "outcome 'skipped' is not pass; a skipped check is not a pass"),
    ({"outcome": "fail", "exit_code": 1}, "outcome fail"),
    ({"tool_version": "0.22.2"}, "cargo-deny 0.22.2 ran, pins.toml pins 0.22.3"),
    ({"exit_code": 1}, "outcome pass with exit code 1 is inconsistent"),
    ({"check": "cargo-audit"}, "reports check 'cargo-audit'"),
    ({"tool": "tools/sbom"}, "[gate.tools] expects 'cargo-deny'"),
    ({"exit_code": "0"}, "is not an integer"),
    ({"findings": "none"}, "findings is not a list"),
])
def test_a_wrong_result_fails(tmp_path, override, message):
    [line] = run(write_all(tmp_path / "r", **{"cargo-deny": override}))
    assert line.startswith("cargo-deny: ") and message in line


def test_a_result_without_a_key_or_unparseable_fails(tmp_path):
    folder = write_all(tmp_path / "r")
    (folder / "cargo-deny.result.json").write_text('{"check": "cargo-deny"}')
    (folder / "cargo-audit.result.json").write_text("{")
    lines = run(folder)
    assert len(lines) == 2 and "result lacks tool" in lines[0] and "cannot be parsed" in lines[1]


@pytest.mark.parametrize("result", ["skipped", "cancelled", "failure", None])
def test_a_required_job_that_did_not_succeed_fails(tmp_path, result):
    needs = dict(ALL_SUCCESS, **{"workspace-scan": {"result": result, "outputs": {}}})
    [line] = run(write_all(tmp_path / "r"), needs)
    assert line == f"job workspace-scan: result {result!r}, not success"


def test_a_job_missing_from_needs_fails(tmp_path):
    needs = {job: value for job, value in ALL_SUCCESS.items() if job != "planted"}
    [line] = run(write_all(tmp_path / "r"), needs)
    assert "job planted: not in needs" in line


def test_the_scan_skipped_today_fails_the_gate(tmp_path):
    """What CI sees until the owner approves: workspace-scan skipped, no results downloaded."""
    needs = dict(ALL_SUCCESS, **{"workspace-scan": {"result": "skipped", "outputs": {}}})
    findings = run(tmp_path / "supply-chain-results", needs)
    assert len(findings) == len(PINS["gate"]["required"]) + 1


def test_unparseable_needs_and_missing_needs_fail(tmp_path):
    folder = write_all(tmp_path / "r")
    assert "needs: cannot be parsed" in gate.run(folder, PINS, "{")[0][0]
    assert "needs: not a JSON object" in gate.run(folder, PINS, "[]")[0][0]
    assert "--needs-json was not given" in gate.run(folder, PINS, None)[0][0]


def test_an_empty_gate_fails():
    pins = {"tools": {}, "gate": {"required": [], "required_jobs": [], "tools": {}}}
    assert "requires nothing" in gate.run(None, pins, "{}")[0][0]


def test_make_result_ties_outcome_to_exit_code():
    assert gate.make_result("c", "cargo-deny", "cargo-deny 0.22.3", 0, [], "t")["outcome"] == "pass"
    failed = gate.make_result("c", "cargo-deny", "cargo-deny 0.22.3", 2, ["x"], "t")
    assert (failed["outcome"], failed["tool_version"]) == ("fail", "0.22.3")
    assert gate.make_result("c", "x", "no version here", 0, [], "t")["tool_version"] == "unknown"


def test_bad_pins_raise(tmp_path):
    path = tmp_path / "pins.toml"
    for text in ["[gate\n", "[gate]\nrequired = []\n", '[tools]\n[gate]\nrequired = ["a"]\nrequired_jobs = []\n',
                 '[tools]\n[gate]\nrequired = "a"\nrequired_jobs = []\n']:
        path.write_text(text)
        with pytest.raises(gate.PinsError):
            gate.load_pins(path)
