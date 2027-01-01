# Host decides check (02#28)

Rule R2 of atrium-host/1 1.0 (`contract/host/`): **the host executes, never decides.** The orchestrator sends
commands; the host runs them and answers with events and results. This check fails a merge request when host
code builds a command itself, naming the file and line and the type.

## What it checks

- **Host crates** are the workspace members whose manifest is under `host/` (from
  `cargo metadata --format-version 1 --no-deps --locked`; no build).
- **Command types** are read at run time from `contract/host/schemas/commands/*.json`: the Rust type is the
  schema `title` (`StepStart`), the wire name comes from the description, `Command step.start: ...`. A contract
  amendment that adds a command (02#33) needs no edit here. The command frame's `type` constant
  (`frames/command.json`, `"command"`) counts too.
- **Construction is flagged, mentions are not.** Flagged in a host crate's `src/` and `build.rs`:
  `StepStart { .. }` in expression position (also inside `Command::StepStart(..)`, `vec![..]` or a tuple),
  an associated fn that builds one (`StepStart::new*`, `::with_*`, `::from*`, `::try_from`, `::builder`,
  `::default`, also as `<StepStart>::default()` or `<StepStart as From<_>>::from`), the same through a
  `use .. as` or `type` alias, and a message built with a wire name as its type: `json!({"type": "step.start"})`,
  `"kind": "check.run"`, `.insert("type", "step.start")`, JSON text inside one string literal, or a `type` /
  `kind` field of a struct literal (`CommandFrame { kind: "step.start".into() }`). The command frame's own type,
  `"command"` (the `type` constant of `frames/command.json`), counts as a wire name too, so
  `json!({"type": "command", ..})` is flagged as building a command frame. A timer that
  builds a `CheckRun` is caught by the same rules. Matching (`Command::StepStart(s) =>`, `StepStart { id, .. } =>`,
  `if let`), parameters and return types, decoding (`from_str::<StepStart>`), imports, the wire name in a
  comment, a log string or a `== "step.start"` comparison, and building event and result types are fine.
- **Dependencies (D-IMP-71):** a host crate may not depend on an orchestrator package (any crate under
  `testing/simulated-orchestrator/` or whose name contains `orchestrator`) as a normal or build dependency,
  directly or through other workspace crates. A dev-dependency is allowed.

Output is one line per finding, then exit 1:

    host/host-x/src/plan.rs:5: constructs command type StepStart (step.start); the host executes, never decides (R2, 02#28)
    host/host-x/Cargo.toml: host crate buildx-host-x depends on orchestrator package simulated-orchestrator (normal) (R2, 02#28)

Clean: `host decides check: OK (<n> crates, <m> files, <k> command types)`, exit 0. A usage, contract or
metadata read error exits 2.

## Limits of the heuristic

It reads Rust as text (`tools/ci/quality/rust_text.py`, comments and string contents blanked), not as types.

- Telling a struct-literal pattern from an expression goes by the neighbours of the braces (see
  `hd_construct.py`). A pattern in an unusual place (a macro other than `matches!`, a nested pattern whose
  `=>` is not reached through `)`, `]` or a tuple's rest) can be flagged; a literal right before `=`, `|`, `:`,
  `if` or `in` is taken for a pattern, and one right after `if` / `while` / `match` at the same bracket depth
  for a condition (Rust allows no struct literal there). A tuple pattern of strings such as
  `("kind", "check.run") =>` is flagged as a JSON pair.
- Any `"key", "wire"` string pair (key `type`, `kind`, `command`, `cmd`, `op`, `method`, `message_type` or
  `msg_type`) is flagged, also when passed to a helper such as `require(v, "kind", "step.start")` that only
  checks a field. This fails closed on purpose: the host decodes commands through serde, not by hand.
- `StepStart::from_str(..)` and other `from*` associated fns are flagged even when they decode; use
  `serde_json::from_str::<StepStart>(..)`.
- Hand-written decoding that builds the literal (`Ok(StepStart { step_id: v.get(..)? })`) is flagged: decode
  through serde (`from_str::<StepStart>`).
- Not seen: a value built by inference (`let s: StepStart = Default::default()`, `.into()`, `serde_json::from_value`
  of a `json!` without a type key), `Self { .. }` inside an `impl StepStart`, a wire name held in a `const` or
  built with `format!`, code produced by macros or build scripts, and transitive dependencies through
  registry crates (only workspace path dependencies are followed).
- `tests/`, `benches/`, `examples/` and inline `#[cfg(test)] mod name { .. }` blocks are not scanned: tests may
  play the orchestrator, as D-IMP-71 allows a dev-dependency to. A file module (`#[cfg(test)] mod x;`),
  `#[cfg(all(test, ..))]` and `#[cfg(test)]` on a fn or impl are still scanned.
- A host-local type that shares a contract title is treated as the command type.
- A timer that starts a check through a function call, without building a `CheckRun`, is not seen statically;
  only the idle integration test below catches it.

## Run it

    python -m pip install --require-hashes -r tools/ci/conformance/host_decides/requirements.txt
    python -m pytest -q tools/ci/conformance/host_decides
    python tools/ci/conformance/host_decides/check_host_decides.py [--root <repo>] [--metadata <file>] [--contract <dir>]

`--contract` takes the contract folder (`contract/host`) or its `schemas/commands` folder. CI runs it on every
push and merge request to `buildx/main` (`.github/workflows/buildx-host-decides.yml`).

## Pending

The integration half of 02#28 (level 4): a simulated orchestrator sends nothing for 10 minutes and the host
starts no step, check, effect or service. It needs the simulated orchestrator (02#3) and the host daemon (02#6),
which do not exist yet; it is not built and not faked here.
