"""Prove the planted vulnerable crate fails (02#24 integration test).

fixtures/planted/ depends on smallvec 1.6.0, hit by RUSTSEC-2021-0003 (CVSS 9.8, patched >= 1.6.1). On CI the
pinned cargo-audit and cargo-deny scan it. The proof holds only when all of these hold: cargo-audit exited
nonzero and its JSON report lists the id, the 02#24 policy (advisories.py) rejects that report naming the id,
and cargo-deny exited nonzero and its `--format json` output holds an error diagnostic for the id
(advisory.id, parsed, not a substring match). A tool that exits 0 or omits the id breaks the proof.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import advisories
import waivers as waivers_mod

PLANTED_ID = "RUSTSEC-2021-0003"


def _audit(report_path: Path, audit_exit: int, advisory_id: str, waivers: waivers_mod.Waivers,
           today: dt.date) -> list[str]:
    problems = []
    if audit_exit == 0:
        problems.append("cargo-audit exited 0 on the planted lockfile; it must fail")
    data, error = advisories.read_json(report_path)
    if error:
        return problems + [f"cargo-audit report: {error}"]
    report = advisories.parse_cargo_audit(data)
    listed = [adv for adv in report.advisories if adv.id == advisory_id]
    if not listed:
        return problems + [f"cargo-audit report does not list {advisory_id}"]
    failures, _ = advisories.evaluate(report, waivers, today)
    if not any(line.startswith(f"{adv.label()}: high") for adv in listed for line in failures):
        problems.append(f"the 02#24 policy did not reject {advisory_id} in the cargo-audit report")
    return problems


def deny_diagnostics(text: str) -> tuple[list[dict], int]:
    """The `diagnostic` objects of `cargo deny --format json` output, and the number of lines that are not JSON.

    UNVERIFIED SHAPE: cargo-deny never ran here. The expected shape is one JSON object per line, a diagnostic
    being {"type": "diagnostic", "fields": {"severity": "error", "code": "vulnerability", "message": ...,
    "advisory": {"id": "RUSTSEC-...", ...}, ...}}. Anything else is ignored, so a changed shape fails the proof
    (no matching diagnostic) instead of passing it.
    """
    diagnostics, other = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            other += 1
            continue
        if isinstance(item, dict) and item.get("type") == "diagnostic" and isinstance(item.get("fields"), dict):
            diagnostics.append(item["fields"])
    return diagnostics, other


def _names(fields: dict, advisory_id: str) -> bool:
    advisory = fields.get("advisory")
    return (isinstance(advisory, dict) and advisory.get("id") == advisory_id and fields.get("severity") == "error"
            and fields.get("code") == "vulnerability")


def _deny(output_path: Path, deny_exit: int, advisory_id: str) -> list[str]:
    problems = []
    if deny_exit == 0:
        problems.append("cargo-deny exited 0 on the planted package; it must fail")
    try:
        text = output_path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        return problems + [f"cargo-deny output: cannot be read: {error}"]
    diagnostics, other = deny_diagnostics(text)
    if not any(_names(fields, advisory_id) for fields in diagnostics):
        problems.append(f"cargo-deny JSON output has no error diagnostic with advisory.id {advisory_id} "
                        f"({len(diagnostics)} diagnostics, {other} non-JSON lines)")
    return problems


def verify(audit_report: Path, audit_exit: int, deny_output: Path, deny_exit: int,
           waivers: waivers_mod.Waivers, today: dt.date, advisory_id: str = PLANTED_ID) -> list[str]:
    """Reasons the proof does not hold; empty when the planted crate failed both tools and the policy."""
    return _audit(audit_report, audit_exit, advisory_id, waivers, today) + _deny(deny_output, deny_exit, advisory_id)
