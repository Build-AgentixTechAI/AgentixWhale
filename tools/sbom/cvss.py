"""CVSS v3.0 and v3.1 base score from a vector string (02#24).

The formula is FIRST's (CVSS v3.1 specification section 7.1, Appendix A for Roundup; v3.0 section 8.1), the same
one the rustsec `cvss` crate 2.0.0 implements (`src/v3/base.rs`, `src/v3/score.rs`). Only the eight base metrics
count; temporal and environmental metrics may appear in the vector but do not change the base score.
"""

from __future__ import annotations

import math

HIGH = 7.0

AV = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}
AC = {"L": 0.77, "H": 0.44}
PR_UNCHANGED = {"N": 0.85, "L": 0.62, "H": 0.27}
PR_CHANGED = {"N": 0.85, "L": 0.68, "H": 0.5}
UI = {"N": 0.85, "R": 0.62}
CIA = {"H": 0.56, "L": 0.22, "N": 0.0}
SCOPE = {"U", "C"}
BASE = ("AV", "AC", "PR", "UI", "S", "C", "I", "A")
OTHER = {"E", "RL", "RC", "CR", "IR", "AR", "MAV", "MAC", "MPR", "MUI", "MS", "MC", "MI", "MA"}
VERSIONS = {"3.0", "3.1"}


class CvssError(ValueError):
    """The vector is not a CVSS v3.0 or v3.1 vector this module can score."""


def parse(vector: str) -> tuple[str, dict[str, str]]:
    """The version and the metrics of a `CVSS:3.x/AV:N/...` vector; raises CvssError."""
    if not isinstance(vector, str):
        raise CvssError(f"vector is {type(vector).__name__}, not a string")
    parts = vector.strip().split("/")
    head = parts[0].split(":")
    if len(head) != 2 or head[0] != "CVSS" or head[1] not in VERSIONS:
        raise CvssError(f"not a CVSS v3.0/v3.1 vector: {vector!r}")
    metrics: dict[str, str] = {}
    for part in parts[1:]:
        key, sep, value = part.partition(":")
        if not sep or not value:
            raise CvssError(f"malformed metric {part!r} in {vector!r}")
        if key in metrics:
            raise CvssError(f"metric {key} given twice in {vector!r}")
        if key not in BASE and key not in OTHER:
            raise CvssError(f"unknown metric {key} in {vector!r}")
        metrics[key] = value
    missing = [key for key in BASE if key not in metrics]
    if missing:
        raise CvssError(f"base metric(s) {', '.join(missing)} missing in {vector!r}")
    return head[1], metrics


def roundup(value: float, version: str) -> float:
    """The smallest number with one decimal that is >= value (v3.1 Appendix A avoids float noise)."""
    if version == "3.0":
        return math.ceil(round(value * 10, 6)) / 10  # the round() drops float noise such as 40.0000000001
    whole = round(value * 100_000)
    if whole % 10_000 == 0:
        return whole / 100_000.0
    return (math.floor(whole / 10_000) + 1) / 10.0


def _weight(table: dict[str, float], metrics: dict[str, str], key: str) -> float:
    value = metrics[key]
    if value not in table:
        raise CvssError(f"metric {key} has unknown value {value!r}")
    return table[value]


def base_score(vector: str) -> float:
    """The CVSS base score of the vector, 0.0 to 10.0; raises CvssError."""
    version, metrics = parse(vector)
    if metrics["S"] not in SCOPE:
        raise CvssError(f"metric S has unknown value {metrics['S']!r}")
    changed = metrics["S"] == "C"
    pr = _weight(PR_CHANGED if changed else PR_UNCHANGED, metrics, "PR")
    exploitability = 8.22 * _weight(AV, metrics, "AV") * _weight(AC, metrics, "AC") * pr * _weight(UI, metrics, "UI")
    iss = 1 - ((1 - _weight(CIA, metrics, "C")) * (1 - _weight(CIA, metrics, "I")) * (1 - _weight(CIA, metrics, "A")))
    if changed:
        impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15
    else:
        impact = 6.42 * iss
    if impact <= 0:
        return 0.0
    total = impact + exploitability
    if changed:
        total *= 1.08
    return roundup(min(total, 10.0), version)
