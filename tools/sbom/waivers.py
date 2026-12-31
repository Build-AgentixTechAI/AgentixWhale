"""The recorded advisory waivers of tools/sbom/waivers.toml (02#24).

A waiver is the owner's decision to accept one advisory without a fix until a date. Each `[[waiver]]` needs
id, package, reason, expires (YYYY-MM-DD) and owner. A waiver is valid up to and including its expiry day.
A waiver with a missing or malformed field is a finding of its own and excuses nothing.
"""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

FIELDS = ("id", "package", "reason", "expires", "owner")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class Waiver:
    id: str
    package: str
    reason: str
    expires: dt.date
    owner: str

    def valid_on(self, today: dt.date) -> bool:
        return today <= self.expires


@dataclass
class Waivers:
    path: str
    entries: list[Waiver]
    findings: list[str]

    def lookup(self, advisory_id: str, package: str | None, today: dt.date) -> tuple[Waiver | None, str]:
        """The waiver that excuses the id (and package, when given) today, or None and why not."""
        matches = [w for w in self.entries if w.id == advisory_id and (package is None or w.package == package)]
        if not matches:
            return None, f"no waiver in {self.path}"
        valid = [w for w in matches if w.valid_on(today)]
        if valid:
            return valid[0], "waived"
        latest = max(w.expires for w in matches)
        return None, f"waiver in {self.path} expired on {latest.isoformat()}"


def _expires(value: object) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return None
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str) and DATE.match(value):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _entry(path: str, index: int, raw: object) -> tuple[Waiver | None, list[str]]:
    where = f"{path}: waiver #{index}"
    if not isinstance(raw, dict):
        return None, [f"{where} is not a table"]
    problems = []
    for field in FIELDS:
        value = raw.get(field)
        if field == "expires":
            if _expires(value) is None:
                problems.append(f"{where} ({raw.get('id', '?')}): expires must be a date YYYY-MM-DD, got {value!r}")
        elif not isinstance(value, str) or not value.strip():
            problems.append(f"{where} ({raw.get('id', '?')}): field {field} is missing or empty")
    extra = sorted(set(raw) - set(FIELDS))
    if extra:
        problems.append(f"{where} ({raw.get('id', '?')}): unknown field(s) {', '.join(extra)}")
    if problems:
        return None, problems
    return Waiver(raw["id"], raw["package"], raw["reason"], _expires(raw["expires"]), raw["owner"]), []


def load(path: Path) -> Waivers:
    """Read the waivers file. An unreadable file is a finding, so nothing gets waived by accident."""
    name = path.as_posix()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return Waivers(name, [], [f"{name}: cannot read the waivers file: {error}"])
    extra = sorted(set(data) - {"waiver"})
    findings = [f"{name}: unknown top-level key(s) {', '.join(extra)}"] if extra else []
    raw = data.get("waiver", [])
    if not isinstance(raw, list):
        return Waivers(name, [], findings + [f"{name}: waiver must be an array of tables ([[waiver]])"])
    entries = []
    for index, item in enumerate(raw, 1):
        waiver, problems = _entry(name, index, item)
        findings += problems
        if waiver is not None:
            entries.append(waiver)
    return Waivers(name, entries, findings)
