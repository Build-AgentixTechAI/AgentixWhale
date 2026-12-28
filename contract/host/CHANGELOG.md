# atrium-host/1 changelog

`atrium-host/1` is the local protocol between a machine's orchestrator daemon (the client) and the BuildX execution host (the server). Its definition is BuildX plan 03 Part C §1; the host side is 02 §3. A minor version is additive, a major version is breaking. Any schema change bumps `VERSION`, adds an entry here and updates both sides' contract tests in the same change set (03 Part C §1.1). BuildX vendors this folder read-only, with a digest check (D-IMP-5), so nothing here refers outside it.

## 1.0 (29 Dec 2026)

First release, with the shared formats this folder holds: `buildx.policy/1` 1.0, `buildx.export/1` 1.0, `buildx.test-facts/1` 1.0, `buildx.migration-result/1` 1.0 and `buildx.negative-control-result/1` 1.0.

**Layout.** JSON Schema draft 2020-12; `golden/` mirrors the schemas, one golden file per schema.

| Path | What |
|---|---|
| `schemas/frames/` | One schema per frame type (03 Part C §1.2, §1.12), including `challenge`, `auth`, `artifact.release` and the `relay.*` frames |
| `schemas/commands/` | One schema per command `payload` (§1.4). `x-scope`, `x-fence` and `x-ordinal` state each command's scope, fence and ordinal |
| `schemas/events/` | One schema per event `data` (§1.5), including `agent.*` and `provider.call`. `x-stream` names its stream |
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
