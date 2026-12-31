"""The test-only (dev-dependency) SBOM of the workspace, and its check (02#24, 02 §15.4).

cargo-cyclonedx 0.5.10 leaves dev-dependencies out of every SBOM it writes (they are not in the shipped
binaries). So that the Cargo.lock inventory stays complete, the packages only workspace dev-dependencies reach
(dev_only.py, from `cargo metadata` of the same lock) are written to one separate CycloneDX 1.5 SBOM,
`workspace-dev-dependencies.cdx.json`: every component has `scope: "excluded"` (CycloneDX: not part of the
shipped artifact) and the property `buildx:dependency-kind = dev-only`, and metadata carries
`buildx:sbom-kind = dev-only`. It never replaces a shipped SBOM and is never attached to a release.

The check (`check`) fails, naming each problem, when the dev SBOM:
- is not a valid CycloneDX 1.5 SBOM (sbom_check.check_bom), or lacks the dev-only markers or a component's
  `scope: "excluded"`;
- has a component whose purl is not exactly `pkg:cargo/<name>@<version>` of its own name and version (no
  qualifiers), whose bom-ref is not `<source>#<name>@<version>`, or a purl or bom-ref listed twice;
- lists a package that is not dev-only by the metadata (a false entry), or misses one that is (a missing entry);
- lists a package that a shipped SBOM (cargo-cyclonedx) also contains: cargo-cyclonedx would not ship a
  dev-only package, so the two disagree. This cross-check does not rely on dev_only.py.
"""

from __future__ import annotations

import datetime as dt
import json
import tomllib
import uuid
from pathlib import Path

import dev_only as dev_only_mod
import sbom_check

NAME = "buildx-workspace-dev-dependencies"
KIND = "buildx:sbom-kind"
DEP_KIND = "buildx:dependency-kind"
MARK = "dev-only"
FILENAME = "workspace-dev-dependencies.cdx.json"


def _checksums(lock: Path) -> dict[tuple[str, str], tuple[str, str | None]]:
    packages = tomllib.loads(lock.read_text(encoding="utf-8")).get("package", [])
    return {(str(p["name"]), str(p["version"])): (str(p["source"]), p.get("checksum"))
            for p in packages if isinstance(p, dict) and p.get("source")}


def build(metadata: Path, lock: Path, serial: str | None = None,
          timestamp: str | None = None) -> tuple[dict | None, list[str]]:
    """The dev SBOM for the lock, or None and the problems (metadata unreadable or not of this lock)."""
    dev, problems = dev_only_mod.dev_only(metadata, lock)
    if problems:
        return None, problems
    try:
        sources = _checksums(lock)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError) as error:
        return None, [f"{lock.as_posix()}: cannot read Cargo.lock: {error}"]
    components = []
    for name, version in sorted(dev):
        source, checksum = sources[(name, version)]
        component = {"type": "library", "bom-ref": f"{source}#{name}@{version}", "name": name, "version": version,
                     "scope": "excluded", "purl": f"pkg:cargo/{name}@{version}",
                     "properties": [{"name": DEP_KIND, "value": MARK}]}
        if checksum:
            component["hashes"] = [{"alg": "SHA-256", "content": checksum}]
        components.append(component)
    bom = {
        "bomFormat": "CycloneDX", "specVersion": sbom_check.SPEC_VERSION,
        "serialNumber": serial or f"urn:uuid:{uuid.uuid4()}", "version": 1,
        "metadata": {
            "timestamp": timestamp or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": {"components": [{"type": "application", "name": "tools/sbom dev_sbom.py"}]},
            "component": {"type": "application", "bom-ref": NAME, "name": NAME, "version": "0.0.0",
                          "description": "Packages only workspace dev-dependencies reach; not shipped"},
            "properties": [{"name": KIND, "value": MARK}],
        },
        "components": components,
    }
    return bom, []


def _props(item: dict) -> dict:
    props = item.get("properties")
    if not isinstance(props, list):
        return {}
    return {p.get("name"): p.get("value") for p in props if isinstance(p, dict)}


def is_dev_sbom(bom: object) -> bool:
    """True for the dev-only SBOM, or any SBOM with a component marked dev-only."""
    if not isinstance(bom, dict):
        return False
    metadata = bom.get("metadata")
    if isinstance(metadata, dict) and _props(metadata).get(KIND) == MARK:
        return True

    def marked(components: object) -> bool:
        return any(isinstance(c, dict) and (_props(c).get(DEP_KIND) == MARK or marked(c.get("components")))
                   for c in (components if isinstance(components, list) else []))

    return marked(bom.get("components"))


def check(path: Path, dev: frozenset[tuple[str, str]], shipped_purls: set[str],
          lock: Path | None = None) -> tuple[list[str], set[str]]:
    """Findings of the dev SBOM at `path` against the dev-only set, and its purls. With `lock`, each bom-ref
    must be exactly `<lock source>#<name>@<version>`."""
    name = path.as_posix()
    try:
        bom = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return [f"{name}: cannot be parsed as JSON: {error}"], set()
    result = sbom_check.check_bom(bom, name)
    findings = list(result.findings)
    if not isinstance(bom, dict):
        return findings, set()
    metadata = bom.get("metadata")
    if not (isinstance(metadata, dict) and _props(metadata).get(KIND) == MARK):
        findings.append(f"{name}: metadata.properties has no {KIND} = {MARK}; not the dev-only SBOM")
    sources: dict[tuple[str, str], tuple[str, str | None]] = {}
    if lock is not None:
        try:
            sources = _checksums(lock)
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError) as error:
            findings.append(f"{lock.as_posix()}: cannot read Cargo.lock to check bom-refs: {error}")
    components = bom.get("components")
    seen_purls: set[str] = set()
    seen_refs: set[str] = set()
    for index, comp in enumerate(components if isinstance(components, list) else []):
        if not isinstance(comp, dict):
            continue
        label = f"{name}: components[{index}] ({comp.get('name')})"
        purl, ref = comp.get("purl"), comp.get("bom-ref")
        expected_purl = f"pkg:cargo/{comp.get('name')}@{comp.get('version')}"
        if purl != expected_purl:
            findings.append(f"{label}: purl {purl!r} is not exactly {expected_purl!r} (name, version, no qualifiers)")
        key = (str(comp.get("name")), str(comp.get("version")))
        expected_ref = f"{sources[key][0]}#{key[0]}@{key[1]}" if key in sources else None
        if not isinstance(ref, str) or not ref.endswith(f"#{key[0]}@{key[1]}") \
                or (lock is not None and ref != expected_ref):
            findings.append(f"{label}: bom-ref {ref!r} is not <lock source>#{key[0]}@{key[1]}")
        if purl in seen_purls:
            findings.append(f"{label}: purl {purl!r} is listed twice")
        if ref in seen_refs:
            findings.append(f"{label}: bom-ref {ref!r} is listed twice")
        seen_purls.add(purl)
        seen_refs.add(ref)
        if comp.get("scope") != "excluded":
            findings.append(f"{label}: scope is {comp.get('scope')!r}, not 'excluded'")
        if _props(comp).get(DEP_KIND) != MARK:
            findings.append(f"{label}: no property {DEP_KIND} = {MARK}")
        if isinstance(comp.get("components"), list) and comp["components"]:
            findings.append(f"{label}: nested components are not allowed in the dev-only SBOM")
    expected = {f"pkg:cargo/{n}@{v}" for n, v in dev}
    for purl in sorted(result.purls - expected):
        findings.append(f"{name}: {purl} is not dev-only by cargo metadata (false entry)")
    for purl in sorted(expected - result.purls):
        findings.append(f"{name}: dev-only {purl} is missing")
    for purl in sorted(result.purls & shipped_purls):
        findings.append(f"{name}: {purl} is listed as dev-only but a shipped SBOM (cargo-cyclonedx) contains it")
    return findings, result.purls
