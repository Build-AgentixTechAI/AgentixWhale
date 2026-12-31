"""Shared paths and helpers of the 02#24 supply-chain tests."""

from __future__ import annotations

import copy
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REAL_REPO = HERE.parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PLANTED = HERE / "fixtures" / "planted"
CHECK = HERE / "check_supply_chain.py"
TODAY = dt.date(2026, 12, 31)
sys.path.insert(0, str(HERE))


def load_json(name: str) -> dict:
    return copy.deepcopy(json.loads((FIXTURES / name).read_text(encoding="utf-8")))


def write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def waiver_toml(path: Path, *entries: dict) -> Path:
    """A waivers.toml with the given [[waiver]] tables (values written as TOML strings, expires as a date)."""
    lines = []
    for entry in entries:
        lines.append("[[waiver]]")
        for key, value in entry.items():
            lines.append(f"{key} = {value}" if key == "expires" else f"{key} = {json.dumps(value)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def waiver(**changes) -> dict:
    entry = {"id": "RUSTSEC-2099-0001", "package": "nofix", "reason": "no release fixes it yet",
             "expires": "2027-01-31", "owner": "owner"}
    entry.update(changes)
    return {key: value for key, value in entry.items() if value is not None}
