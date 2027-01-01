"""The workflow pins equal pins.toml, the gate needs every job, and the planted fixture stays out of the workspace."""

from __future__ import annotations

import re
import tomllib

from conftest import HERE, PLANTED, REAL_REPO

WORKFLOW = REAL_REPO / ".github/workflows/buildx-supply-chain.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
PINS = tomllib.loads((HERE / "pins.toml").read_text(encoding="utf-8"))
ENV = dict(re.findall(r'^  ([A-Z0-9_]+): "([^"]*)"$', TEXT, flags=re.MULTILINE))


def job_block(name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", TEXT, flags=re.MULTILINE | re.DOTALL)
    assert match, f"job {name} missing"
    return match.group(1)


def test_workflow_pins_equal_pins_toml():
    expected = {}
    for tool, pin in PINS["tools"].items():
        prefix = tool.upper().replace("-", "_")
        for key in ("version", "asset", "sha256", "url"):
            expected[f"{prefix}_{key.upper()}"] = pin[key]
    assert ENV == expected


def test_pins_are_consistent():
    for tool, pin in PINS["tools"].items():
        assert re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]), tool
        assert pin["url"].startswith("https://github.com/") and pin["url"].endswith("/" + pin["asset"]), tool
        assert pin["version"] in pin["url"], tool


def test_the_gate_always_runs_and_needs_every_required_job():
    block = job_block("gate")
    assert "if: ${{ always() }}" in block
    needs = re.search(r"needs: \[([^\]]*)\]", block).group(1)
    assert [job.strip() for job in needs.split(",")] == PINS["gate"]["required_jobs"]
    assert "toJSON(needs)" in block and "--needs-json" in block
    assert "continue-on-error" not in block.split("- name: Gate")[1]


def test_the_workspace_scan_waits_for_owner_approval():
    block = job_block("workspace-scan")
    assert "if: ${{ vars.BUILDX_SUPPLY_CHAIN_SCAN == 'approved' }}" in block
    for check in PINS["gate"]["required"]:
        assert f"--check {check} " in block, check


def test_the_planted_job_proves_the_failure():
    block = job_block("planted")
    assert "--file tools/sbom/fixtures/planted/Cargo.lock" in block
    assert "--manifest-path tools/sbom/fixtures/planted/Cargo.toml" in block
    assert "check_supply_chain.py planted" in block


def test_hardening_matches_the_other_buildx_workflows():
    reference = (REAL_REPO / ".github/workflows/buildx-host-decides.yml").read_text(encoding="utf-8")
    shared = set(re.findall(r"uses: ((?:actions/checkout|actions/setup-python|dtolnay/rust-toolchain)@[0-9a-f]+)",
                            reference))
    used = re.findall(r"uses: ([\w./-]+@[0-9a-f]+)", TEXT)
    assert all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref) for ref in used)
    assert {ref for ref in used if ref.split("@")[0] in {r.split("@")[0] for r in shared}} <= shared
    assert re.search(r"^permissions:\n  contents: read$", TEXT, flags=re.MULTILINE)
    assert TEXT.count("actions/checkout@") == TEXT.count("persist-credentials: false") == 5
    assert TEXT.count("runs-on: ubuntu-24.04") == TEXT.count("timeout-minutes:") == 5


def test_the_planted_package_is_its_own_workspace_outside_the_root():
    manifest = tomllib.loads((PLANTED / "Cargo.toml").read_text(encoding="utf-8"))
    assert manifest["workspace"] == {}
    assert manifest["dependencies"] == {"smallvec": "=1.6.0"}
    root = tomllib.loads((REAL_REPO / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]
    for member in root["members"] + root.get("default-members", []):
        assert not member.startswith("tools") and "*" not in member, member


def test_the_planted_lock_pins_smallvec_1_6_0_from_crates_io():
    lock = tomllib.loads((PLANTED / "Cargo.lock").read_text(encoding="utf-8"))
    [smallvec] = [pkg for pkg in lock["package"] if pkg["name"] == "smallvec"]
    assert smallvec == {"name": "smallvec", "version": "1.6.0",
                        "source": "registry+https://github.com/rust-lang/crates.io-index",
                        "checksum": "1a55ca5f3b68e41c979bf8c46a6f1da892ca4db8f94023ce0bd32407573b1ac0"}
    source = (PLANTED / "src/lib.rs").read_text(encoding="utf-8")
    assert all(line.startswith("//!") for line in source.splitlines())
    deny = tomllib.loads((PLANTED / "deny.toml").read_text(encoding="utf-8"))
    assert deny == {"advisories": {"ignore": []}}


def test_the_install_script_checks_the_digest_and_the_version():
    script = (HERE / "install_pinned.sh").read_text(encoding="utf-8")
    assert "set -euo pipefail" in script
    assert 'echo "$SHA256  $ASSET" | sha256sum --check --strict -' in script
    assert "need exactly 1" in script and '*"$VERSION"*' in script
    assert "--proto '=https'" in script and "--fail" in script


def test_the_release_crates_are_required_by_package_name():
    block = job_block("workspace-scan")
    required = re.findall(r"--require ([\w-]+)", block)
    names = [tomllib.loads((REAL_REPO / path).read_text(encoding="utf-8"))["package"]["name"]
             for path in ("host/host-bin/Cargo.toml", "crates/cli/Cargo.toml")]
    assert required == names == ["buildx-host-bin", "codewhale-cli"]


def test_cargo_audit_runs_unfiltered_and_its_exit_code_is_checked():
    for name in ("planted", "workspace-scan"):
        block = job_block(name)
        assert 'rm -f .cargo/audit.toml "${CARGO_HOME:-$HOME/.cargo}/audit.toml"' in block, name
        commands = [line for line in block.splitlines() if "cargo audit" in line and not line.strip().startswith("#")]
        assert commands and not any("--ignore" in line for line in commands), name
    block = job_block("workspace-scan")
    assert "audit_exit=$?" in block
    assert '[ "$audit_exit" -ne 0 ] && [ "$audit_exit" -ne 1 ]' in block and 'code="$audit_exit"' in block


def test_cargo_deny_output_is_json_for_the_planted_proof():
    block = job_block("planted")
    assert "cargo deny --format json --manifest-path" in block
    assert '--deny-output "$out/deny.jsonl"' in block
    # cargo-deny 0.22.3 takes --config before the subcommand (run 52940545832: "unexpected argument '--config'").
    command = " ".join(line.strip().rstrip("\\") for line in block.splitlines() if not line.strip().startswith("#"))
    assert "--config tools/sbom/fixtures/planted/deny.toml check advisories" in command
    assert not re.search(r"\bcheck\b[^>]*--config", command)


def test_the_sbom_check_reads_cargo_metadata_of_every_target_and_feature():
    block = job_block("workspace-scan")
    assert "cargo metadata --format-version 1 --all-features --locked >" in block
    assert "--filter-platform" not in block and "--no-deps" not in block
    assert '--metadata "$RESULTS/cargo-metadata.json"' in block
    # The dev-only packages go into their own SBOM, outside the shipped-SBOM folder, and the check needs it.
    out = '"$RESULTS/sbom-dev/workspace-dev-dependencies.cdx.json"'
    assert "check_supply_chain.py dev-sbom --metadata \"$RESULTS/cargo-metadata.json\"" in block
    assert f"--out {out}" in block and f"--dev-sbom {out}" in block
    assert block.index("dev-sbom --metadata") < block.index("--dev-sbom")
    # The shipped-SBOM sweep must not pick up the results folder, where the dev SBOM is written.
    assert "-path ./supply-chain-results -prune" in block
    assert "RESULTS: ${{ github.workspace }}/supply-chain-results" in WORKFLOW.read_text(encoding="utf-8")


def test_the_planted_fixture_does_not_name_the_advisory():
    """The proof must come from the tools' own output, so the fixture files never contain the id."""
    for path in PLANTED.rglob("*"):
        if path.is_file():
            assert "RUSTSEC" not in path.read_text(encoding="utf-8"), path
