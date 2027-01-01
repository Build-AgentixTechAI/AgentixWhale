"""What the 02#32 quality lints share: a finding, and the line of a key in a TOML file."""

from __future__ import annotations

import re
from dataclasses import dataclass

# The Cargo.toml tables that list a crate's dependencies (also under [target.'cfg(..)'.*]).
DEP_SECTIONS = ("dependencies", "dev-dependencies", "build-dependencies")
DEPS_PATH = "tools/ci/quality/deps.toml"


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}: {self.message}"


def _table_of(header: str) -> str:
    """The last dotted part of a TOML table header: `target.'cfg(unix)'.dependencies` -> `dependencies`."""
    return header.rsplit(".", 1)[-1].strip().strip("'\"")


def key_line(text: str, key: str, sections: tuple[str, ...] | list[str] | None = None) -> int:
    """The line of `key = ...` (or of a `[<section>.key]` table) inside one of `sections`; 1 if not found."""
    current, pattern = "", re.compile(rf'["\']?{re.escape(key)}["\']?\s*[=.]')
    for number, row in enumerate(text.splitlines(), 1):
        stripped = row.strip()
        if stripped.startswith("["):
            current = stripped.strip("[]").strip()
            parent, _, last = current.rpartition(".")
            if sections is not None and last.strip("'\"") == key and _table_of(parent) in sections:
                return number
            continue
        if (sections is None or _table_of(current) in sections or current in sections) and pattern.match(stripped):
            return number
    return 1


def header_line(text: str, section: str) -> int:
    """The line of the `[section]` header; 1 if not found."""
    return next((number for number, row in enumerate(text.splitlines(), 1)
                 if row.strip().strip("[]").strip().strip("'\"") == section and row.strip().startswith("[")), 1)
