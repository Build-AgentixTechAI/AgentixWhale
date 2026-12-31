"""Validate CycloneDX 1.5 JSON SBOMs (02#24, 02 §15.4).

An SBOM passes when bomFormat is "CycloneDX", specVersion is exactly "1.5", serialNumber is a `urn:uuid:`,
metadata.component is present with a name, and every component (nested ones too) has a name, a version and a
purl `pkg:cargo/<name>@<version>` or `pkg:pypi/<name>@<version>` (percent-decoded, both parts non-empty).
`components` may be empty or absent: a crate without dependencies (host-bin) has none. Completeness comes from
the Cargo.lock cross-check: every package whose `source` starts with `registry+`, `sparse+` or `git+` must
appear in the SBOMs as `pkg:cargo/<name>@<version>` (qualifiers and subpath ignored), and a lock with no such
package fails. Several SBOMs (one per crate, as cargo-cyclonedx writes them) are checked against the lock
together. `require` names crates whose SBOM must be among them (by metadata.component.name). Each failure
names the file and what is wrong.

cargo-cyclonedx leaves dev-dependencies out of the SBOMs. With `dev_only` (dev_only.py, computed from
`cargo metadata`), a lock package that is missing from the SBOMs is reported in `notes` instead of failing only
when metadata proves workspace dev-dependencies alone reach it. Without it, every lock package is required.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

SPEC_VERSION = "1.5"
SERIAL = re.compile(r"^urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
PURL = re.compile(r"^pkg:(cargo|pypi)/([^@/]+)@([^@]+)$")
LOCK_SOURCES = ("registry+", "sparse+", "git+")


@dataclass
class Result:
    findings: list[str] = field(default_factory=list)
    purls: set[str] = field(default_factory=set)
    components: int = 0
    names: set[str] = field(default_factory=set)


def purl_key(purl: str) -> str:
    """`pkg:cargo/name@version` without qualifiers (`?..`) or subpath (`#..`), percent-decoded."""
    return unquote(purl.split("#", 1)[0].split("?", 1)[0])


def _walk(components: list, where: str, result: Result) -> None:
    for index, comp in enumerate(components):
        at = f"{where}[{index}]"
        if not isinstance(comp, dict):
            result.findings.append(f"{at}: not an object")
            continue
        result.components += 1
        name = comp.get("name")
        label = f"{at} ({name})" if isinstance(name, str) and name else at
        for key in ("name", "version"):
            if not isinstance(comp.get(key), str) or not comp[key].strip():
                result.findings.append(f"{label}: component has no {key}")
        purl = comp.get("purl")
        if not isinstance(purl, str) or not purl:
            result.findings.append(f"{label}: component has no purl")
        elif "%40" in purl.lower() or not PURL.match(purl_key(purl)):
            result.findings.append(f"{label}: purl {purl!r} is not pkg:cargo/<name>@<version> or "
                                   f"pkg:pypi/<name>@<version>")
        else:
            result.purls.add(purl_key(purl))
        nested = comp.get("components")
        if nested is not None:
            if isinstance(nested, list):
                _walk(nested, f"{label}.components", result)
            else:
                result.findings.append(f"{label}: components is not a list")


def _header(bom: dict, name: str) -> list[str]:
    findings = []
    if bom.get("bomFormat") != "CycloneDX":
        findings.append(f"{name}: bomFormat is {bom.get('bomFormat')!r}, not 'CycloneDX'")
    if bom.get("specVersion") != SPEC_VERSION:
        findings.append(f"{name}: specVersion is {bom.get('specVersion')!r}, not {SPEC_VERSION!r}")
    serial = bom.get("serialNumber")
    if not isinstance(serial, str) or not SERIAL.match(serial):
        findings.append(f"{name}: serialNumber {serial!r} is not urn:uuid:<lowercase uuid>")
    metadata = bom.get("metadata")
    component = metadata.get("component") if isinstance(metadata, dict) else None
    if not isinstance(component, dict) or not isinstance(component.get("name"), str) or not component["name"]:
        findings.append(f"{name}: metadata.component with a name is missing")
    return findings


def check_bom(bom: object, name: str) -> Result:
    """The findings and purls of one parsed SBOM."""
    result = Result()
    if not isinstance(bom, dict):
        result.findings.append(f"{name}: SBOM is not a JSON object")
        return result
    result.findings += _header(bom, name)
    metadata = bom.get("metadata")
    component = metadata.get("component") if isinstance(metadata, dict) else None
    if isinstance(component, dict) and isinstance(component.get("name"), str):
        result.names.add(component["name"])
    components = bom.get("components", [])
    if not isinstance(components, list):
        result.findings.append(f"{name}: components is not a list")
        return result
    _walk(components, f"{name}: components", result)
    return result


def check_file(path: Path) -> Result:
    name = path.as_posix()
    try:
        bom = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return Result(findings=[f"{name}: cannot be parsed as JSON: {error}"])
    return check_bom(bom, name)


def registry_packages(lock: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """(name, version) of every registry package in a Cargo.lock, and the problems reading it."""
    try:
        data = tomllib.loads(lock.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return [], [f"{lock.as_posix()}: cannot read Cargo.lock: {error}"]
    packages = data.get("package")
    if not isinstance(packages, list) or not packages:
        return [], [f"{lock.as_posix()}: no [[package]] entries"]
    found = []
    for pkg in packages:
        source = pkg.get("source") if isinstance(pkg, dict) else None
        if isinstance(source, str) and source.startswith(LOCK_SOURCES):
            found.append((str(pkg.get("name")), str(pkg.get("version"))))
    if not found:
        return [], [f"{lock.as_posix()}: no registry, sparse or git package to check the SBOMs against"]
    return found, []


def check(paths: list[Path], lock: Path | None = None, require: list[str] | None = None,
          dev_only: frozenset[tuple[str, str]] | None = None,
          notes: list[str] | None = None) -> tuple[list[str], int, int]:
    """Findings, the number of components and the number of lock packages checked. A lock package missing from
    the SBOMs but in `dev_only` is appended to `notes` instead of failing."""
    findings: list[str] = []
    purls: set[str] = set()
    names: set[str] = set()
    components = 0
    if not paths:
        return ["no SBOM given"], 0, 0
    for path in paths:
        result = check_file(path)
        findings += result.findings
        purls |= result.purls
        names |= result.names
        components += result.components
    for crate in require or []:
        if crate not in names:
            findings.append(f"no SBOM describes the required crate {crate} (metadata.component.name)")
    if lock is None:
        return findings, components, 0
    packages, problems = registry_packages(lock)
    findings += problems
    for name, version in packages:
        if f"pkg:cargo/{name}@{version}" in purls:
            continue
        if dev_only is not None and (name, version) in dev_only:
            if notes is not None:
                notes.append(f"{lock.as_posix()}: {name} {version} is not in the SBOM: only workspace "
                             f"dev-dependencies reach it (cargo metadata), not shipped")
        else:
            findings.append(f"{lock.as_posix()}: {name} {version} is not in the SBOM "
                            f"(no purl pkg:cargo/{name}@{version})")
    return findings, components, len(packages)
