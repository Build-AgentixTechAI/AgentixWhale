"""atrium-host/1 1.0 against 03 Part C §1 and the conformance rules of 02#4."""

import json
import shutil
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
                 "command.tombstone", "worktree.refresh_base", "service.snapshot", "service.restore"}
PLAN_EVENTS = {"worktree.prepared", "worktree.checkout_ready", "worktree.removed", "step.started",
               "step.permission_requested", "step.finished", "agent.started", "agent.finished", "provider.call",
               "check.result", "effect.result", "process.survivors", "service.state", "preview.state",
               "knowledge.progress", "knowledge.built", "knowledge.failed", "project.synced", "artifact.published",
               "machine.readiness", "machine.snapshot", "workspace.state", "host.update_state",
               "worktree.refreshed", "service.snapshotted", "service.restored"}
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


# The 29 Dec 2026 amendment of 1.0 (02#33): provider.call, merge_followup, worktree.refresh_base, the resources
# signal and the QA environment. Variant golden frames are `<name>.<variant>.json` beside the message's own.
def event_data(rel: str) -> dict:
    return golden(rel)["events"][0]["data"]


def test_a_variant_golden_frame_that_fails_its_schema_is_reported(contract_copy):
    edit_json(contract_copy / "golden/events/provider_call.cancelled_sent.json",
              lambda frame: frame["events"][0]["data"].pop("sent"))
    assert reported(check_contract(contract_copy), "golden/events/provider_call.cancelled_sent.json",
                    "'sent' is a required property")


def test_a_variant_golden_frame_of_another_message_is_reported(contract_copy):
    shutil.copy(contract_copy / "golden/events/worktree_refreshed.json",
                contract_copy / "golden/events/service_restored.stray.json")
    assert reported(check_contract(contract_copy), "golden/events/service_restored.stray.json",
                    "carries worktree_refreshed, not service_restored")


def test_a_variant_golden_frame_without_a_schema_is_reported(contract_copy):
    write_json(contract_copy / "golden/events/step_paused.stray.json", {"type": "events", "v": "1.0"})
    assert "golden/events/step_paused.stray.json: golden frame with no schema" in check_contract(contract_copy)


def test_the_golden_frames_cover_every_provider_call_outcome_and_both_values_of_sent():
    names = sorted((HOST_ROOT / "golden" / "events").glob("provider_call*.json"))
    data = [load_json(path)["events"][0]["data"] for path in names]
    assert {call["outcome"] for call in data} == {"completed", "failed", "cancelled", "possibly_billed"}
    assert {(call["outcome"], call["sent"]) for call in data} >= {("cancelled", False), ("cancelled", True)}
    assert any("cached_tokens" not in call.get("usage", {}) for call in data)
    assert any("cache_write_tokens" in call.get("usage", {}) for call in data)
    assert any("usage" not in call for call in data)


def test_the_golden_frames_cover_every_qa_case_kind():
    for message in ("commands/check_run", "events/check_result"):
        found = {path.name for path in (HOST_ROOT / "golden" / message.split("/")[0]).glob(
            f"{message.split('/')[1]}.qa_case_*.json")}
        assert found == {f"{message.split('/')[1]}.qa_case_{kind}.json" for kind in ("ui", "api", "cli", "data")}


def test_a_provider_call_without_sent_fails_its_schema():
    frame = golden("events/provider_call.json")
    frame["events"][0]["data"].pop("sent")
    assert frame_errors("events", frame)


@pytest.mark.parametrize("outcome", ["retried", "succeeded", "cancelled_early", ""])
def test_a_provider_call_with_an_outcome_outside_the_four_fails_its_schema(outcome):
    frame = golden("events/provider_call.json")
    frame["events"][0]["data"]["outcome"] = outcome
    assert frame_errors("events", frame)


def test_a_cancel_reason_on_a_call_that_was_not_cancelled_fails_its_schema():
    frame = golden("events/provider_call.json")
    frame["events"][0]["data"]["cancel_reason"] = "person_stopped"
    assert frame_errors("events", frame)


def test_a_provider_call_without_started_at_fails_its_schema():
    frame = golden("events/provider_call.json")
    frame["events"][0]["data"].pop("started_at")
    assert frame_errors("events", frame)


def test_a_token_field_the_provider_did_not_report_may_be_absent_but_not_null():
    frame = golden("events/provider_call.completed_no_cache.json")
    assert frame_errors("events", frame) == []
    frame["events"][0]["data"]["usage"]["cached_tokens"] = None
    assert frame_errors("events", frame)


def test_a_provider_call_on_the_machine_stream_needs_its_fence():
    frame = golden("events/provider_call.machine_stream.json")
    assert frame_errors("events", frame) == []
    frame["events"][0].pop("fence")
    assert frame_errors("events", frame)


def test_a_provider_call_on_the_telemetry_stream_fails_its_schema():
    frame = golden("events/provider_call.machine_stream.json")
    frame["stream"] = "telemetry"
    assert frame_errors("events", frame)


def test_a_conflict_without_the_unmerged_files_fails_its_schema():
    frame = golden("events/worktree_refreshed.conflict.json")
    frame["events"][0]["data"].pop("files")
    assert frame_errors("events", frame)
    frame["events"][0]["data"]["files"] = []
    assert frame_errors("events", frame)


def test_a_refresh_that_updated_without_the_target_commit_fails_its_schema():
    frame = golden("events/worktree_refreshed.json")
    frame["events"][0]["data"].pop("target_commit")
    assert frame_errors("events", frame)


def test_a_refresh_that_failed_with_a_reason_outside_git_error_and_workspace_locked_fails_its_schema():
    frame = golden("events/worktree_refreshed.failed.json")
    frame["events"][0]["data"]["reason_code"] = "expired"
    assert frame_errors("events", frame)


def test_worktree_refresh_base_without_its_fence_fails_its_schema():
    frame = golden("commands/worktree_refresh_base.json")
    frame.pop("fence")
    assert frame_errors("command", frame)


def test_a_generated_secret_that_also_carries_a_value_fails_its_schema():
    frame = golden("commands/service_start.qa_app_qa_environment.json")
    frame["payload"]["spec"]["secrets"]["ADMIN_PASSWORD"] = {"generate": True, "value": "hunter2"}
    assert frame_errors("command", frame)


@pytest.mark.parametrize("entry", [{"generate": False}, {"value": "hunter2"}, 7])
def test_a_secret_that_is_neither_a_string_nor_generate_true_fails_its_schema(entry):
    frame = golden("commands/service_start.qa_app_qa_environment.json")
    frame["payload"]["spec"]["secrets"]["ADMIN_PASSWORD"] = entry
    assert frame_errors("command", frame)


def test_a_mail_sink_with_a_spec_field_fails_its_schema():
    frame = golden("commands/service_start.mail_sink.json")
    frame["payload"]["spec"]["port"] = 1025
    assert frame_errors("command", frame)


def test_an_http_stub_without_its_responses_fails_its_schema():
    frame = golden("commands/service_start.http_stub.json")
    frame["payload"]["spec"].pop("responses")
    assert frame_errors("command", frame)


def test_a_qa_marker_that_is_not_qa_and_eight_characters_fails_its_schema():
    frame = golden("commands/service_start.qa_app_qa_environment.json")
    frame["payload"]["spec"]["marker"] = "qa-123"
    assert frame_errors("command", frame)


def test_a_snapshot_that_was_taken_without_its_digest_fails_its_schema():
    frame = golden("events/service_snapshotted.json")
    frame["events"][0]["data"].pop("digest")
    assert frame_errors("events", frame)


@pytest.mark.parametrize("message", ["service_snapshot", "service_restore"])
def test_a_snapshot_or_restore_command_without_its_snapshot_id_fails_its_schema(message):
    frame = golden(f"commands/{message}.json")
    frame["payload"].pop("snapshot_id")
    assert frame_errors("command", frame)


def test_service_state_names_qa_env_failed_and_no_other_new_code():
    assert frame_errors("events", golden("events/service_state.qa_env_failed.json")) == []
    frame = golden("events/service_state.qa_env_failed.json")
    frame["events"][0]["data"]["reason_code"] = "qa_env_unknown"
    assert frame_errors("events", frame)


@pytest.mark.parametrize("kind", ["ui", "api", "cli", "data"])
def test_a_qa_case_check_without_its_case_or_snapshot_fails_its_schema(kind):
    for field in ("case", "snapshot_id", "services"):
        frame = golden(f"commands/check_run.qa_case_{kind}.json")
        frame["payload"].pop(field)
        assert frame_errors("command", frame), field


def test_a_qa_case_of_a_kind_outside_the_four_fails_its_schema():
    frame = golden("commands/check_run.qa_case_ui.json")
    frame["payload"]["case"]["kind"] = "visual"
    assert frame_errors("command", frame)


def test_the_retired_playwright_journey_check_fails_its_schema():
    frame = golden("commands/check_run.qa_case_ui.json")
    frame["payload"]["kind"] = "playwright_journey"
    assert frame_errors("command", frame)


@pytest.mark.parametrize("field", ["server_errors", "outbound_hosts"])
def test_a_qa_case_result_without_its_server_errors_or_outbound_hosts_fails_its_schema(field):
    frame = golden("events/check_result.qa_case_ui.json")
    frame["events"][0]["data"].pop(field)
    assert frame_errors("events", frame)


def test_a_qa_case_result_without_its_qa_result_artifact_fails_its_schema():
    frame = golden("events/check_result.qa_case_ui.json")
    data = frame["events"][0]["data"]
    data["artifacts"] = [item for item in data["artifacts"] if item["kind"] != "qa_result"]
    assert frame_errors("events", frame)


def test_a_merge_followup_reconcile_without_its_pull_request_fails_its_schema():
    frame = golden("commands/effect_reconcile.merge_followup.json")
    frame["payload"]["natural_key"].pop("pr")
    assert frame_errors("command", frame)


def test_a_merge_followup_result_without_checked_through_sha_fails_its_schema():
    frame = golden("events/effect_result.merge_followup.json")
    frame["events"][0]["data"]["observed"].pop("checked_through_sha")
    assert frame_errors("events", frame)


def test_a_merge_followup_ci_state_outside_the_four_fails_its_schema():
    frame = golden("events/effect_result.merge_followup.json")
    frame["events"][0]["data"]["observed"]["ci_state"] = "unknown"
    assert frame_errors("events", frame)


def test_the_resources_signal_without_executions_fails_its_schema():
    frame = golden("live/resources.json")
    frame["data"].pop("executions")
    assert frame_errors("live", frame)


def test_a_resources_execution_with_a_missing_figure_fails_its_schema():
    frame = golden("live/resources.json")
    assert len(frame["data"]["executions"]) == 2
    frame["data"]["executions"][1].pop("reserved_mb")
    assert frame_errors("live", frame)


@pytest.mark.parametrize("name", ["knowledge_build", "knowledge_build.coordinator_attempt"])
def test_knowledge_build_without_its_fence_fails_its_schema(name):
    frame = golden(f"commands/{name}.json")
    assert frame_errors("command", frame) == []
    frame.pop("fence")
    assert frame_errors("command", frame)


# Cross-review of 02#33 (D-IMP-79): service.state detail, a qa_case that passed carries no server error,
# and a failed refresh names its reason.
def test_a_start_failed_service_names_its_failing_step_in_detail():
    frame = golden("events/service_state.start_failed.json")
    assert frame_errors("events", frame) == []
    data = frame["events"][0]["data"]
    assert (data["state"], data["reason_code"], data["detail"]) == ("failed", "start_failed", "ready_probe")


@pytest.mark.parametrize("detail", ["", 7, None, ["ready_probe"]])
def test_a_service_state_detail_that_is_not_text_fails_its_schema(detail):
    frame = golden("events/service_state.start_failed.json")
    frame["events"][0]["data"]["detail"] = detail
    assert frame_errors("events", frame)


def test_every_qa_case_golden_that_passed_has_no_server_error_and_a_server_error_fails_the_case():
    results = {path.name: load_json(path)["events"][0]["data"]
               for path in (HOST_ROOT / "golden/events").glob("check_result.*.json")}
    qa = {name: data for name, data in results.items() if data["kind"] == "qa_case"}
    assert all(data["server_errors"] == [] for data in qa.values() if data["outcome"] == "passed"), qa
    failing = {name for name, data in qa.items() if data["server_errors"]}
    assert failing == {"check_result.qa_server_error.json"}
    assert all(qa[name]["outcome"] == "failed" for name in failing)


def test_a_refresh_that_failed_without_a_reason_code_fails_its_schema():
    frame = golden("events/worktree_refreshed.failed.json")
    assert frame_errors("events", frame) == []
    frame["events"][0]["data"].pop("reason_code")
    assert frame_errors("events", frame)


@pytest.mark.parametrize("variant", ["", ".unchanged", ".conflict"])
def test_a_refresh_that_did_not_fail_still_needs_no_reason_code(variant):
    frame = golden(f"events/worktree_refreshed{variant}.json")
    assert "reason_code" not in frame["events"][0]["data"]
    assert frame_errors("events", frame) == []


# D-IMP-79 (6): a qa_case whose environment failed during it is a failed check.result with qa_env_failed
# (03 Part C §1.6), told apart from a case the app failed: no server error, the case counted as errored.
def test_a_qa_case_whose_environment_failed_carries_qa_env_failed_and_no_server_error():
    frame = golden("events/check_result.qa_env_failed.json")
    assert frame_errors("events", frame) == []
    data = frame["events"][0]["data"]
    assert (data["kind"], data["outcome"], data["reason_code"]) == ("qa_case", "failed", "qa_env_failed")
    assert data["server_errors"] == [] and data["counts"]["errored"] == 1
    frame["events"][0]["data"]["reason_code"] = "qa_env_unknown"
    assert frame_errors("events", frame)
