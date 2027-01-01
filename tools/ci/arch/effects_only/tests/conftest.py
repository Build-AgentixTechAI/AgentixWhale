"""Shared fixtures of the 02#31 effects-only tests: import paths, the fake repository tree and planted files."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
REAL_REPO = HERE.parents[3]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PLANTED = FIXTURES / "planted"
sys.path.insert(0, str(HERE))

MARK = "VIOLATION: "


def expected(path: Path) -> list[tuple[int, str, str]]:
    """(line, kind, crate) of each line a planted file marks `VIOLATION: <kind> [<crate>]`."""
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if MARK in line:
            kind, _, crate = line.split(MARK, 1)[1].strip().partition(" ")
            found.append((number, kind, crate))
    return found


def plant(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A copy of the fake repository: clean host crates, the effect executor and a target/ folder."""
    root = tmp_path / "repo"
    shutil.copytree(FIXTURES / "repo", root)
    return root
