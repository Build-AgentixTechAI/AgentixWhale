"""deny.toml ignores need an expiring waiver: fixture deny.toml files and the real one."""

from __future__ import annotations

from conftest import FIXTURES, REAL_REPO, TODAY, waiver, waiver_toml

import deny_waivers
import waivers as waivers_mod

EMPTY = waivers_mod.Waivers("waivers.toml", [], [])


def test_an_ignore_without_a_waiver_fails():
    findings, count = deny_waivers.check(FIXTURES / "deny_with_ignores.toml", EMPTY, TODAY)
    assert count == 2
    assert [line.split(": ", 1)[1] for line in findings] == [
        "RUSTSEC-2025-0141 is ignored; no waiver in waivers.toml; cargo-deny's ignore has no expiry (02#24)",
        "RUSTSEC-2026-0543 is ignored; no waiver in waivers.toml; cargo-deny's ignore has no expiry (02#24)",
    ]


def test_valid_waivers_pass_and_an_expired_one_fails(tmp_path):
    path = waiver_toml(tmp_path / "w.toml", waiver(id="RUSTSEC-2025-0141", package="bincode"),
                       waiver(id="RUSTSEC-2026-0543", package="chrono", expires="2026-12-01"))
    findings, _ = deny_waivers.check(FIXTURES / "deny_with_ignores.toml", waivers_mod.load(path), TODAY)
    assert len(findings) == 1 and "RUSTSEC-2026-0543" in findings[0] and "expired on 2026-12-01" in findings[0]


def test_no_ignores_pass():
    assert deny_waivers.check(FIXTURES / "deny_no_ignores.toml", EMPTY, TODAY) == ([], 0)


def test_a_malformed_ignore_or_file_fails(tmp_path):
    bad = tmp_path / "deny.toml"
    bad.write_text('[advisories]\nignore = [{ reason = "no id" }]\n')
    assert "neither an id string nor a table with id" in deny_waivers.check(bad, EMPTY, TODAY)[0][0]
    bad.write_text("[advisories\n")
    assert "cannot read deny.toml" in deny_waivers.check(bad, EMPTY, TODAY)[0][0]
    assert "cannot read deny.toml" in deny_waivers.check(tmp_path / "missing.toml", EMPTY, TODAY)[0][0]


def test_the_real_deny_toml_reports_every_ignore_without_a_valid_waiver():
    """On 2026-12-31 deny.toml ignores three advisories and tools/sbom/waivers.toml records none, so all three fail.
    Once the owner records waivers, only the ignores they do not cover still fail."""
    real = waivers_mod.load(REAL_REPO / "tools/sbom/waivers.toml")
    assert real.findings == []
    ids, problems = deny_waivers.ignored_ids(REAL_REPO / "deny.toml")
    assert problems == [] and ids
    uncovered = [i for i in ids if real.lookup(i, None, TODAY)[0] is None]
    findings, count = deny_waivers.check(REAL_REPO / "deny.toml", real, TODAY)
    assert count == len(ids)
    assert [line.split(": ")[1].split()[0] for line in findings] == uncovered
