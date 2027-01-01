# atrium-host/1 changelog

`atrium-host/1` is the local protocol between a machine's orchestrator daemon (the client) and the BuildX execution host (the server). Its definition is BuildX plan 03 Part C §1; the host side is 02 §3. A minor version is additive, a major version is breaking. An additive change keeps `VERSION` and adds an entry here (BuildX D-IMP-79, D-IMP-85); a breaking change bumps it. Either way, both sides' contract tests change in the same change set (03 Part C §1.1). Until Phase 1 closes, 1.0 itself is amended in place (see the 1.0 amendment below). BuildX vendors this folder read-only, with a digest check (D-IMP-5), so nothing here refers outside it.

## 1.0 (29 Dec 2026)

First release, with the shared formats this folder holds: `buildx.policy/1` 1.0, `buildx.export/1` 1.0, `buildx.test-facts/1` 1.0, `buildx.migration-result/1` 1.0 and `buildx.negative-control-result/1` 1.0.

**Layout.** JSON Schema draft 2020-12; `golden/` mirrors the schemas, one golden file per schema.

| Path | What |
|---|---|
| `schemas/frames/` | One schema per frame type (03 Part C §1.2, §1.12), including `challenge`, `auth`, `artifact.release` and the `relay.*` frames |
| `schemas/commands/` | One schema per command `payload` (§1.4). `x-scope`, `x-fence` and `x-ordinal` state each command's scope, fence and ordinal |
| `schemas/events/` | One schema per event `data` (§1.5), including `agent.*` and `provider.call`. `x-stream` names its stream, or lists the streams it may travel on (`provider.call`: the execution's stream or the machine stream) |
| `schemas/live/` | One schema per live signal's `data`: `activity`, `log.tail`, `resources` |
| `schemas/common.json`, `schemas/codes.json` | Shared definitions; the reason codes of §1.6, the protocol errors and the doctor rows of 02 §16 |
| `artifacts/` | `scope-facts`, `test-facts` with `test-facts.matchers.json`, `migration-result`, `negative-control-result`, `authority-audit` |
| `policy.schema.json` | `buildx.policy/1` (02 §6.1) |
| `export/` | `buildx.export/1` (02 §14.2): `field-classes.schema.json`, the rule every schema here meets, and `log-line.schema.json` for log records |
| `golden/` | Golden files. Commands, events and live signals are whole frames, so the kit checks the envelope too |
| `conformance/` | The conformance kit (`kit.py`) and its tests |

**Field classes.** Every property of every schema carries one `x-export-class` (`verbatim`, `path`, `text`, `binary`) and every object is closed, so each event, live signal, telemetry record and artifact schema is its own export allowlist (02 §14.2). A map's values carry a class. An open `data` or `payload` names the field that selects its schema (`x-dispatch`), and the frame validates it by that schema.

**Rules the schemas enforce.** The fence, ordinal, scope and stream rules (03 Part C §1.2–§1.5):
- every command but `host.update` carries an `ordinal`; every execution-scoped command and `knowledge.build` carries a `fence`; the other machine-scoped commands and `host.update` carry none;
- an execution command has scope `execution:<id>`, and a machine command has scope `machine`;
- `activity` and `log.tail` carry the attempt's `fence`, and `resources` carries none;
- each event kind travels only on its own stream (`artifact.published` on the stream that refers to it), and an event on an `execution:` stream carries its `fence` in the envelope, never inside `data`;
- telemetry values are ids, durations and counts only (02 §17): a string value is an id-like token, never free text.

A `command.ack` with `state: refused` carries `reason_code` (05 §7 rule 3). A `check.run` names `base_commit` and `head_commit` for `scope` and `test_integrity`, and the fields of §1.13 for `migration_roundtrip` (exactly one of `seed` and `snapshot`) and `negative_control`. `effect.perform.request` and `natural_key` follow the effect kind (02 §10.1), and `service.start.spec` follows the service kind (02 §11). An `events` batch holds at most 200 events (05 §3).

**Plan conflicts found while writing 1.0** are resolved in the plans (BuildX D-IMP-18, D-IMP-19), and 1.0 follows the corrected text:
- the doctor row is `provider_api` (02 §16);
- `hello` carries `machine_id`;
- `live` has three signals and no `health`;
- `check.run` has no `report_path`: the host alone sets it, and reports it in `check.result.report_path`;
- the fence of an execution-stream event travels in the envelope;
- `scope_mismatch` is a protocol error;
- the reason codes include `idle`, `deadline_exceeded` and `interrupted`.

**Running the kit:**

```
uv run --no-project --python 3.12 --with jsonschema==4.23.0 python conformance/kit.py
uv run --no-project --python 3.12 --with jsonschema==4.23.0 --with pytest==8.3.4 pytest -q -p no:cacheprovider conformance
```

The kit fails on a schema that is not valid 2020-12, a property without `x-export-class`, an open object, a schema without a golden file or a golden file without a schema, a golden file that fails its schema (the fence, ordinal, scope and stream rules included), and an execution-stream event whose fence names another execution, the one rule a schema cannot state.

## 1.0 amendment (29 Dec 2026)

Phase 1 is not closed, so the contract is not frozen: the amendment is made in place and `VERSION` stays `1.0` (BuildX task 02#33; 03 Part C §1.4 to §1.6). A frame that fails an amended schema is refused `contract_invalid`. Every new property carries its `x-export-class`: `verbatim`, except `worktree.refreshed.files[]` (`path`), `check.result.server_errors` (`text`) and the argv lists of the `qa_app` steps (`text`, as the existing `argv`).

**Owner changes OC2 and OC4 (01 §13.7).**
- `provider.call` has outcome `completed`, `failed`, `cancelled` or `possibly_billed`; `sent` and `started_at` are required; `cancel_reason?` (a reason code, only on a `cancelled` call), `agent_id?` and `usage.cache_write_tokens?` are new. Every `usage` token field is optional: one the provider did not report is absent, never 0. The event travels on the execution's stream or, for the knowledge coordinator's own attempt, the machine stream, with its fence in the envelope either way.
- `effect.reconcile` has kind `merge_followup` with `natural_key {host, repo, target, merged_sha, pr}`; `effect.result` answers it with `observed {ci_state, parent_ci_state, reverted_by?, reverted_at?, revert_pr?, checked_through_sha}`.
- `knowledge.build` already requires its fence; a golden frame shows the coordinator's own attempt.

**LR3 (01 §13.8).**
- Command `worktree.refresh_base {worktree_id, target}` and event `worktree.refreshed {worktree_id, outcome: updated | unchanged | conflict | failed, target, target_commit, head_commit, tree, files[]?, reason_code?: git_error | workspace_locked}`; `conflict` requires `files[]`.
- The `resources` signal carries `executions [{execution_id, jobs, sessions, commit_mb, reserved_mb, cpu_pct}]`, required; the `resources` inside `hello` and `machine.snapshot` carry it too.

**D-IMP-28 (01 §13.9).**
- Service kinds `mail_sink` (`spec {}`) and `http_stub` (`spec {responses {sha256}, oidc?}`); the `qa_app` spec gains `before[]`, `seed[]`, `stub_env`, `personas[]` and `marker`, its `secrets` entries may be `{generate: true}` (a value beside `generate` is refused), and the `playwright_mcp` spec gains `persona_id?`.
- Commands `service.snapshot` and `service.restore` and events `service.snapshotted` and `service.restored`.
- `service.state.reason_code` may be `qa_env_failed`; the reason codes also list `apply_now`, which `step.cancel` and `provider.call.cancel_reason` already named in the plans.
- `check.run` kind `qa_case` with `case {case_id, scenario_id, persona_id, kind: ui | api | cli | data, check_ref}` and `snapshot_id`; `check.result` gains `server_errors` and `outbound_hosts[]`, both required for `qa_case`, whose artifacts include a `qa_result` (`buildx.qa-result/1`). The check kind `playwright_journey` is removed.

**From the cross-review of 02#33 (31 Dec 2026, BuildX D-IMP-79).** Still in place, `VERSION` stays `1.0`.
- `service.state` gains `detail?` (`text`): the failing step of a `start_failed`, `ready_probe`, `shared_database` or a run-profile step; golden variant `service_state.start_failed`.
- `check.result.server_errors` stays a list of messages: any one fails the case, and the count is its length.
- The `qa_case_api` golden passes with no server error; the variant `check_result.qa_server_error` shows the same case failed by a `5xx`.
- `worktree.refreshed` with outcome `failed` requires `reason_code`.
- `x-stream` may be a list of streams (`provider.call`, as in OC2 above); the `events` frame schema admits the event on each stream it lists.
- The opening paragraph states the version rule of D-IMP-79 and D-IMP-85: an additive change keeps `VERSION` and gets an entry here.
- Golden variant `check_result.qa_env_failed`: a `qa_case` whose environment failed during it, `failed` with `reason_code: qa_env_failed`, no server error and the case counted as errored (03 Part C §1.6).

**Conformance.** Besides its own golden frame, a message may have variants, `golden/<category>/<name>.<variant>.json`, one per case its schema tells apart (the outcomes of `provider.call`, the four results of `worktree.refresh_base`, each `qa_case` kind). The kit validates each against the same schema and refuses a variant that carries another message or has none.
