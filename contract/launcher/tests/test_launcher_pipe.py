"""launcher-pipe/1 1.0 (02 §15.2) against its golden frames."""

import json
import shutil
import sys
from pathlib import Path

LAUNCHER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAUNCHER_ROOT.parent / "host" / "conformance"))

from kit import check_launcher  # noqa: E402


def launcher_copy(tmp_path: Path) -> Path:
    root = tmp_path / "launcher"
    shutil.copytree(LAUNCHER_ROOT, root, ignore=shutil.ignore_patterns("tests"))
    return root


def test_the_launcher_contract_conforms():
    assert check_launcher(LAUNCHER_ROOT) == []


def test_a_field_the_pipe_does_not_carry_is_reported(tmp_path):
    root = launcher_copy(tmp_path)
    (root / "golden" / "ready.json").write_text(json.dumps({"type": "ready", "status": "ok"}), encoding="utf-8")
    assert any(finding.startswith("golden/ready.json") for finding in check_launcher(root))


def test_a_message_without_a_golden_frame_is_reported(tmp_path):
    root = launcher_copy(tmp_path)
    (root / "golden" / "stop.json").unlink()
    assert "launcher message stop: no golden frame" in check_launcher(root)


def test_a_golden_frame_for_no_message_is_reported(tmp_path):
    root = launcher_copy(tmp_path)
    (root / "golden" / "token_refresh.json").write_text(json.dumps({"type": "token_refresh"}), encoding="utf-8")
    assert "golden/token_refresh.json: no launcher message token_refresh" in check_launcher(root)
