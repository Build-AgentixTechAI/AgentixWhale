"""Attach SBOMs to a release manifest by hash, and verify them (02#24).

PROVISIONAL: the release manifest belongs to 02#23, which has not defined it yet. This module assumes only
{"artifacts": [{"name": ..., "sha256": ..., ...}]} and adds to one artifact entry:

    "sbom": {"path": "<SBOM path, relative to the manifest's folder>", "sha256": "<hex>", "format": "cyclonedx-1.5"}

`verify` fails when an artifact has no sbom entry, the SBOM file is missing, its sha256 differs, its format is
not cyclonedx-1.5, the path resolves (symlinks included) outside the manifest's folder, or the SBOM fails
sbom_check. Once 02#23 fixes the format, this module follows it.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import sbom_check

FORMAT = "cyclonedx-1.5"
HEX = re.compile(r"^[0-9a-f]{64}$")


class ManifestError(Exception):
    """The manifest cannot be read or the artifact is not in it."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise ManifestError(f"{path.as_posix()}: cannot be parsed as JSON: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("artifacts"), list) or not data["artifacts"]:
        raise ManifestError(f"{path.as_posix()}: no non-empty `artifacts` list")
    return data


def attach(manifest: Path, artifact: str, sbom: Path) -> str:
    """Add the sbom entry to the named artifact; returns the SBOM's sha256. Raises ManifestError."""
    data = load(manifest)
    entries = [a for a in data["artifacts"] if isinstance(a, dict) and a.get("name") == artifact]
    if len(entries) != 1:
        raise ManifestError(f"{manifest.as_posix()}: {len(entries)} artifacts named {artifact!r}, need exactly 1")
    findings, _, _ = sbom_check.check([sbom])
    if findings:
        raise ManifestError("SBOM fails the check, not attached: " + "; ".join(findings[:5]))
    base = manifest.resolve().parent
    try:
        rel = sbom.resolve().relative_to(base).as_posix()
    except ValueError as error:
        raise ManifestError(f"{sbom.as_posix()} is not under the manifest's folder {base.as_posix()}") from error
    digest = sha256(sbom)
    entries[0]["sbom"] = {"path": rel, "sha256": digest, "format": FORMAT}
    manifest.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return digest


def _artifact_findings(base: Path, index: int, art: object) -> list[str]:
    if not isinstance(art, dict) or not isinstance(art.get("name"), str):
        return [f"artifacts[{index}]: not an object with a name"]
    where = f"artifact {art['name']}"
    entry = art.get("sbom")
    if not isinstance(entry, dict):
        return [f"{where}: no sbom entry"]
    path, digest = entry.get("path"), entry.get("sha256")
    findings = []
    if entry.get("format") != FORMAT:
        findings.append(f"{where}: sbom format is {entry.get('format')!r}, not {FORMAT!r}")
    if not isinstance(digest, str) or not HEX.match(digest):
        findings.append(f"{where}: sbom sha256 {digest!r} is not 64 lowercase hex digits")
    if not isinstance(path, str) or not path or Path(path).is_absolute():
        return findings + [f"{where}: sbom path {path!r} is not a relative path inside the manifest's folder"]
    file = (base / path).resolve()  # follows symlinks and `..`
    if not file.is_relative_to(base):
        return findings + [f"{where}: sbom path {path!r} resolves to {file.as_posix()}, outside the manifest's "
                           f"folder"]
    if not file.is_file():
        return findings + [f"{where}: sbom file {path} is missing"]
    actual = sha256(file)
    if isinstance(digest, str) and actual != digest:
        findings.append(f"{where}: sbom {path} has sha256 {actual}, the manifest says {digest}")
    bom_findings, components, _ = sbom_check.check([file])
    findings += [f"{where}: {line}" for line in bom_findings]
    if components == 0 and art.get("dependency_free") is not True:
        findings.append(f"{where}: sbom {path} lists no components; an artifact without dependencies must say "
                        f"\"dependency_free\": true")
    return findings


def verify(manifest: Path) -> tuple[list[str], int]:
    """Findings, and the number of artifacts checked. Raises ManifestError when unreadable."""
    data = load(manifest)
    base = manifest.resolve().parent
    findings = []
    for index, art in enumerate(data["artifacts"]):
        findings += _artifact_findings(base, index, art)
    return findings, len(data["artifacts"])
