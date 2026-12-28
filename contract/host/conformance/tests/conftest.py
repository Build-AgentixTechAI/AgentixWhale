import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kit import HOST_ROOT  # noqa: E402


@pytest.fixture
def contract_copy(tmp_path: Path) -> Path:
    """A writable copy of contract/host to plant faults in."""
    root = tmp_path / "host"
    shutil.copytree(HOST_ROOT, root, ignore=shutil.ignore_patterns("conformance"))
    return root
