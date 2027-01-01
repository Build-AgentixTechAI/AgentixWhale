"""The command list comes from the contract at run time, never from a list in the check (02#28)."""

from __future__ import annotations

import json
import shutil

import pytest
from conftest import REAL_REPO, hd_contract

SCHEMAS = sorted((REAL_REPO / "contract/host/schemas/commands").glob("*.json"))


def test_one_type_per_schema_from_the_real_contract():
    commands = hd_contract.load(REAL_REPO / "contract" / "host")
    assert len(SCHEMAS) > 0
    assert len(commands.by_title) == len(SCHEMAS)
    assert commands.by_title["StepStart"] == "step.start"
    assert commands.by_title["CheckRun"] == "check.run"
    assert commands.by_title["EffectPerform"] == "effect.perform"
    assert commands.by_title["MachineStatusRequest"] == "machine.status_request"
    for path in SCHEMAS:
        title = json.loads(path.read_text(encoding="utf-8"))["title"]
        assert title in commands.by_title


def test_the_command_frame_type_is_read_too():
    commands = hd_contract.load(REAL_REPO / "contract" / "host")
    assert commands.frame_type == "command"
    assert commands.wire_names()["command"] == "Command"


def test_the_commands_folder_itself_is_accepted():
    commands = hd_contract.load(REAL_REPO / "contract/host/schemas/commands")
    assert len(commands.by_title) == len(SCHEMAS)


def test_an_added_schema_needs_no_edit(tmp_path):
    folder = tmp_path / "schemas" / "commands"
    shutil.copytree(REAL_REPO / "contract/host/schemas/commands", folder)
    (folder / "plan_make.json").write_text(json.dumps({"title": "PlanMake", "description": "Command plan.make: new"}))
    commands = hd_contract.load(tmp_path)
    assert commands.by_title["PlanMake"] == "plan.make"
    assert len(commands.by_title) == len(SCHEMAS) + 1
    assert commands.frame_type is None


@pytest.mark.parametrize("schema, reason", [
    ({"description": "Command step.start: x"}, "no type name"),
    ({"title": "step start", "description": "Command step.start: x"}, "no type name"),
    ({"title": "StepStart", "description": "Starts a step"}, "must start with"),
    ({"title": "StepStart"}, "must start with"),
])
def test_a_bad_schema_is_a_contract_error(tmp_path, schema, reason):
    folder = tmp_path / "schemas" / "commands"
    folder.mkdir(parents=True)
    (folder / "bad.json").write_text(json.dumps(schema))
    with pytest.raises(hd_contract.ContractError, match=reason):
        hd_contract.load(tmp_path)


def test_unreadable_duplicate_and_empty_contracts_are_errors(tmp_path):
    with pytest.raises(hd_contract.ContractError, match="no command schemas folder"):
        hd_contract.load(tmp_path)
    folder = tmp_path / "schemas" / "commands"
    folder.mkdir(parents=True)
    with pytest.raises(hd_contract.ContractError, match="no command schemas"):
        hd_contract.load(tmp_path)
    (folder / "a.json").write_text("{not json")
    with pytest.raises(hd_contract.ContractError, match="cannot read"):
        hd_contract.load(tmp_path)
    one = {"title": "StepStart", "description": "Command step.start: x"}
    (folder / "a.json").write_text(json.dumps(one))
    (folder / "b.json").write_text(json.dumps(one))
    with pytest.raises(hd_contract.ContractError, match="defined twice"):
        hd_contract.load(tmp_path)
