"""Every advisory deny.toml ignores needs an expiring waiver (02#24).

cargo-deny's `[advisories].ignore` takes advisory ids as strings or as tables {id, reason}; it has no expiry,
so an ignore would stay forever. Each ignored id must have a valid, unexpired waiver in tools/sbom/waivers.toml.
Ignores carry no package, so the match is on the id alone. The `reason` in deny.toml is not an expiry, even
when it names a review date: the waiver is the owner's recorded decision.
"""

from __future__ import annotations

import datetime as dt
import tomllib
from pathlib import Path

import waivers as waivers_mod

RULE = "cargo-deny's ignore has no expiry (02#24)"


def ignored_ids(path: Path) -> tuple[list[str], list[str]]:
    """The advisory ids deny.toml ignores, and the problems reading it."""
    name = path.as_posix()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return [], [f"{name}: cannot read deny.toml: {error}"]
    advisories = data.get("advisories", {})
    if not isinstance(advisories, dict):
        return [], [f"{name}: [advisories] is not a table"]
    raw = advisories.get("ignore", [])
    if not isinstance(raw, list):
        return [], [f"{name}: [advisories].ignore is not an array"]
    ids, problems = [], []
    for index, entry in enumerate(raw):
        if isinstance(entry, str) and entry.strip():
            ids.append(entry.strip())
        elif isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].strip():
            ids.append(entry["id"].strip())
        else:
            problems.append(f"{name}: [advisories].ignore[{index}] is neither an id string nor a table with id")
    return ids, problems


def check(deny_toml: Path, waivers: waivers_mod.Waivers, today: dt.date) -> tuple[list[str], int]:
    """Failures, and the number of ignored ids read."""
    ids, failures = ignored_ids(deny_toml)
    failures = failures + list(waivers.findings)
    for advisory_id in ids:
        waiver, why = waivers.lookup(advisory_id, None, today)
        if waiver is None:
            failures.append(f"{deny_toml.as_posix()}: {advisory_id} is ignored; {why}; {RULE}")
    return failures, len(ids)
