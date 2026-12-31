"""The advisory policy on cargo-audit (rustsec 0.30.2 Report) and pip-audit reports, with adversarial inputs."""

from __future__ import annotations

import pytest
from conftest import TODAY, load_json, waiver, waiver_toml

import advisories
import waivers as waivers_mod

NO_WAIVERS = waivers_mod.Waivers("waivers.toml", [], [])


def planted() -> dict:
    return load_json("cargo_audit_planted.json")


def without_fix(report: dict, advisory_id: str = "RUSTSEC-2099-0001", package: str = "nofix") -> dict:
    vuln = report["vulnerabilities"]["list"][0]
    vuln["advisory"]["id"], vuln["advisory"]["package"], vuln["package"]["name"] = advisory_id, package, package
    vuln["versions"]["patched"] = []
    return report


def failures(report: dict, waivers=NO_WAIVERS) -> list[str]:
    return advisories.evaluate(advisories.parse_cargo_audit(report), waivers, TODAY)[0]


def load_waivers(tmp_path, *entries) -> waivers_mod.Waivers:
    return waivers_mod.load(waiver_toml(tmp_path / "waivers.toml", *entries))


def test_the_planted_smallvec_fails_as_high_with_a_fix():
    parsed = advisories.parse_cargo_audit(planted())
    assert parsed.problems == [] and parsed.dependencies == 2
    [adv] = parsed.advisories
    assert (adv.id, adv.package, adv.version, adv.score) == ("RUSTSEC-2021-0003", "smallvec", "1.6.0", 9.8)
    [line] = failures(planted())
    assert line.startswith("cargo-audit: RUSTSEC-2021-0003 smallvec 1.6.0 (CVSS 9.8): high with a fix")


def test_a_waiver_does_not_excuse_a_fixable_high(tmp_path):
    waivers = load_waivers(tmp_path, waiver(id="RUSTSEC-2021-0003", package="smallvec"))
    assert waivers.findings == []
    [line] = failures(planted(), waivers)
    assert "high with a fix" in line and "a waiver does not excuse" in line


def test_high_without_a_fix_and_no_waiver_fails():
    [line] = failures(without_fix(planted()))
    assert "RUSTSEC-2099-0001 nofix 1.6.0 (CVSS 9.8): high without a fix; no waiver" in line


def test_a_valid_waiver_passes_a_high_without_a_fix(tmp_path):
    waivers = load_waivers(tmp_path, waiver())
    report = advisories.parse_cargo_audit(without_fix(planted()))
    found, notes = advisories.evaluate(report, waivers, TODAY)
    assert found == []
    assert notes == ["cargo-audit: RUSTSEC-2099-0001 nofix 1.6.0 (CVSS 9.8): high without a fix, waived by owner "
                     "until 2027-01-31"]


def test_a_waiver_is_valid_on_its_expiry_day_and_not_after(tmp_path):
    report = advisories.parse_cargo_audit(without_fix(planted()))
    waivers = load_waivers(tmp_path, waiver(expires="2026-12-31"))
    assert advisories.evaluate(report, waivers, TODAY)[0] == []
    [line] = advisories.evaluate(report, waivers, TODAY.replace(year=2027, month=1, day=1))[0]
    assert "waiver in" in line and "expired on 2026-12-31" in line


def test_an_expired_waiver_fails(tmp_path):
    [line] = failures(without_fix(planted()), load_waivers(tmp_path, waiver(expires="2026-12-30")))
    assert "expired on 2026-12-30" in line


def test_a_waiver_for_another_package_does_not_match(tmp_path):
    [line] = failures(without_fix(planted()), load_waivers(tmp_path, waiver(package="other")))
    assert "no waiver" in line


@pytest.mark.parametrize("changes, message", [
    ({"owner": None}, "field owner is missing"),
    ({"reason": ""}, "field reason is missing"),
    ({"expires": '"31/01/2027"'}, "expires must be a date"),
    ({"expires": "2027-01-31T00:00:00"}, "expires must be a date"),
])
def test_a_malformed_waiver_fails_and_excuses_nothing(tmp_path, changes, message):
    found = failures(without_fix(planted()), load_waivers(tmp_path, waiver(**changes)))
    assert any(message in line for line in found), found
    assert any("high without a fix; no waiver" in line for line in found)


def test_a_quoted_iso_expiry_is_accepted(tmp_path):
    assert failures(without_fix(planted()), load_waivers(tmp_path, waiver(expires='"2027-01-31"'))) == []


def test_an_unreadable_waivers_file_fails(tmp_path):
    path = tmp_path / "waivers.toml"
    path.write_text("[[waiver]\n")
    assert any("cannot read the waivers file" in line for line in failures(planted(), waivers_mod.load(path)))


def test_an_advisory_without_cvss_counts_as_high():
    report = without_fix(planted())
    report["vulnerabilities"]["list"][0]["advisory"]["cvss"] = None
    [line] = failures(report)
    assert "(no CVSS vector, counted as high): high without a fix" in line


def test_an_unscorable_cvss_counts_as_high():
    report = planted()
    report["vulnerabilities"]["list"][0]["advisory"]["cvss"] = "CVSS:4.0/AV:N"
    [line] = failures(report)
    assert "unreadable CVSS vector, counted as high" in line and "high with a fix" in line


def test_below_high_is_reported_not_failed():
    report = planted()
    report["vulnerabilities"]["list"][0]["advisory"]["cvss"] = "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N"
    found, notes = advisories.evaluate(advisories.parse_cargo_audit(report), NO_WAIVERS, TODAY)
    assert found == [] and notes == ["cargo-audit: RUSTSEC-2021-0003 smallvec 1.6.0 (CVSS 5.9): below high, "
                                     "reported only"]


def test_dependency_count_zero_fails():
    report = planted()
    report["lockfile"]["dependency-count"] = 0
    report["vulnerabilities"] = {"found": False, "count": 0, "list": []}
    assert any("dependency-count is 0" in line for line in failures(report))


@pytest.mark.parametrize("mutate, message", [
    (lambda r: r.pop("lockfile"), "no `lockfile`"),
    (lambda r: r.pop("vulnerabilities"), "vulnerabilities.list missing"),
    (lambda r: r["vulnerabilities"].pop("list"), "vulnerabilities.list missing"),
    (lambda r: r["vulnerabilities"].update(count=0), "disagree"),
    (lambda r: r["vulnerabilities"].update(found=False), "disagree"),
    (lambda r: r["vulnerabilities"]["list"][0]["versions"].pop("patched"), "versions.patched missing"),
    (lambda r: r["vulnerabilities"]["list"][0].pop("package"), "package.name / package.version missing"),
    (lambda r: r["vulnerabilities"]["list"][0]["advisory"].pop("id"), "advisory.id"),
    (lambda r: r["settings"].update(severity="critical"), "filtered by severity"),
    (lambda r: r["settings"].update(ignore=["RUSTSEC-2021-0003"]), "report ignores RUSTSEC-2021-0003"),
    (lambda r: r.update(settings=None), "settings is NoneType, not an object"),
    (lambda r: r.update(settings=[]), "settings is list, not an object"),
    (lambda r: r.update(settings={}), "settings.severity missing"),
    (lambda r: r["settings"].pop("severity"), "settings.severity missing"),
    (lambda r: r["settings"].pop("ignore"), "settings.ignore is None"),
    (lambda r: r["settings"].update(ignore=None), "settings.ignore is None"),
    (lambda r: r["settings"].update(ignore="RUSTSEC-2021-0003"), "not a list of advisory ids"),
    (lambda r: r["settings"].update(ignore=[{"id": "RUSTSEC-2021-0003"}]), "not a list of advisory ids"),
])
def test_a_malformed_or_filtered_report_fails(mutate, message):
    report = planted()
    mutate(report)
    assert any(message in line for line in failures(report)), failures(report)


@pytest.mark.parametrize("data", [None, [], "text", 3])
def test_a_report_that_is_not_an_object_fails(data):
    assert failures(data) != []


def test_unparseable_json_fails(tmp_path):
    path = tmp_path / "audit.json"
    path.write_text('{"lockfile": ')
    data, error = advisories.read_json(path)
    assert data is None and "cannot be parsed as JSON" in error


def test_warnings_are_counted_not_failed():
    report = planted()
    report["warnings"] = {"unmaintained": [{"kind": "unmaintained"}], "yanked": [{}, {}]}
    parsed = advisories.parse_cargo_audit(report)
    assert parsed.warnings == 3 and parsed.problems == []


def pip(fixture_changes=None) -> list[str]:
    report = load_json("pip_audit_vulnerable.json")
    if fixture_changes:
        fixture_changes(report)
    return advisories.evaluate(advisories.parse_pip_audit(report), NO_WAIVERS, TODAY)[0]


def test_a_pip_audit_vuln_fails_as_high():
    [line] = pip()
    assert line.startswith("pip-audit: GHSA-q2x7-8rv6-6q7h jinja2 3.1.4 (pip-audit reports no severity, counted as "
                           "high): high with a fix (3.1.5)")


def test_a_pip_audit_vuln_without_a_fix_needs_a_waiver():
    def no_fix(report):
        report["dependencies"][1]["vulns"][0]["fix_versions"] = []
    [line] = pip(no_fix)
    assert "high without a fix; no waiver" in line


@pytest.mark.parametrize("mutate, message", [
    (lambda r: r.update(dependencies=[]), "no dependency was audited"),
    (lambda r: r.pop("dependencies"), "no `dependencies` list"),
    (lambda r: r["dependencies"][0].update(skip_reason="could not be found on PyPI"), "not audited, skipped"),
    (lambda r: r["dependencies"][1]["vulns"][0].pop("fix_versions"), "without id / fix_versions"),
])
def test_a_malformed_pip_audit_report_fails(mutate, message):
    assert any(message in line for line in pip(mutate))


def test_a_clean_pip_audit_report_passes():
    def clean(report):
        report["dependencies"][1]["vulns"] = []
    assert pip(clean) == []


def test_an_ignored_fixable_high_with_a_valid_waiver_still_fails(tmp_path):
    """cargo-audit runs without ignores; an ignore (from --ignore or audit.toml) would hide the advisory itself,
    so a report that ignores RUSTSEC-2021-0003 fails even with a valid waiver for it."""
    report = planted()
    report["settings"]["ignore"] = ["RUSTSEC-2021-0003"]
    report["vulnerabilities"] = {"found": False, "count": 0, "list": []}
    waivers = load_waivers(tmp_path, waiver(id="RUSTSEC-2021-0003", package="smallvec"))
    assert waivers.findings == [] and waivers.entries
    [line] = failures(report, waivers)
    assert "report ignores RUSTSEC-2021-0003; cargo-audit must run without ignores" in line
