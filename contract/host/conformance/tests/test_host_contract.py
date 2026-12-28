"""atrium-host/1 1.0 against 03 Part C §1 and the conformance rules of 02#4."""

import json
from pathlib import Path

import pytest

from kit import HOST_ROOT, MATCHERS, check_contract, errors, load_json, registry_for

# 03 Part C §1.2 (with §1.12's relay frames), §1.4 and §1.5: every message of the link.
PLAN_FRAMES = {"challenge", "auth", "hello", "welcome", "events", "events.ack", "events.resend",
               "artifact.release", "command", "command.ack", "live", "ping", "pong", "telemetry", "error",
               "relay.request", "relay.response", "relay.body", "relay.end", "relay.ws.open", "relay.ws.accepted",
               "relay.ws.message", "relay.ws.close"}
PLAN_COMMANDS = {"worktree.prepare", "worktree.clean_checkout", "worktree.remove", "step.start", "step.cancel",
                 "step.steer", "step.resume", "check.run", "effect.perform", "effect.reconcile", "service.start",
                 "service.stop", "knowledge.build", "project.sync", "preview.open", "preview.close", "workspace.add",
                 "workspace.remove", "machine.status_request", "machine.disconnect", "host.update",
                 "command.tombstone"}
PLAN_EVENTS = {"worktree.prepared", "worktree.checkout_ready", "worktree.removed", "step.started",
               "step.permission_requested", "step.finished", "agent.started", "agent.finished", "provider.call",
               "check.result", "effect.result", "process.survivors", "service.state", "preview.state",
               "knowledge.progress", "knowledge.built", "knowledge.failed", "project.synced", "artifact.published",
               "machine.readiness", "machine.snapshot", "workspace.state", "host.update_state"}
PLAN_LIVE = {"activity", "log.tail", "resources"}


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def edit_json(path: Path, change) -> None:
    data = load_json(path)
    change(data)
    write_json(path, data)


def schema_names(folder: str) -> set[str]:
    return {path.stem for path in (HOST_ROOT / "schemas" / folder).glob("*.json")}


def file_names(kinds: set[str]) -> set[str]:
    return {kind.replace(".", "_") for kind in kinds}


def reported(findings: list[str], prefix: str, text: str = "") -> bool:
    return any(finding.startswith(prefix) and text in finding for finding in findings)


def test_the_contract_conforms():
    assert check_contract() == []


def test_every_message_of_03_part_c_section_1_has_a_schema():
    assert schema_names("frames") == file_names(PLAN_FRAMES)
    assert schema_names("commands") == file_names(PLAN_COMMANDS)
    assert schema_names("events") == file_names(PLAN_EVENTS)
    assert schema_names("live") == file_names(PLAN_LIVE)


def test_the_kind_enums_name_exactly_the_messages():
    defs = load_json(HOST_ROOT / "schemas" / "common.json")["$defs"]
    assert set(defs["command_kind"]["enum"]) == PLAN_COMMANDS
    assert set(defs["event_kind"]["enum"]) == PLAN_EVENTS


def test_a_golden_frame_that_fails_its_schema_is_reported(contract_copy):
    edit_json(contract_copy / "golden/frames/hello.json", lambda frame: frame.pop("mac"))
    assert reported(check_contract(contract_copy), "golden/frames/hello.json", "'mac' is a required property")


def test_a_command_payload_that_fails_its_schema_is_reported(contract_copy):
    edit_json(contract_copy / "golden/commands/step_start.json", lambda frame: frame["payload"].pop("provider"))
    assert reported(check_contract(contract_copy), "golden/commands/step_start.json", "'provider'")


def test_a_schema_without_a_golden_frame_is_reported(contract_copy):
    (contract_copy / "golden/events/step_finished.json").unlink()
    assert ("schemas/events/step_finished.json: no golden frame at golden/events/step_finished.json"
            in check_contract(contract_copy))


def test_a_golden_frame_without_a_schema_is_reported(contract_copy):
    write_json(contract_copy / "golden/events/step_paused.json", {"type": "events", "v": "1.0"})
    assert "golden/events/step_paused.json: golden frame with no schema" in check_contract(contract_copy)


def test_a_property_without_an_export_class_is_reported(contract_copy):
    edit_json(contract_copy / "schemas/events/service_state.json",
              lambda schema: schema["properties"]["port"].pop("x-export-class"))
    assert reported(check_contract(contract_copy), "schemas/events/service_state.json (buildx.export/1)",
                    "'x-export-class' is a required property")


def test_a_nested_property_without_an_export_class_is_reported(contract_copy):
    edit_json(contract_copy / "schemas/common.json",
              lambda schema: schema["$defs"]["fence"]["properties"]["lease"].pop("x-export-class"))
    assert reported(check_contract(contract_copy), "schemas/common.json (buildx.export/1)", "x-export-class")


def test_an_open_object_is_reported(contract_copy):
    edit_json(contract_copy / "schemas/events/service_state.json",
              lambda schema: schema.pop("additionalProperties"))
    assert reported(check_contract(contract_copy), "schemas/events/service_state.json (buildx.export/1)",
                    "'additionalProperties' is a required property")


def test_a_fenced_command_without_its_fence_is_reported(contract_copy):
    edit_json(contract_copy / "golden/commands/step_start.json", lambda frame: frame.pop("fence"))
    assert reported(check_contract(contract_copy), "golden/commands/step_start.json",
                    "'fence' is a required property")


def test_host_update_with_an_ordinal_is_reported(contract_copy):
    edit_json(contract_copy / "golden/commands/host_update.json", lambda frame: frame.update(ordinal=3))
    assert reported(check_contract(contract_copy), "golden/commands/host_update.json", "[not]")


def test_an_event_on_the_wrong_stream_is_reported(contract_copy):
    edit_json(contract_copy / "golden/events/machine_readiness.json", lambda frame: frame.update(stream="telemetry"))
    assert reported(check_contract(contract_copy), "golden/events/machine_readiness.json", "'machine' was expected")


def test_a_fence_of_another_execution_is_reported(contract_copy):
    other = "00000009-0000-4000-8000-000000000009"
    edit_json(contract_copy / "golden/events/provider_call.json",
              lambda frame: frame["events"][0]["fence"].update(execution_id=other))
    assert reported(check_contract(contract_copy), "golden/events/provider_call.json",
                    "the fence names another execution than the stream")


# The schemas themselves carry the fence, ordinal, scope and stream rules (03 Part C §1.2–§1.5).
REGISTRY = registry_for(HOST_ROOT)


def golden(rel: str):
    return load_json(HOST_ROOT / "golden" / rel)


def frame_errors(frame_type: str, instance) -> list[str]:
    uri = (HOST_ROOT / "schemas" / "frames" / f"{frame_type}.json").as_uri()
    return errors(REGISTRY, uri, instance, frame_type)


@pytest.mark.parametrize("signal", ["activity", "log_tail"])
def test_a_fenced_live_signal_without_its_fence_fails_its_schema(signal):
    frame = golden(f"live/{signal}.json")
    frame.pop("fence")
    assert frame_errors("live", frame)


def test_the_resources_signal_with_a_fence_fails_its_schema():
    frame = golden("live/resources.json")
    frame["fence"] = golden("live/activity.json")["fence"]
    assert frame_errors("live", frame)


@pytest.mark.parametrize("field", ["fence", "ordinal"])
def test_step_start_without_its_fence_or_ordinal_fails_its_schema(field):
    frame = golden("commands/step_start.json")
    frame.pop(field)
    assert frame_errors("command", frame)


@pytest.mark.parametrize("field", ["fence", "ordinal"])
def test_host_update_with_a_fence_or_an_ordinal_fails_its_schema(field):
    frame = golden("commands/host_update.json")
    frame[field] = golden("commands/step_start.json")[field]
    assert frame_errors("command", frame)


def test_a_machine_command_in_an_execution_scope_fails_its_schema():
    frame = golden("commands/workspace_add.json")
    frame["scope"] = golden("commands/step_start.json")["scope"]
    assert frame_errors("command", frame)


def test_an_execution_event_without_its_fence_fails_its_schema():
    frame = golden("events/provider_call.json")
    frame["events"][0].pop("fence")
    assert frame_errors("events", frame)


def test_an_execution_event_on_the_machine_stream_fails_its_schema():
    frame = golden("events/step_finished.json")
    frame["stream"] = "machine"
    assert frame_errors("events", frame)


def test_a_machine_event_on_an_execution_stream_fails_its_schema():
    frame = golden("events/machine_readiness.json")
    frame["stream"] = golden("events/step_finished.json")["stream"]
    frame["events"][0]["fence"] = golden("events/step_finished.json")["events"][0]["fence"]
    assert frame_errors("events", frame)


def test_free_text_in_a_telemetry_record_fails_its_schema():
    frame = golden("frames/telemetry.json")
    frame["records"][0]["data"]["note"] = "the user typed this"
    assert frame_errors("telemetry", frame)


def test_check_run_carries_no_report_path():
    frame = golden("commands/check_run.json")
    frame["payload"]["report_path"] = "<appdata>/scratch/report.json"
    assert frame_errors("command", frame)


def test_a_refusal_without_a_reason_code_is_reported(contract_copy):
    edit_json(contract_copy / "golden/frames/command_ack.json", lambda frame: frame.pop("reason_code"))
    assert reported(check_contract(contract_copy), "golden/frames/command_ack.json", "'reason_code'")


def test_a_migration_check_with_both_seed_and_snapshot_is_reported(contract_copy):
    edit_json(contract_copy / "golden/commands/check_run.json",
              lambda frame: frame["payload"].update(snapshot={"sha256": "0" * 64}))
    assert reported(check_contract(contract_copy), "golden/commands/check_run.json")


def test_a_matcher_outside_the_table_is_reported(contract_copy):
    edit_json(contract_copy / MATCHERS,
              lambda table: table["languages"]["python"][0].update(matcher="equal_loose"))
    assert reported(check_contract(contract_copy), MATCHERS, "'equal_loose'")
