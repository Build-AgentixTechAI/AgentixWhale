# The Codewhale patch set (02#2)

`crates/` is Codewhale at `4f134c53cc0b5feb6ed6c0f2586fe136c7fa4022` plus exactly these five patches (02 §5.9;
01 §13). Each has the test that proves it; another patch needs a failing verified test and a line here. Every
upgrade re-applies and re-tests all five. `engine/codewhale.lock` lists each patch's files under `crates/`, and
`python tools/build-codewhale/check.py patches` fails on a file under `crates/` that differs from the pin
without an applied patch listing it, on a listed file that does not differ, and on a stale `patch_digest`.

| # | Patch | Status |
|---|---|---|
| 1 | Execution policy from configuration, failing closed | applied (not compiled locally; CI) |
| 2 | Telemetry off by default, writing nothing | applied |
| 3 | Spill and home paths | applied (not compiled locally; CI) |
| 4 | `retry_after_ms` in `ErrorEnvelope` | applied |
| 5 | No console windows | applied (compiled on Windows by CI only) |

What "compiled" means here: the crates named as compiled were built and their tests run on macOS (Rust 1.100.0,
`--locked --offline`). Everything else, including every change inside `crates/engine`, has **not been compiled
yet**; CI must build and test it before any of it is called verified.

## Patch 1: execution policy from configuration, failing closed

**Plan (02 §5.9):** the shell tool takes its rules from the engine configuration; missing or unparseable rules
deny every shell call; `ConfigStore::load` parse errors are surfaced, not hidden. Test: rules absent, every shell
call denied; rules corrupt, denied; canary denied; a planted `~/.deepseek/execpolicy.toml` `allow` rule has no
effect.

**What the pin does (audit of 1 Jan 2027, file:line at `4f134c5`):**
- The only rules check is in `BashTool::execute` (`crates/engine/src/tools/shell.rs:7588-7611`). It covers every
  shell call, its aliases and the background, persist and tty modes.
- It **fails open**: a missing or unreadable file means no rules (`shell.rs:4932-4939`), and the whole check is
  skipped when `Feature::ExecPolicy` is off (default on, `crates/runtime/src/features.rs:234-238`).
- Not covered by it at all: `terminal_run` / `terminal_send` (`crates/engine/src/tools/terminal_session.rs:1590`,
  `:1644`) and the tasks `gate_run` (`crates/engine/src/tools/tasks.rs:575-600`). These run model-supplied commands.
  Patch 1 as planned is the shell tool only; the worker must not register these tools (§5.8 and the role
  profiles), which is the worker's (02#12) and technical check 1's to verify. Recorded here, not patched.
- `ConfigStore::load` already returns parse errors (`crates/config/src/config_store.rs:256-306`); its callers drop
  them (`crates/tui/src/lib.rs:2845`, `crates/telemetry/src/decision.rs:382`, `:416`). The library path does not
  call it (`spawn_headless_engine`, `crates/engine/src/core/engine.rs:12500`).

**Design (to write, one writer, before patch 3 in the same file), as corrected by the independent security
review of 1 Jan 2027:**
- The rules travel in memory on `RuntimeToolServices` (`crates/engine/src/tools/spec.rs:102-135`), which
  `EngineConfig.runtime_services` carries into every tool context, and which in-process children inherit
  (`child_host.rs:98`, `rlm_host.rs:422`). A context built elsewhere from `Default` (the runtime-thread
  manager at `crates/engine/src/runtime_threads/manager.rs:18565`, which native fleet turns reach) carries
  the upstream `File` mode, not the host's rules; the process latch below closes that. `EngineConfig` gains
  no field.
- **Only `RuleDecision::Allow` runs a command.** At the pin the shell tool stops only on `Deny`
  (`shell.rs:7599`) and runs on `AskUser` (`:8308-8319`), and `evaluate` returns `AskUser` for an unmatched command
  and for syntax that is not prefix-eligible (`toml_rules.rs:105`, `:122`), so empty rules or allow-only rules
  would be fail-open. No rules carried, rules that failed to parse, `Deny` and `AskUser` all deny, whatever the
  approval mode (`auto_approve` and Bypass decide approval only).
- The check no longer depends on `Feature::ExecPolicy`.
- `ExecPolicyConfig` and `RuleSet` reject unknown keys (`deny_unknown_fields`), so a misspelt `deny` fails to
  parse, which denies (`crates/execpolicy/src/toml_rules.rs:32-44` joins the patch's files).
- Tests: no rules, empty rules, an unmatched command under allow rules, corrupt rules, a misspelt key, the
  feature switch off, `auto_approve` on: all denied; a planted `~/.deepseek/execpolicy.toml` and
  `~/.codewhale/execpolicy.toml` `allow` have no effect; a matching allow rule runs the command.

**As written (1 Jan 2027):** `ExecPolicySource` on `RuntimeToolServices` (`crates/engine/src/tools/spec.rs`) has
two modes. `Required(Option<Arc<ExecPolicyConfig>>)` is what the worker's builder sets: only `Allow` runs a
command; `None`, `Deny` and `AskUser` return an `execpolicy` refusal before anything is spawned, with no
dependence on `Feature::ExecPolicy`, `auto_approve` or the approval mode (`crates/engine/src/tools/shell.rs`, the
check before the upstream file path). `File`, the default, keeps upstream's behaviour for the upstream CLI and its
tests: making "no rules" deny in that mode would deny every upstream shell test and the `buildx-engine` exec and
ACP paths, which the host drives with their own rules (§5.10). **Process latch (from the security review of the written code, HIGH H1):** `require_host_exec_policy()`
(`crates/engine/src/tools/spec.rs`) is called once by the host's worker at start and cannot be undone; from then
on a shell call whose context is in `File` mode is refused as if `Required(None)`, whatever built the context,
so a runtime-thread or fleet context rebuilt from `Default` cannot run commands without the host's rules. Test:
`crates/engine/tests/host_exec_policy_latch.rs`, its own test binary because the latch is process-wide (before the
latch a `File` context runs a command; after it the same context and a freshly rebuilt one are refused and the
command leaves no trace). **The worker (02#12) must call it before building its first engine.**
**Follow-up (medium in that review):** the shell tool's `interact` action and run-mode `stdin` pass input the
rules never see; if rules allow `bash`, `sh` or `python`, that input is unchecked. The worker's role profiles
must not allow interactive or stdin shells, or a later change refuses them in `Required` mode.
**Design choice for ratification (HIGH H2 in that review):** in the plain `File` mode (the fork's CLI with no
engine home), patch 3 no longer reads `~/.deepseek/execpolicy.toml`, so a person's own deny rules there stop
applying. BuildX never runs that mode: the worker sets `Required` and the latch, and `buildx-engine` exec and
ACP runs get `CODEWHALE_HOME` and the host's rules from the host (§5.10). Reading the person's home would break
patch 3's rule, so the implementer chose "never the person's home"; the owner ratifies or reverses it.
**This mode split is a design choice of the
implementer, recorded here for the security review of the written code (D-IMP-86):** the fail-closed guarantee
holds where the builder sets `Required`, and the `File` path stays upstream's (its file moves under the engine
home with patch 3). `ExecPolicyConfig` and `RuleSet` reject unknown keys (`crates/execpolicy/src/toml_rules.rs`),
so a misspelt `deny` fails to parse. Tests (`crates/engine/src/tools/shell/tests/execpolicy_required.rs`): no rules,
empty rules, an unmatched command under allow rules and a deny rule are refused and the command does not run;
the feature switch off with `auto_approve` on is still refused; a matching allow runs; a misspelt key fails to
parse. `codewhale-execpolicy` 311 passed here; the engine tests run in CI only.

**Outside this patch, for the worker (02#12) and technical check 1 (HIGH in the review):** the tools that run
model-supplied commands without the shell tool's rules are not only `terminal_run`/`terminal_send` and `gate_run`
but also `start_mcp_server` (`crates/engine/src/tools/runtime_mcp.rs:222`), `start_registry_mcp_server`
(`mcp_registry.rs:1064`), `run_verifiers` (`verifier.rs:379`), the workflow tool and the cargo runner
(`test_runner.rs:348`). "Do not register these" is a denylist; the boundary must be an **allowlist** of tools in
the worker's builder and a test that fails on any registered tool with `ToolCapability::ExecutesCode` other than
the shell tool. Dispatch resolves only registered tools (`tool_preparation.rs:170`), so a model cannot re-enable
one through tool search. The shell tool's `interact` (`shell.rs:8696`) writes stdin to a running shell without
evaluating it: the worker's profiles must not allow `tty`/interactive shells.

## Patch 2: telemetry off by default, writing nothing

**Applied** (commit `138d0136a`). At the pin, unset telemetry was **on** and an unset endpoint resolved to
`https://telemetry.codewhale.net/v1/telemetry`.
- `crates/config/src/telemetry.rs`: unset consent means off (`telemetry_consent_from_env`).
- `crates/config/src/config_resolve.rs`: an unset endpoint resolves to no destination. This file is not in the
  plan's list (§5.9 names `telemetry.rs:18` and `config_toml.rs:44-48`); it is where the default is decided.
- `crates/config/src/config_toml.rs`: the field's documentation.
- `crates/config/src/tests.rs`: the five upstream tests that pinned "on by default" and the shipped endpoint now
  pin off and no destination.
- `DEFAULT_TELEMETRY_ENDPOINT` stays as a named constant (the telemetry crate's tests use it); nothing resolves
  to it.

Compiled and tested: `codewhale-config` 897 + 9 + 1 passed, `codewhale-telemetry` 81 passed.

**Not finished (independent review of 1 Jan 2027): upstream tests outside `crates/config` still assume "on by
default" and will fail in CI until they are updated in this patch** (their crates are too large to compile here):
- `crates/cli/tests/telemetry_kill_switch_dispatch.rs:173` (`missing_preference_defaults_on_without_inventing_acceptance`),
  `:23` (`env_off_beats_cli_on_end_to_end`: `--telemetry true` alone no longer turns it on,
  `crates/config/src/config_resolve.rs:1126`), `:47` (`short_cli_exit_persists_without_network_delivery`);
- `crates/tui/tests/integration/telemetry_contract.rs:534`, `:382`, and probably `:398`;
- `crates/tui/src/lib.rs:18732` (`doctor_reports_resolved_telemetry_with_its_source`, asserts `on (default)`).
The user-facing text now says off by default: `crates/cli/src/lib.rs` (the `--telemetry` help, the `config
telemetry` help, its help test, and the `doctor` status, which reads "Off (default)" when nothing was said) and
`crates/telemetry/src/notice.rs` (the notice and the startup disclosure, with the notice test in
`crates/telemetry/src/tests.rs`); `codewhale-telemetry` 81 passed after it, `crates/cli` is not compiled here.

**Adjusted, not compiled yet (1 Jan 2027):** `crates/cli/tests/telemetry_kill_switch_dispatch.rs`,
`crates/tui/tests/integration/telemetry_contract.rs`, `crates/tui/src/lib.rs` and
`crates/engine/src/telemetry_notice.rs`: tests that needed telemetry on now opt in (`telemetry = true` in their
fixture config, and the shipped endpoint where a test needs a real endpoint); tests that asserted the default now
assert off (no dry run, no telemetry folder, "off (default)"); kill-switch assertions are kept against a real
opt-in; the `/settings` display treats unset as off. They run in the consolidated CI run after the rebase
(`crates/cli` and `crates/tui` compile there for the first time). The paragraph below is what they replace.

**Follow-up (D-IMP-127 (1), recorded, not fixed here):** the end-to-end tests above in
`crates/cli/tests/telemetry_kill_switch_dispatch.rs` and `crates/tui/tests/integration/telemetry_contract.rs`, the
doctor test in `crates/tui/src/lib.rs`, and the `/settings` display in `crates/engine/src/telemetry_notice.rs:184`
(`saved_preference_enabled` still treats an unset preference as on; display only, the collection decision is the
patched config's) need a positive opt-in in their fixtures or the new default asserted. They are rewritten when a
CI run compiles `crates/cli` and `crates/tui`; until then a full-workspace `cargo test` fails on them. Still to prove (§5.11 egress test): a scripted session with every telemetry key unset makes
no telemetry connection and leaves no `telemetry/` folder in the engine home.

## Patch 3: spill and home paths

**Plan:** the execution-policy path and the tool-output spill follow the configured home and scratch, never the
person's home. Test: a file-access audit of a scripted session shows nothing read or written under
`%USERPROFILE%\.deepseek` or `~/.codewhale`.

**What the pin does:** `default_execpolicy_path` is `user_home()/.deepseek/execpolicy.toml`
(`crates/engine/src/tools/shell.rs:4924-4926`). The spill root is `user_home()/.codewhale/tool_outputs`, falling
back to `.deepseek` (`crates/engine/src/tools/truncate.rs:87-104`); it ignores `CODEWHALE_HOME`, which
`codewhale_paths::codewhale_home()` honours (`crates/paths/src/lib.rs:135`). Its callers pass no context
(`engine.rs:3328`, `turn_loop.rs:289`, `:382`, `:497`, `codemode.rs:1980`, `subagent/mod.rs:21922`).

**Design (to write), as corrected by the security review:** `codewhale_home()` falls back to
`user_home()/.codewhale` when `CODEWHALE_HOME` is unset (`crates/paths/src/lib.rs:135-141`), so it cannot be the
patch's root. The execution-policy file and the spill root use the **explicit** engine home only (the variable
or the builder's path); when none is set, output is not spilled (it is truncated in memory), and the shell has
no file rules: refused in `Required` mode or once the host latch is set (patch 1), upstream's behaviour in the
plain `File` mode. Tests: with `CODEWHALE_HOME` unset, nothing is read or written under the user home
(planted `~/.deepseek/execpolicy.toml` and `~/.codewhale/execpolicy.toml`); with it set, the spill and the policy
read land under it only. The process-wide variable is one home per worker process, which is the worker's design
(one worker per session).

**As written (1 Jan 2027):** `spillover_root` (`crates/engine/src/tools/truncate.rs`) is
`codewhale_home_override()/tool_outputs`, with no fallback to `~/.codewhale` or `~/.deepseek`: without an explicit
engine home, spillover is unavailable, which its callers already handle. `default_execpolicy_path`
(`crates/engine/src/tools/shell.rs`) is `codewhale_home_override()/execpolicy.toml`; without an engine home the
upstream `File` mode has no file rules (as a missing file did), and an invalid `CODEWHALE_HOME` is an error, which
denies the call. Tests: `crates/engine/src/tools/truncate/home_paths_tests.rs` and the last test of
`crates/engine/src/tools/shell/tests/execpolicy_required.rs` plant `tool_outputs` and an allow-all
`execpolicy.toml` under a temporary person's `~/.codewhale` and `~/.deepseek` and assert that neither is used,
with `CODEWHALE_HOME` unset and set. The file-access audit of a scripted session is the §5.11 test, not run here.

**Outside this patch (HIGH in the review), for the worker's builder (02#12) and technical checks 6 and 13:**
reads that go to `user_home()` directly, whatever `CODEWHALE_HOME` says: the global instruction files, including
`~/.claude/CLAUDE.md` (`crates/engine/src/project_context.rs:226`, `:236`, `:2311`), the MCP import of
`~/.claude.json` (`crates/engine/src/mcp/external_import.rs:580`), auto-review context (`auto_review.rs:764`,
`:860`), the log fallback (`runtime_log.rs:242`) and the plugin tools fallback (`engine.rs:11823`). §5.8 already
says the builder loads no instruction file; whether the library path reaches each site is unverified.

## Patch 4: `retry_after_ms` in `ErrorEnvelope`

**Applied** (commit `758fa69b0`).
- `crates/error-taxonomy/src/lib.rs`: `retry_after_ms: Option<u64>` (absent unless set; older envelopes still
  parse) and `with_retry_after` (saturating).
- `crates/engine/src/llm_error_envelope.rs`: `LlmError::RateLimited` and `LlmError::QuotaWindow` carry their parsed
  `Retry-After`. Tests: a `429` with `Retry-After: 37` gives `retry_after_ms = 37000` and serialises it; a quota
  window keeps its delay; no header, or another error, gives none (absent in JSON).
- `crates/engine/src/core/protocol_parity.rs`: one test literal gains the field (not in the plan's list).

Compiled and tested: `codewhale-error-taxonomy` 30 passed. The engine-side tests are **not compiled yet**. The
worker's result carrying it is the worker's (02#12).

## Patch 5: no console windows

**Plan:** every process Codewhale spawns on Windows is created with `CREATE_NO_WINDOW`. Test: on Windows, a
scripted turn that runs a shell command and starts an MCP server opens no console window.

**Audit of the pin** (crates the engine library links; non-test spawns; grep plus traced wrappers, 1 Jan 2027):
29 sites already suppressed (`codewhale_util::utils::suppress_console_window` /
`suppress_tokio_console_window`, or `creation_flags(... CREATE_NO_WINDOW)`), 23 non-Windows only, **23 to
patch**:
- `crates/runtime/src/process_tree.rs` `contained_run_with_limits` (`:539-557`) spawns without the flag on
  Windows, so every `contained_output*` caller is unsuppressed unless it built the command with the helper
  (e.g. `crates/engine/src/fleet/agents.rs:726`). Fixing the wrapper covers them.
- `crates/engine/src/operate.rs:848`, `:953`; `crates/engine/src/voice.rs:87`, `:163`, `:482`, `:1312`, `:1384`;
  `crates/engine/src/tools/resource_admission.rs:443`; `crates/engine/src/hooks/worktree_setup.rs:160`;
  `crates/engine/src/fleet/host.rs:282`; `crates/engine/src/external_agents/cli_agent.rs:669`;
  `crates/lane/src/runtime.rs:478`, `:563`, `:569`, `:1051`; `crates/memory/src/workspace.rs:33`;
  `crates/runtime/src/native_memory.rs:69`, `:80`; `crates/sandbox/src/shell_dispatcher.rs:380`;
  `crates/runtime/src/browser.rs:74`, `:129`, `:177`.
- The helpers set `creation_flags(CREATE_NO_WINDOW)` and overwrite earlier flags; no site above sets other
  flags today. The patch must OR with any it adds.
- **Condition from the security review (HIGH):** `contained_run_with_limits` spawns without `CREATE_SUSPENDED`
  and attaches the Job after the child runs, so a child can start grandchildren outside the Job. The patch uses
  `configure_contained_command` there (suspended plus no window, resumed once the Job is attached) and sets
  them last. As written it sets `CREATE_SUSPENDED | CREATE_NO_WINDOW` and overwrites earlier flags, like the
  helpers (`crates/util/src/utils.rs:93`); today no contained caller sets a flag other than `CREATE_NO_WINDOW`,
  so nothing is lost (second security review, 1 Jan 2027). **Follow-up:** read and OR the flags if a caller
  ever needs one; a helper applied after `process_tree.rs:386` would drop `CREATE_SUSPENDED`. No site sets `CREATE_BREAKAWAY_FROM_JOB`,
  `DETACHED_PROCESS` or a new console. A grep of `Command::new` cannot see spawns inside dependencies.
- PTY spawns (`shell.rs:3572`, `terminal_session.rs:426`, through `ExecEnv::spawn_pty`,
  `crates/sandbox/src/lib.rs:547-581`) use portable_pty's ConPTY on Windows, which has no `creation_flags`; that a
  ConPTY child opens no window is **unverified** and is part of the Windows test.

**As written (1 Jan 2027):** `contained_run_with_limits` uses `configure_contained_command` (suspended plus no
window) and resumes the child only after the Job is attached, as `spawn_contained_tokio` does; `fleet/agents.rs`
is covered through it. The 21 other sites set `CREATE_NO_WINDOW` on the same Command before it runs: through
`codewhale_util::utils::suppress_console_window` / `suppress_tokio_console_window` in `engine` and `runtime`
(which already depend on `codewhale-util`), inline under `#[cfg(windows)]` in `lane`, `memory` and `sandbox` (no
new dependency). None of them set other creation flags, so nothing is overwritten; each carries a
`BuildX patch 5` comment. All of it is `cfg(windows)`: the Linux job cannot compile it, the Windows job of
`buildx-codewhale-patches.yml` checks it, and the plan's window-enumeration test (a scripted turn opens no
console window) is not written yet; the ConPTY path is still unverified.
Files: `crates/engine/src/external_agents/cli_agent.rs`, `crates/engine/src/fleet/host.rs`, `crates/engine/src/hooks/worktree_setup.rs`, `crates/engine/src/operate.rs`, `crates/engine/src/tools/resource_admission.rs`, `crates/engine/src/voice.rs`, `crates/lane/src/runtime.rs`, `crates/memory/src/workspace.rs`, `crates/runtime/src/browser.rs`, `crates/runtime/src/native_memory.rs`, `crates/runtime/src/process_tree.rs`, `crates/sandbox/src/shell_dispatcher.rs`.

## Follow-ups (D-IMP-127: below HIGH, recorded, not fixed in this task)

- The worker (02#12) must call `require_host_exec_policy()` before building its first engine; nothing in the
  repository calls it yet, and the worker's tests must prove it is called.
- The shell tool's `interact` action and run-mode `stdin` pass input the rules never see; the worker's profiles
  must not allow them, or a later change refuses them in `Required` mode.
- The patch 1 latch and `Required` tests now run on Windows too (marker command per shell); first Windows result pending.
- Patch 5 is compiled on Windows only by `cargo check`; suspend, attach and resume have not run on Windows, and the
  window-enumeration test of the plan is not written.
- `CODEWHALE_TELEMETRY` and `CODEWHALE_TELEMETRY_ENDPOINT` in the environment still turn telemetry on; the worker
  clears them.
- The `crates/cli` and `crates/tui` end-to-end telemetry tests and the engine `/settings` display (patch 2).

## What the check does not see

`check.py patches` reads the checked revision, not the working tree, and compares blob ids, so a file-mode change
of an already patched file is not a finding. Build inputs outside `crates/` (`Cargo.toml`, `Cargo.lock`,
`rust-toolchain.toml`, `.cargo/`, `vendor/`, `patches/`, a root `build.rs`) must equal the pin unless a
`[[build_input]]` of the lock pins the file's exact blob with a reason; today `Cargo.toml` and `Cargo.lock` carry
02#1's `host/host-bin` member and package.

## Not covered by this task's paths (open drift)

- **The drift test** is `host/host-worker/tests/drift.rs` (02#2's path), but `host/host-worker/` is 02#12's and
  does not exist yet, the copied `EngineConfig` builder is the worker's, and a new workspace member is a change
  to the root `Cargo.toml` (02#1). Until then `tools/build-codewhale/check.py fields` is the upstream half:
  `engine/engine-config.fields` pins the 93 fields of `EngineConfig` at the pin and the check fails on any field
  added, removed or retyped. The builder half (every field has a builder line) waits for 02#12.
- **The two-runner reproducible build:** the comparison job belongs in `.github/workflows/` (02#1's path; 02#2
  has no `adds_to` there).
