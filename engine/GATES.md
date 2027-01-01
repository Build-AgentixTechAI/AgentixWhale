# 02#2: the gates still open, and how each is proved (1 Jan 2027)

02#2 is not done until every gate below has evidence from a CI run of the exact head. Evidence so far: CI
run 53117637970 on `2de539ffc` (Linux: the engine and its tests compile, every applied patch's tests pass;
Windows: `cargo check -p codewhale-engine --all-targets`). Nothing here that needs 02#12's `host-worker` is
counted for 02#2.

## 1. Rebase onto `buildx/main` `100e3b208` (after the 02#33 integration is stable)

Verified as a dry run in a throwaway worktree, not pushed:
- `git rebase --onto origin/buildx/main 2db80c97a` applies all 13 commits. Git drops `e283d2a3a` itself
  ("patch contents already upstream"): `13c2faf99` on `buildx/main` is byte-identical (the plan-gap overlay and
  `ownership.toml`).
- `check.py patches` then fails closed: `Cargo.lock` moved from blob `3c831516d` to
  `2037b0930fb0a3276e375dbd0f5f4d45a601083b` (02#24's tiny_http 0.12.2 in `100e3b208`).
- The one follow-up commit (kept as a patch in the scratch folder) pins `[[build_input]] Cargo.lock` at
  `2037b0930…` with both reasons. No file under `crates/` changes, so `patch_digest` stays. After it:
  `check.py patches` OK, tools/build-codewhale 32 passed, `check_changes.py` OK (14 commits), and the
  `crates/` diff is byte-identical to the candidate's.
- Then one consolidated run of `buildx-codewhale-patches.yml` on the rebased head.

## 2. Windows at run time (patch 5, and patch 1 on Windows)

- **No console window:** the plan's test is a scripted turn that runs a shell command and starts a stdio MCP
  server, with a window enumeration during the turn (`EnumWindows` filtered by the Job's process ids) that finds
  none. It needs the scripted provider (02#3) and a Windows test host: written as an engine integration test
  under `crates/engine/tests/` with `#[cfg(windows)]`, run by a `windows-latest` job. Not written yet; it is the
  02#2 gate for patch 5.
- **ConPTY:** the PTY spawns (`shell.rs:3572`, `terminal_session.rs:426`) cannot take `CREATE_NO_WINDOW`; the
  same enumeration with a `tty: true` shell call proves or disproves that a ConPTY child opens no window.
- **Contained runner:** written (2 Jan 2027), stand-alone: it needs neither the scripted provider (02#3) nor an
  engine turn. `process_tree::windows_tests` in `crates/runtime/src/process_tree.rs` runs the real
  `contained_run` with `ProcessTree::attach_tokio`: a PowerShell child starts a hidden PowerShell grandchild that
  sleeps a finite 40 s. While the child is alive the test opens the grandchild's handle, walks a toolhelp
  snapshot of the child's descendants (a process created before its parent is a reused parent id, not a
  child; a snapshot or creation-time error fails the test), proves the handle is that descendant (same pid and
  creation time), and checks every descendant against the Job's own process list
  (`JobObjectBasicProcessIdList`). The stopped run must end the grandchild within 5 s. No process is ever ended
  by a bare pid: only the proven grandchild, through its handle, and only if it still runs when the test ends;
  an unproven one expires by itself. The process-free rules (time bounds, the walk, the identity proof) are
  tested on their own and pass locally (`rustc --test` of that module, 5 tests). The process test runs only in
  the dispatch-only `windows-job` mode of `buildx-codewhale-patches.yml`; push and PR runs are unchanged. No
  Windows result yet. The no-console-window and ConPTY cases above stay with 02#3.
- **Patch 1 on Windows:** written (1 Jan 2027). The `Required` and latch tests run on every platform with a
  marker command that creates an empty file without redirection: `touch` on Unix, `New-Item -ItemType File`
  under PowerShell and `copy nul` under cmd on Windows (the dispatcher's shell). The `windows-compile` job runs
  them; no Windows result yet.

## 3. The binary acceptance tests (upstream, unchanged)

`crates/tui/tests/cucumber/plugin_e2e_acceptance.rs`: `plugin_module_does_not_break_binary_load` (:366),
`plugin_toml_binary_lifecycle_skill_and_stdio_mcp_acceptance` (:856), `a_continued_session_resumes_again_after_each_turn`
(:1114). All three are `#[cfg(all(unix, feature = "long-running-tests"))]` and no workflow enables that feature
today. They run the `codewhale` binary under a sealed `HOME` (`tests/support/qa_harness/harness.rs:121-136`), which
does not set `CODEWHALE_HOME`: with patch 3 those runs have no spill root and no rules file (File mode), and
none of the three relies on spillover, execpolicy or telemetry (grep). Command, for one dispatch-only job:
`cargo test -p codewhale-tui --locked --features long-running-tests --test cucumber -- plugin_module_does_not_break_binary_load plugin_toml_binary_lifecycle_skill_and_stdio_mcp_acceptance a_continued_session_resumes_again_after_each_turn`
(builds the `codewhale` binary; heavyweight, so only after the base CI and the 02#33 landing are settled).

## 4. Reproducible build (02 §2.2)

Two jobs on two runners of the same image build `buildx-engine` with `--locked --profile dist`,
`SOURCE_DATE_EPOCH` = the commit time of the pinned tree, `--remap-path-prefix=$GITHUB_WORKSPACE=/buildx` and
`CARGO_HOME` remapped, then upload the SHA-256; a third job fails unless both equal and records them in
`engine/codewhale.lock` `[checksums]` through a reviewed commit. Open question for the planner: which binary target
`buildx-engine` is at the pin (the upstream `codewhale` binary of `crates/cli` under another name, or a new
target). Until that is decided, no checksum is recorded and the gate is open.

## 5. Egress (02 §5.11)

One scripted library session, one ACP session and one exec run under `nftables` logging (Linux job) that fails on
any destination other than `127.0.0.1`. It needs the scripted provider (02#3) and the worker's builder (02#12) for
the library session; the exec run of the `codewhale` binary with every telemetry key unset can come first.

**CLI-only part, prepared (not run; no runtime proof yet):** `tools/build-codewhale/egress/` (needs neither 02#3
nor 02#12). `run_exec_egress.sh` for a Linux job that built `target/debug/codewhale` and has `strace`:
- **Enforcement:** it re-executes itself in a fresh unprivileged network namespace (`unshare -rn`, never sudo;
  repository code never runs as root). No flag decides isolation: the inner half proves it, a namespace identity
  different from the caller's, only `lo`, down, and no route, before it brings `lo` up; otherwise it stops. No host firewall or interface is touched; a packet
  to any other address fails with ENETUNREACH and never leaves the runner.
- **Evidence:** `strace -f -q -e trace=connect,sendto,sendmsg,sendmmsg,io_uring_setup` (one `-q`: `-qq` drops the exit records), judged by
  `check_egress.py` with typed findings: `egress` (any destination other than exactly 127.0.0.1, per §5.11; `::1`
  and 127.0.0.2 are findings), `unreadable` (fails closed), `io_uring`, `incomplete` (empty, no exit record, or a process
  killed by a signal; the runner checks the command's own exit status), `no_contact`, `no_chat`.
- **Controls:** a positive control (a client that talks to the loopback model) must pass; the negative control (the
  same client plus a UDP `connect` and `sendto` to TEST-NET `192.0.2.1`, refused by the namespace) must yield
  egress findings to that address **and nothing else**, with real model contact (`--expect-egress-to`).
- **The run:** `codewhale exec` with a cleared environment (no telemetry variable), a temporary home and engine
  home, `DEEPSEEK_BASE_URL` at the stand-in, under a 300 s timeout; it must print the stand-in's reply token (`loopback-7f3a91`, which no prompt contains), with `TMPDIR` inside
  the sandbox, pass the
  checker, and leave no `telemetry`, `dryrun.jsonl` or `buffer.jsonl` anywhere in the sandbox.
- **Cleanup:** only a validated positive PID it started is signalled, and only its own `egress.*` directory removed.
- **Not an nftables audit:** in a namespace with no route, a packet to another address is dropped at the route
  lookup, before any netfilter hook, so nftables logging would see nothing; §5.11's firewall audit stays a later,
  fuller proof. **Residual limits:** a connection made by a path strace does not trace (io_uring fails the check; raw
  syscalls from other interfaces would not be recorded) is still kept in the namespace but not reported.
- Open in the tests: there is no strace record taken from a real run yet (strace is not available here); the first
  CI run provides one, to be kept as a fixture.
- Tests: `tools/build-codewhale/tests/test_egress.py` (26 after the review round, 23 before it: strace's own formats including unfinished and resumed
  records, sendto/sendmsg/sendmmsg, IPv4-mapped, unreadable and io_uring fail closed, incomplete traces, the negative
  control not satisfiable by another failure, the stand-in on loopback, and the runner's early refusals with no
  work directory left and no collateral signal). Against the previous version (`f70dd688e`) 20 of the 23 fail.
- To run it: `workflow_dispatch` of `buildx-codewhale-patches.yml` with `mode=egress`, which runs only the
  `egress` job (it builds the locked `codewhale` CLI, installs `strace` through `scripts/ci/ci-apt-install.sh`,
  and runs the check). Previously planned as a step of the `acceptance` job, with `strace` and
  the namespace tools present on the runner image (the job may install `strace` from the runner's package mirror;
  that is a workflow change for the root to coordinate). Unverified until then: that the runner allows the
  namespace, and that `codewhale exec` accepts this environment and prints the reply to stdout.

## 6. H2: the plain CLI and the person's `~/.deepseek` rules

**Product scope.** BuildX ships the engine only inside the host: the worker sets `ExecPolicySource::Required`
and the process latch, and the host runs `buildx-engine` exec and ACP with an engine home and its own rules
(§5.10). The fork's plain CLI with no engine home is not a BuildX product surface.

**Compatibility.** In that plain mode, patch 3 no longer reads `~/.deepseek/execpolicy.toml`, so a person's own
deny rules there stop applying and, with no engine home, there are no file rules (upstream behaviour for a missing
file). Reading the person's home again would break patch 3's rule and 02 §5.8; denying every shell call in plain
mode would deny upstream's own shell tests and the CLI suite.

**Recommended minimal resolution (for the owner and planner):** keep "never the person's home" as written;
document in the CLI help and `docs/` that the rules file lives at `$CODEWHALE_HOME/execpolicy.toml`; and record
that the plain CLI is not shipped by BuildX, so its compatibility with upstream's `~/.deepseek` location is out of
scope. No code change, no home access, no weakening of `Required` or the latch.

**Regression tests (written 1 Jan 2027, run in CI only):** in
`crates/engine/src/tools/shell/tests/execpolicy_required.rs`, with an allow-all `execpolicy.toml` planted in a
temporary person's `~/.deepseek` and `~/.codewhale`: `the_rules_file_is_read_only_from_the_explicit_engine_home`
(the path never resolves into the person's home), `the_file_mode_never_reads_a_rules_file_from_the_persons_home`
(a deny-all planted there is not applied: the H2 behaviour, stated as a test) and `an_invalid_engine_home_fails_the_file_mode_closed` (a relative
`CODEWHALE_HOME` makes the plain File mode fail the call; the planted file is not used instead).

## 7. CI handoff: one sequence, after the 02#33 base on `buildx/main` is verified

Candidate `buildx/02-2-pinned-build`, local head `ff6020491` (remote `2de539ffc`, CI run 53117637970 green).
Written since the last green run and **not compiled yet**: the cli/tui/engine telemetry test updates
(`8904cabb5`), patch 1's tests on Windows (`a47d9f220`), the H2 regression tests (`8e916feae`, `ff6020491`), and
the dispatch-only `acceptance` job (`e4089cb08`).

1. Fetch and confirm the base: `git rev-parse origin/buildx/main` is the verified 02#33 integration, and
   `13c2faf99` (the overlay) is in it.
2. Rebase: `git rebase --onto origin/buildx/main 2db80c97a`; git drops `e283d2a3a` as already upstream. Then the
   lock follow-up: set `[[build_input]] Cargo.lock` to `git rev-parse origin/buildx/main:Cargo.lock` (it was
   `2037b0930fb0a3276e375dbd0f5f4d45a601083b` at `100e3b208`; recompute if the base moved) and, if
   `Cargo.toml` changed on the base, its blob too; `patch_digest` only if `crates/` changed.
3. Local checks before pushing: `python tools/build-codewhale/check.py patches` and `fields`,
   `python -m pytest -q tools/build-codewhale`, `python tools/ci/task_trailer/check_changes.py --base origin/buildx/main`,
   `generate_ownership.py --check`.
4. Push (with the root's agreement): the push run of `buildx-codewhale-patches.yml` runs `patches` (Linux, every
   applied patch's tests) and `windows-compile` (the engine check plus patch 1 on Windows). No other workflow runs
   on this branch.
5. One `workflow_dispatch` of the same workflow on the same head for `acceptance`: the patch 2 follow-ups in
   cli/tui/engine and the three upstream binary acceptance tests. It is the heavyweight one, so it runs once.
6. Record in the 02#2 tracker row: the exact head, both run ids, each step's result, and what stays open.

**Still open after that sequence, and not counted for 02#2 until done:** the Windows window-enumeration and ConPTY
checks (need 02#3's scripted provider), the egress test (02#3, and 02#12 for the library session), the builder half
of the drift test (02#12), the reproducible two-runner build and `[checksums]` (needs the planner to name the
`buildx-engine` target), and the owner's ratification of H2.

## 8. Rebase rehearsed on the exact 02#24 candidate `dd0d39dbc` (1 Jan 2027, supersedes §1's base)

Base: `buildx/main` `c72bfa7bc` (02#33 integrated, CI green) plus 02#24's `5fddb21c1` and `dd0d39dbc` (syntect and
cucumber vendored under `patches/`, `Cargo.toml` path patches, `Cargo.lock` `8e4906ad34160794d4f6798b481e4b34756a7748`).
Dry run in a throwaway worktree, not pushed:
- `git rebase --onto dd0d39dbc 2db80c97a` stops on `e283d2a3a` (the 02#2 overlay conflicts with 02#24's extended
  overlay); `git rebase --skip` drops it, and `tools/ci/` is then identical to `dd0d39dbc`. 21 commits replay.
- `94968e063` (this branch) lets a `[[build_input]]` pin a vendored directory by its tree id.
- One lock commit pins the base's build inputs: `Cargo.toml` `4de7efea4e7238b061602992543d809f03553ea6`,
  `Cargo.lock` `8e4906ad34160794d4f6798b481e4b34756a7748`, `patches/PATCHES.md`, and the trees of
  `patches/syntect-5.3.0/` and `patches/cucumber-0.23.0/` (saved as a patch in the scratch folder; rehearsed head
  `970be3a9b`). After it: `check.py patches` and `fields` OK, tools/build-codewhale 35 passed,
  `check_changes.py --base dd0d39dbc` OK (22 commits), `generate_ownership.py --check` OK, and the `crates/` diff is
  byte-identical to this candidate's.
- If 02#24 lands as `dd0d39dbc` unchanged: repeat the two commands, apply the saved lock patch, run the §7 checks,
  push, then §7 steps 4 to 6. If it lands changed: recompute every pin with
  `git rev-parse origin/buildx/main:<path>` (directories with a trailing `/` dropped) before committing.
