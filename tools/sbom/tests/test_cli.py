"""The command line, run as CI runs it: exit 0 with one OK line, 1 on findings, 2 on usage errors."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from conftest import CHECK, FIXTURES, PLANTED, REAL_REPO, load_json, write_json

import check_supply_chain


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CHECK), *args], capture_output=True, text=True, check=False)


def test_sbom_ok_and_findings(tmp_path):
    result = run("sbom", str(FIXTURES / "sbom_valid.json"), "--lock", str(PLANTED / "Cargo.lock"))
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "supply chain sbom: OK (1 SBOMs, 1 components, 1 lock packages)\n"
    bom = load_json("sbom_valid.json")
    bom["specVersion"] = "1.6"
    result = run("sbom", str(write_json(tmp_path / "b.json", bom)))
    assert result.returncode == 1 and "specVersion is '1.6', not '1.5'" in result.stdout


def test_advisories_on_the_planted_report_fails():
    result = run("advisories", "--cargo-audit", str(FIXTURES / "cargo_audit_planted.json"), "--today", "2026-12-31")
    assert result.returncode == 1
    assert result.stdout.startswith("cargo-audit: RUSTSEC-2021-0003 smallvec 1.6.0 (CVSS 9.8): high with a fix")


def test_advisories_on_a_clean_report_passes_and_unparseable_fails(tmp_path):
    report = load_json("cargo_audit_planted.json")
    report["vulnerabilities"] = {"found": False, "count": 0, "list": []}
    result = run("advisories", "--cargo-audit", str(write_json(tmp_path / "a.json", report)))
    assert result.returncode == 0
    assert result.stdout == ("supply chain advisories: OK (cargo-audit, 2 dependencies, 0 advisories, "
                             "0 warnings)\n")
    (tmp_path / "bad.json").write_text("not json")
    assert run("advisories", "--cargo-audit", str(tmp_path / "bad.json")).returncode == 1
    assert run("advisories", "--cargo-audit", str(tmp_path / "missing.json")).returncode == 1


def test_advisories_on_pip_audit_fails():
    result = run("advisories", "--pip-audit", str(FIXTURES / "pip_audit_vulnerable.json"))
    assert result.returncode == 1 and "GHSA-q2x7-8rv6-6q7h jinja2" in result.stdout


def test_deny_waivers_on_fixtures():
    assert run("deny-waivers", "--deny-toml", str(FIXTURES / "deny_no_ignores.toml")).returncode == 0
    result = run("deny-waivers", "--deny-toml", str(FIXTURES / "deny_with_ignores.toml"))
    assert result.returncode == 1 and len(result.stdout.splitlines()) == 2


def test_deny_waivers_on_the_real_deny_toml_runs_by_default():
    result = run("deny-waivers", "--today", "2026-12-31")
    assert result.returncode in (0, 1)
    assert all(line.startswith(f"{(REAL_REPO / 'deny.toml').as_posix()}: RUSTSEC-")
               for line in result.stdout.splitlines() if "OK" not in line)


def test_manifest_attach_and_verify(tmp_path):
    (tmp_path / "manifest.json").write_text((FIXTURES / "release_manifest.json").read_text())
    data = json.loads((tmp_path / "manifest.json").read_text())
    data["artifacts"] = data["artifacts"][:1]
    write_json(tmp_path / "manifest.json", data)
    (tmp_path / "host.cdx.json").write_text((FIXTURES / "sbom_valid.json").read_text())
    name = data["artifacts"][0]["name"]
    assert run("manifest-verify", "--manifest", str(tmp_path / "manifest.json")).returncode == 1
    result = run("manifest-attach", "--manifest", str(tmp_path / "manifest.json"), "--artifact", name,
                 "--sbom", str(tmp_path / "host.cdx.json"))
    assert result.returncode == 0, result.stdout
    result = run("manifest-verify", "--manifest", str(tmp_path / "manifest.json"))
    assert result.stdout == "supply chain manifest-verify: OK (1 artifacts, each with a valid SBOM)\n"
    assert run("manifest-verify", "--manifest", str(tmp_path / "missing.json")).returncode == 1


def test_record_then_gate(tmp_path):
    results = tmp_path / "results"
    for check, tool, version in [("sbom-workspace", "cargo-cyclonedx", "cargo-cyclonedx 0.5.10"),
                                 ("cargo-deny", "cargo-deny", "cargo-deny 0.22.3"),
                                 ("cargo-audit", "cargo-audit", "cargo-audit-audit 0.23.0"),
                                 ("deny-waivers", "tools/sbom", "repo"), ("patched-sbom", "tools/sbom", "repo")]:
        assert run("record", "--out", str(results), "--check", check, "--tool", tool, "--version-output", version,
                   "--exit-code", "0", "--target", "workspace").returncode == 0
    assert run("gate", "--results", str(results), "--results-only").returncode == 0
    needs = {job: {"result": "success"} for job in ["selftest", "planted", "workspace-scan", "patched"]}
    assert run("gate", "--results", str(results), "--needs-json", json.dumps(needs)).returncode == 0
    needs["workspace-scan"]["result"] = "skipped"
    result = run("gate", "--results", str(results), "--needs-json", json.dumps(needs))
    assert result.returncode == 1 and result.stdout == "job workspace-scan: result 'skipped', not success\n"
    (tmp_path / "out.txt").write_text("error[vulnerability]: RUSTSEC-2021-0003\n")
    assert run("record", "--out", str(results), "--check", "cargo-deny", "--tool", "cargo-deny", "--version-output",
               "cargo-deny 0.22.3", "--exit-code", "1", "--target", "w", "--findings-file",
               str(tmp_path / "out.txt")).returncode == 0
    result = run("gate", "--results", str(results), "--results-only")
    assert result.returncode == 1 and "cargo-deny: outcome fail (1 finding(s), exit 1)" in result.stdout
    assert run("gate", "--results-only").returncode == 1


DENY_HIT = json.dumps({"type": "diagnostic", "fields": {"severity": "error", "code": "vulnerability",
                                                        "message": "Buffer overflow in SmallVec::insert_many",
                                                        "advisory": {"id": "RUSTSEC-2021-0003"}}}) + "\n"


def planted(tmp_path, audit_exit="1", deny_text=DENY_HIT, deny_exit="1",
            report=None):
    audit = write_json(tmp_path / "audit.json", report or load_json("cargo_audit_planted.json"))
    (tmp_path / "deny.txt").write_text(deny_text)
    return run("planted", "--audit-report", str(audit), "--audit-exit", audit_exit,
               "--deny-output", str(tmp_path / "deny.txt"), "--deny-exit", deny_exit, "--today", "2026-12-31")


def test_planted_proof_holds_when_both_tools_fail(tmp_path):
    result = planted(tmp_path)
    assert result.returncode == 0, result.stdout
    assert "OK (RUSTSEC-2021-0003 failed cargo-audit, cargo-deny and the 02#24 policy)" in result.stdout


@pytest.mark.parametrize("changes, message", [
    ({"audit_exit": "0"}, "cargo-audit exited 0"),
    ({"deny_exit": "0"}, "cargo-deny exited 0"),
    ({"deny_text": "advisories ok\n"}, "no error diagnostic with advisory.id RUSTSEC-2021-0003 (0 diagnostics, 1 "
                                        "non-JSON lines)"),
    ({"deny_text": "error[vulnerability]: RUSTSEC-2021-0003 Buffer overflow\n"}, "no error diagnostic"),
    ({"deny_text": DENY_HIT.replace("RUSTSEC-2021-0003", "RUSTSEC-2021-00031")}, "no error diagnostic"),
    ({"deny_text": DENY_HIT.replace('"error"', '"warning"')}, "no error diagnostic"),
    ({"deny_text": DENY_HIT.replace('"diagnostic"', '"log"')}, "no error diagnostic"),
    ({"deny_text": DENY_HIT.replace('"vulnerability"', '"unmaintained"')}, "no error diagnostic"),
    ({"deny_text": '{"type": "diagnostic", "fields": {"message": "RUSTSEC-2021-0003"}}\n'}, "no error diagnostic"),
    ({"report": {"lockfile": {"dependency-count": 2}, "settings": {}, "warnings": {},
                 "vulnerabilities": {"found": False, "count": 0, "list": []}}},
     "cargo-audit report does not list RUSTSEC-2021-0003"),
])
def test_planted_proof_breaks_when_a_tool_passes_or_omits_the_id(tmp_path, changes, message):
    result = planted(tmp_path, **changes)
    assert result.returncode == 1 and message in result.stdout


def test_planted_proof_breaks_on_an_empty_report(tmp_path):
    (tmp_path / "empty.json").write_text("")
    (tmp_path / "deny.txt").write_text(DENY_HIT)
    result = run("planted", "--audit-report", str(tmp_path / "empty.json"), "--audit-exit", "1",
                 "--deny-output", str(tmp_path / "deny.txt"), "--deny-exit", "1")
    assert result.returncode == 1 and "cannot be parsed as JSON" in result.stdout


def test_usage_errors_exit_2():
    assert run().returncode == 2
    assert run("nope").returncode == 2
    assert run("advisories").returncode == 2
    assert run("advisories", "--cargo-audit", "a", "--pip-audit", "b").returncode == 2
    assert run("deny-waivers", "--today", "31-12-2026").returncode == 2
    for bad in ["../escape", "Cargo-Deny", "a b", "x/y", ""]:
        assert run("record", "--out", "o", "--check", bad, "--tool", "t", "--version-output", "v",
                   "--exit-code", "0", "--target", "t").returncode == 2, bad
    assert check_supply_chain.main(["--help"]) == 0


def test_sbom_require_names_the_missing_release_crate():
    result = run("sbom", str(FIXTURES / "sbom_valid.json"), "--require", "buildx-host-bin")
    assert result.returncode == 1
    assert result.stdout == "no SBOM describes the required crate buildx-host-bin (metadata.component.name)\n"
    assert run("sbom", str(FIXTURES / "sbom_valid.json"), "--require", "buildx-planted-vulnerable").returncode == 0
