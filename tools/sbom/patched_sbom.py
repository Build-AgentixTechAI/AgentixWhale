"""The inventory of path-patched crates: every one the workspace reaches, as a CycloneDX 1.5 SBOM (02#24).

cargo-cyclonedx SBOMs and the lock cross-check of `sbom_check` cover registry and git packages only, and the
dev-only SBOM does the same. A path-patched crate (no `source` in the lock) would be in neither, so this
module lists them separately, from the same cargo metadata:
- `scope: required` when a normal or build edge from a workspace member reaches it (shipped);
- `scope: excluded` when only dev-dependencies reach it;
- purl `pkg:cargo/<name>@<version>`, the crates.io version it patches, so a reader matches it to advisories
  as cargo-audit does;
- the upstream sha256 as its hash, and its patch directory as a property.

It fails when:
- the metadata has a path package that is neither a workspace member nor recorded in patched_crates.toml
  (an unlisted path crate);
- a recorded crate is not in the metadata.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import dev_only
import patched_crates

NAME = "workspace-patched-crates"
RULE = "every path-patched crate is in the patched-crates SBOM (02#24)"


def build(metadata: Path, record: Path = patched_crates.RECORD, serial: str | None = None) -> tuple[dict, list[str]]:
    crates, findings = patched_crates.load_record(record)
    try:
        data = json.loads(metadata.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return {}, findings + [f"{metadata.as_posix()}: cannot read cargo metadata: {error}"]
    by_id, deps, members, problems = dev_only._graph(data)
    if findings or problems:
        return {}, findings + [f"{metadata.as_posix()}: {p}" for p in problems]
    shipped = dev_only._walk(members, deps, dev_only.SHIPPED_KINDS)
    reached = dev_only._walk(members, deps, None)
    path_pkgs = {(p["name"], p["version"]): pid for pid, p in by_id.items()
                 if pid in reached and not p.get("source") and pid not in members}
    recorded = {(c["name"], c["version"]): c for c in crates}
    for key in sorted(set(path_pkgs) - set(recorded)):
        findings.append(f"{key[0]} {key[1]} is a path package outside the workspace members but not recorded in "
                        f"{record.name}")
    for key in sorted(set(recorded) - set(path_pkgs)):
        findings.append(f"{key[0]} {key[1]} is recorded in {record.name} but the workspace does not reach it")
    components = []
    for key in sorted(set(path_pkgs) & set(recorded)):
        crate, name, version = recorded[key], key[0], key[1]
        components.append({
            "type": "library", "bom-ref": f"{crate['dir']}#{name}@{version}", "name": name, "version": version,
            "scope": "required" if path_pkgs[key] in shipped else "excluded",
            "purl": f"pkg:cargo/{name}@{version}",
            "hashes": [{"alg": "SHA-256", "content": crate["checksum"]}],
            "properties": [{"name": "buildx:patch-dir", "value": crate["dir"]},
                           {"name": "buildx:patched-from", "value": f"crates.io {name} {version}"}]})
    bom = {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
           "serialNumber": f"urn:uuid:{serial or uuid.uuid4()}",
           "metadata": {"component": {"type": "application", "bom-ref": NAME, "name": NAME, "version": "0"}},
           "components": components}
    return bom, [f"{f} ({RULE})" for f in findings]


def write(metadata: Path, out: Path, record: Path = patched_crates.RECORD) -> tuple[list[str], int, int]:
    """(findings, shipped count, dev-only count); the SBOM is written only without findings."""
    bom, findings = build(metadata, record)
    if findings:
        return findings, 0, 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(bom, indent=2) + "\n", encoding="utf-8")
    shipped = sum(c["scope"] == "required" for c in bom["components"])
    return [], shipped, len(bom["components"]) - shipped
