"""Shared paths and helpers of the 02#28 host-decides tests."""

from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REAL_REPO = HERE.parents[3]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CHECK = HERE / "check_host_decides.py"
sys.path.insert(0, str(HERE))

import hd_contract  # noqa: E402

COMMANDS = hd_contract.load(REAL_REPO / "contract" / "host")
MARK = re.compile(r"//\s*VIOLATION\b")


def marked_lines(text: str) -> set[int]:
    """The lines a fixture marks with `// VIOLATION`."""
    return {number for number, line in enumerate(text.splitlines(), 1) if MARK.search(line)}
