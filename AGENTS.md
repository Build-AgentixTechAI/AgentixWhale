# Working on AgentixWhale

AgentixWhale is BuildX's execution engine repository. It holds three things:

- **Codewhale** at upstream commit `4f134c5`, under `crates/` (and the rest of
  the upstream tree). It stays unchanged apart from the five patches listed in
  `engine/PATCHES.md` (added by a later task). Do not edit upstream code for
  any other reason.
- **BuildX's host**, under `host/`. Every host package name starts with
  `buildx-host-`; the binary is `buildx-host` (`host/host-bin/`).
- **The contracts** under `contract/`: `atrium-host/1` (`contract/host/`, with
  its schemas, golden frames and conformance kit) and `launcher-pipe/1`
  (`contract/launcher/`). BuildX vendors `contract/host/` with a digest check.

## Where work happens

- All work lands on `buildx/main`. Upstream's CI workflows are switched off;
  `.github/workflows/buildx-ci.yml` builds the workspace on Windows, Linux and
  macOS with warnings denied.
- Nothing is ever pushed to Codewhale. The `upstream` remote is fetch-only
  (its push URL is `DISABLED`).
- The plans and the task list live in the BuildX repository: `tasks.yaml` and
  `docs/history/plans/buildx-execution-engine/`. Where they and this file
  disagree, the plans win.

## Commits

- One task per commit. Every commit carries a `Task: 02#<n>` trailer and
  changes only the paths that task lists.
- Do not reformat or reorder files outside the task's paths.

## Rust rules

- Warnings are denied (`[lints] workspace = true` in every host crate, and
  `RUSTFLAGS=-Dwarnings` in CI). `cargo clippy --all-targets -- -D warnings`
  is clean.
- No `unwrap`, `expect` or `panic!` on paths that handle runtime input
  (tests may use them).
- No `unsafe` outside the platform layer.
- In `host/`: a file is at most 500 lines, a function at most 80 lines.
- Every error carries a reason code.
- No live model before milestone M8: tests use the scripted provider and the
  simulated orchestrator, never a real API key.

## Checks before you hand work back

```sh
cargo fmt --check -p <package>
cargo clippy -p <package> --all-targets --locked -- -D warnings
cargo test -p <package> --locked
RUSTFLAGS=-Dwarnings cargo build --workspace --locked
```
