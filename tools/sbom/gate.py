"""The required-results gate of 02#24: a required result that is missing, skipped or wrong fails.

Each CI step writes `<check>.result.json`:

    {"check": "<check>", "tool": "<tool>", "tool_version": "<x.y.z>", "outcome": "pass" | "fail",
     "exit_code": <int>, "findings": [<str>, ...], "target": "<what was scanned>"}

`exit_code` is the exit code of the step that decided the outcome. The gate fails on a missing or unparseable
file, a check name that differs from the file name, a tool other than the one [gate.tools] names, an outcome
other than "pass" (also "skipped"), a tool_version that differs from tools/sbom/pins.toml for a pinned tool,
and a nonzero exit_code reported as pass.
With the GitHub Actions `toJSON(needs)`, every required job must be present with result "success"; skipped,
cancelled and failure all fail. An empty required list fails: a gate that requires nothing proves nothing.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

OUTCOMES = {"pass", "fail"}
KEYS = ("check", "tool", "tool_version", "outcome", "exit_code", "findings", "target")
SEMVER = re.compile(r"\b(\d+\.\d+\.\d+)\b")


class PinsError(Exception):
    """pins.toml cannot be read or lacks a section."""


def load_pins(path: Path) -> dict:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise PinsError(f"{path.as_posix()}: cannot read: {error}") from error
    tools, gate = data.get("tools"), data.get("gate")
    if not isinstance(tools, dict) or not isinstance(gate, dict):
        raise PinsError(f"{path.as_posix()}: needs [tools.<name>] and [gate] tables")
    for key in ("required", "required_jobs"):
        value = gate.get(key)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise PinsError(f"{path.as_posix()}: [gate].{key} must be a list of strings")
    named = gate.get("tools")
    if not isinstance(named, dict) or any(name not in named for name in gate["required"]):
        raise PinsError(f"{path.as_posix()}: [gate.tools] must name the tool of every required result")
    return data


def tool_version(output: str) -> str | None:
    """The first x.y.z in a tool's `--version` output (`cargo-deny 0.22.3` gives 0.22.3)."""
    match = SEMVER.search(output or "")
    return match.group(1) if match else None


def make_result(check: str, tool: str, version_output: str, exit_code: int, findings: list[str],
                target: str) -> dict:
    """A result record; the outcome follows the exit code, so the two cannot disagree."""
    return {"check": check, "tool": tool, "tool_version": tool_version(version_output) or "unknown",
            "outcome": "pass" if exit_code == 0 else "fail", "exit_code": exit_code,
            "findings": findings, "target": target}


def _shape(name: str, data: object) -> list[str]:
    if not isinstance(data, dict):
        return [f"{name}: result is not a JSON object"]
    missing = [key for key in KEYS if key not in data]
    if missing:
        return [f"{name}: result lacks {', '.join(missing)}"]
    if not isinstance(data["exit_code"], int) or isinstance(data["exit_code"], bool):
        return [f"{name}: exit_code {data['exit_code']!r} is not an integer"]
    if not isinstance(data["findings"], list):
        return [f"{name}: findings is not a list"]
    return []


def check_result(name: str, path: Path, pins: dict) -> list[str]:
    """The findings for one required result file."""
    if not path.is_file():
        return [f"{name}: required result {path.name} is missing (the step did not run or did not report)"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return [f"{name}: {path.name} cannot be parsed: {error}"]
    problems = _shape(name, data)
    if problems:
        return problems
    findings = []
    if data["check"] != name:
        findings.append(f"{name}: {path.name} reports check {data['check']!r}")
    if data["outcome"] not in OUTCOMES:
        findings.append(f"{name}: outcome {data['outcome']!r} is not pass; a skipped check is not a pass")
    elif data["outcome"] != "pass":
        findings.append(f"{name}: outcome fail ({len(data['findings'])} finding(s), exit {data['exit_code']})")
    elif data["exit_code"] != 0:
        findings.append(f"{name}: outcome pass with exit code {data['exit_code']} is inconsistent")
    expected = pins["gate"]["tools"].get(name)
    if data["tool"] != expected:
        findings.append(f"{name}: tool {data['tool']!r} ran, [gate.tools] expects {expected!r}")
    pin = pins["tools"].get(data["tool"])
    if isinstance(pin, dict) and data["tool_version"] != pin.get("version"):
        findings.append(f"{name}: {data['tool']} {data['tool_version']} ran, pins.toml pins {pin.get('version')}")
    return findings


def check_needs(needs_json: str, required_jobs: list[str]) -> list[str]:
    """Findings for the `toJSON(needs)` of the gate job."""
    try:
        needs = json.loads(needs_json)
    except ValueError as error:
        return [f"needs: cannot be parsed: {error}"]
    if not isinstance(needs, dict):
        return ["needs: not a JSON object"]
    findings = []
    for job in required_jobs:
        entry = needs.get(job)
        result = entry.get("result") if isinstance(entry, dict) else None
        if entry is None:
            findings.append(f"job {job}: not in needs; the gate must need every required job")
        elif result != "success":
            findings.append(f"job {job}: result {result!r}, not success")
    return findings


def run(results_dir: Path | None, pins: dict, needs_json: str | None) -> tuple[list[str], int]:
    """Gate findings, and the number of results and jobs checked."""
    required, jobs = pins["gate"]["required"], pins["gate"]["required_jobs"]
    findings = []
    if not required and not jobs:
        return ["gate: [gate].required and required_jobs are empty; a gate that requires nothing proves nothing"], 0
    for name in required:
        if results_dir is None:
            findings.append(f"{name}: required result, but no results folder was given")
        else:
            findings += check_result(name, results_dir / f"{name}.result.json", pins)
    if needs_json is not None:
        findings += check_needs(needs_json, jobs)
    elif jobs:
        findings.append("gate: required jobs are listed but --needs-json was not given")
    return findings, len(required) + (len(jobs) if needs_json is not None else 0)
