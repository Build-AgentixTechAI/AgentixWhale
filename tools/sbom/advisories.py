"""Advisory policy of 02#24 on cargo-audit and pip-audit JSON reports.

cargo-audit `--json` prints the `rustsec::Report` of rustsec 0.30.2 (src/report.rs): `database` (git feature),
`lockfile` {`dependency-count`}, `settings` {target_arch, target_os, severity, ignore, informational_warnings},
`vulnerabilities` {found, count, list}, `warnings` (a map of notice / unmaintained / unsound / yanked).
Each list entry is a `rustsec::Vulnerability` (src/vulnerability.rs): `advisory` (advisory::Metadata: id, package,
title, date, aliases, cvss as a `CVSS:3.x/...` string or null, ...), `versions` {patched, unaffected} (version
requirement strings), `affected` (or null) and `package` (cargo-lock Package: name, version, source, checksum, ...).

pip-audit `--format json` prints {"dependencies": [{"name", "version", "vulns": [{"id", "fix_versions",
"aliases", "description"}]}], "fixes": [...]}; a dependency it could not audit has "skip_reason" instead.

Rules: high means CVSS base score >= 7.0. An advisory without a CVSS vector, with one this module cannot score,
or from pip-audit (which reports no severity) counts as high: fail-closed. A high advisory with a fix fails and
no waiver excuses it. A high advisory without a fix fails unless waivers.toml has a valid, unexpired waiver for
its id and package. Below high is reported, not failed. A report that cannot be read, that audited no
dependency, or whose counts disagree fails, and so does a cargo-audit report whose settings filter it (any
ignore, or a severity): cargo-audit always runs unfiltered, so a deny.toml ignore never hides a fixable high.
cargo-audit warnings (unmaintained, unsound, yanked) are counted, not failed: cargo-deny's advisories check
owns them (deny.toml sets unmaintained and unsound to "all").
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path

import cvss
import waivers as waivers_mod

RULE = "(02#24)"


@dataclass
class Advisory:
    source: str
    id: str
    package: str
    version: str
    fixes: list[str]
    score: float | None = None
    why_high: str = ""

    @property
    def high(self) -> bool:
        return self.score is None or self.score >= cvss.HIGH

    def label(self) -> str:
        severity = f"CVSS {self.score}" if self.score is not None else self.why_high
        return f"{self.source}: {self.id} {self.package} {self.version} ({severity})"


@dataclass
class Report:
    source: str
    dependencies: int = 0
    advisories: list[Advisory] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)  # ids in settings.ignore; any one fails the report
    warnings: int = 0


def read_json(path: Path) -> tuple[object | None, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return None, f"{path.as_posix()}: cannot be parsed as JSON: {error}"


def _str_list(value: object) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    return None


def _score(vector: object) -> tuple[float | None, str]:
    if vector is None:
        return None, "no CVSS vector, counted as high"
    try:
        return cvss.base_score(vector), ""
    except cvss.CvssError as error:
        return None, f"unreadable CVSS vector, counted as high: {error}"


def _cargo_vulnerability(index: int, raw: object) -> tuple[Advisory | None, str | None]:
    where = f"cargo-audit: vulnerabilities.list[{index}]"
    if not isinstance(raw, dict):
        return None, f"{where} is not an object"
    meta, versions, package = raw.get("advisory"), raw.get("versions"), raw.get("package")
    if not isinstance(meta, dict) or not isinstance(meta.get("id"), str) or not isinstance(meta.get("package"), str):
        return None, f"{where}: advisory.id / advisory.package missing"
    if not isinstance(versions, dict) or _str_list(versions.get("patched")) is None:
        return None, f"{where} ({meta['id']}): versions.patched missing or not a list of strings"
    if not isinstance(package, dict) or not isinstance(package.get("name"), str) \
            or not isinstance(package.get("version"), str):
        return None, f"{where} ({meta['id']}): package.name / package.version missing"
    score, why = _score(meta.get("cvss"))
    return Advisory("cargo-audit", meta["id"], package["name"], package["version"],
                    list(versions["patched"]), score, why), None


def _settings(settings: object, report: Report) -> None:
    """The report must be unfiltered: settings an object, `severity` present and null, `ignore` an empty list.

    cargo-audit runs with no --ignore and no audit.toml, so every advisory shows with its `patched` data. An
    ignore in the report would hide one, and a deny.toml ignore must never hide a fixable high.
    """
    if not isinstance(settings, dict):
        report.problems.append(f"cargo-audit: settings is {type(settings).__name__}, not an object")
        return
    if "severity" not in settings:
        report.problems.append("cargo-audit: settings.severity missing (not a rustsec 0.30 Report)")
    elif settings["severity"] is not None:
        report.problems.append(f"cargo-audit: report filtered by severity {settings['severity']!r}; run unfiltered")
    ignore = settings.get("ignore")
    if _str_list(ignore) is None:
        report.problems.append(f"cargo-audit: settings.ignore is {ignore!r}, not a list of advisory ids")
    elif ignore:
        report.ignored = list(ignore)
        report.problems.append(f"cargo-audit: report ignores {', '.join(ignore)}; cargo-audit must run without "
                               f"ignores (no --ignore, no audit.toml) so no advisory is hidden {RULE}")


def _cargo_header(data: dict, report: Report) -> list | None:
    """Checks the lockfile, settings and counts; returns the vulnerability list or None."""
    for key in ("lockfile", "settings", "vulnerabilities", "warnings"):
        if key not in data:
            report.problems.append(f"cargo-audit: report has no `{key}` (not a rustsec 0.30 Report)")
    count = data.get("lockfile", {}).get("dependency-count") if isinstance(data.get("lockfile"), dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        report.problems.append(f"cargo-audit: lockfile.dependency-count is {count!r}; an empty audit never passes")
    else:
        report.dependencies = count
    _settings(data.get("settings"), report)
    warnings = data.get("warnings")
    if isinstance(warnings, dict):
        report.warnings = sum(len(items) for items in warnings.values() if isinstance(items, list))
    vulns = data.get("vulnerabilities")
    if not isinstance(vulns, dict) or not isinstance(vulns.get("list"), list):
        report.problems.append("cargo-audit: vulnerabilities.list missing")
        return None
    listed = vulns["list"]
    if vulns.get("count") != len(listed) or vulns.get("found") is not bool(listed):
        report.problems.append(f"cargo-audit: vulnerabilities.found={vulns.get('found')!r} / count="
                               f"{vulns.get('count')!r} disagree with the {len(listed)} listed")
    return listed


def parse_cargo_audit(data: object) -> Report:
    report = Report("cargo-audit")
    if not isinstance(data, dict):
        report.problems.append("cargo-audit: report is not a JSON object")
        return report
    listed = _cargo_header(data, report)
    for index, raw in enumerate(listed or []):
        advisory, problem = _cargo_vulnerability(index, raw)
        if problem:
            report.problems.append(problem)
        else:
            report.advisories.append(advisory)
    return report


def _pip_dependency(index: int, raw: object, report: Report) -> None:
    where = f"pip-audit: dependencies[{index}]"
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        report.problems.append(f"{where}: name missing")
        return
    if "skip_reason" in raw:
        report.problems.append(f"{where} ({raw['name']}): not audited, skipped: {raw['skip_reason']}")
        return
    if not isinstance(raw.get("version"), str) or not isinstance(raw.get("vulns"), list):
        report.problems.append(f"{where} ({raw['name']}): version / vulns missing")
        return
    report.dependencies += 1
    for vuln in raw["vulns"]:
        fixes = _str_list(vuln.get("fix_versions")) if isinstance(vuln, dict) else None
        if not isinstance(vuln, dict) or not isinstance(vuln.get("id"), str) or fixes is None:
            report.problems.append(f"{where} ({raw['name']}): a vuln without id / fix_versions")
            continue
        report.advisories.append(Advisory("pip-audit", vuln["id"], raw["name"], raw["version"], list(fixes),
                                          None, "pip-audit reports no severity, counted as high"))


def parse_pip_audit(data: object) -> Report:
    report = Report("pip-audit")
    deps = data.get("dependencies") if isinstance(data, dict) else None
    if not isinstance(deps, list):
        report.problems.append("pip-audit: report has no `dependencies` list")
        return report
    for index, raw in enumerate(deps):
        _pip_dependency(index, raw, report)
    if report.dependencies == 0:
        report.problems.append("pip-audit: no dependency was audited; an empty audit never passes")
    return report


def evaluate(report: Report, waivers: waivers_mod.Waivers, today: dt.date) -> tuple[list[str], list[str]]:
    """Failures and notes for the report under the 02#24 rules."""
    failures = list(report.problems) + list(waivers.findings)
    notes = []
    for adv in report.advisories:
        if not adv.high:
            notes.append(f"{adv.label()}: below high, reported only")
        elif adv.fixes:
            failures.append(f"{adv.label()}: high with a fix ({', '.join(adv.fixes)}); upgrade, a waiver does "
                            f"not excuse a fixable advisory {RULE}")
        else:
            waiver, why = waivers.lookup(adv.id, adv.package, today)
            if waiver is None:
                failures.append(f"{adv.label()}: high without a fix; {why} {RULE}")
            else:
                notes.append(f"{adv.label()}: high without a fix, waived by {waiver.owner} until "
                             f"{waiver.expires.isoformat()}")
    return failures, notes
