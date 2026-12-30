# Codewhale-in-job check (02#29)

Rule R5: **Codewhale runs only inside a host worker, under policy.** This is the static (contract) half: it
fails a merge request when a host crate other than `host/host-worker/` links the engine, or when code outside
`host/host-session/` starts the engine binary, naming the crate or the file and line.

## What it checks

- **Link rule.** Host crates are the workspace members whose manifest is under `host/` (read from
  `cargo metadata --format-version 1 --no-deps --locked`, `--offline` first; no build). Crates are told apart
  by manifest path, not by name. Only `host/host-worker/` (that exact folder) may depend on `codewhale-engine`
  (`crates/engine`; a dependency matches by package name or by a path resolving there). Any other host crate
  fails when it has a normal, build **or dev** dependency on the engine, or on a non-host workspace crate that
  links it through normal or build edges (an upstream wrapper such as `codewhale-tui` or `codewhale-cli`).
  Tests outside host-worker use the scripted provider, not the engine. Reaching the engine through host-worker
  (`buildx-host` -> host-worker -> engine, 02 §2.2) is the intended shape and passes; the walk stops at host
  crates, so host-x -> host-y -> engine is reported on host-y. Upstream crates may depend on the engine freely.
- **Spawn rule.** Every `.rs` file under `host/` except `host/host-session/`, tests, benches and examples
  included (only `target/` is skipped), may not start `buildx-engine` / `buildx-engine.exe` or the upstream CLI
  binary `codewhale` (`crates/cli` `[[bin]] name`). A literal is a program when it is the argument of
  `Command::new(..)` (std, tokio or an alias from `use .. Command as X` or `type X = ..Command`), also through
  `Path::new`, `PathBuf::from`, `OsStr::new`, `OsString::from`, `String::from` or `format!`; the argument of
  `.join(..)` or `.with_file_name(..)`; or bound by `const` / `static` / `let` with a program name
  (`buildx-engine[.exe]`, alone or at the end of a path). A bound `codewhale` is flagged only where the name is
  then used as a program, since `"codewhale"` is also the product name. Everywhere else in the repository (not
  `target/`, not this check's own fixtures) a `buildx-engine` literal given to `Command::new` or `.join` fails.
- **Not flagged:** the names in comments, doc comments, `#[doc = ".."]`, log and format strings, comparisons
  (`== "buildx-engine.exe"`) and arguments of `.arg(..)`.

Output is one line per finding, then exit 1:

    host/host-bin/Cargo.toml: host crate buildx-host-bin links codewhale-engine (normal); only host/host-worker/ may (R5, 02#29)
    host/host-y/Cargo.toml: host crate buildx-host-y links codewhale-engine (normal via codewhale-tui); only host/host-worker/ may (R5, 02#29)
    host/host-worker/src/engine.rs:7: spawns buildx-engine outside host/host-session/ (R5, 02#29)

Clean: `codewhale-in-job check: OK (<n> host crates, <m> files)`, exit 0 (`<m>` counts the files scanned).
A usage error or a cargo metadata error exits 2.

## Limits

- Text, not types: Rust is read with `tools/ci/quality/rust_text.py` (used read-only). A program name built
  from pieces (`concat!`, `format!("{}-engine", ..)`, a name read from config or an environment variable),
  code produced by macros or build scripts, and a shell started with the engine as an `.arg(..)`
  (`Command::new("sh").arg("buildx-engine")`) are not seen.
- The name is also missed when it comes from a function's return value (`Command::new(engine_name())`), an
  `if`/`match` expression (`.join(if cfg!(windows) { "buildx-engine.exe" } else { .. })`), a struct field
  used later (`Spec { program: "codewhale" }`), or a `const` defined in another file. The level 4 process
  monitor is what catches these at run time.
- Bindings are matched by name across the whole file, with no scopes; a `.join("buildx-engine")` that builds
  a folder of that name is flagged (fail closed).
- Outside `host/` only `buildx-engine` literals in `Command::new` / `.join` count; upstream code may start
  `codewhale`.
- `--no-deps` metadata: only workspace path dependencies are followed. A registry or git crate that wraps the
  engine is invisible (none exists; the engine is not published).
- `host/host-worker` and `host/host-session` are exact folders: `host/host-worker-x` gets no exemption.

## Run it

    python -m pip install --require-hashes -r tools/ci/conformance/codewhale_in_job/requirements.txt
    python -m pytest -q tools/ci/conformance/codewhale_in_job
    python tools/ci/conformance/codewhale_in_job/check_codewhale_in_job.py [--root <repo>] [--metadata <file>]

CI runs it on every push and merge request to `buildx/main` (`.github/workflows/buildx-codewhale-in-job.yml`).
The test fixtures (`tests/fixtures/`) are plain trees with canned metadata, never workspace members.

## Pending (level 4)

The integration half of 02#29 is not built and not faked here. During every integration and end-to-end run a
process monitor (ETW process-start on Windows, a 250 ms process walk on Unix) is to assert that no `codewhale`
or `buildx-host worker` process exists outside a host Job (`IsProcessInJob` against the session or observer
Job), and that each worker's policy canary ran before its first model call, failing the run with the process
and its parent. It needs the Job objects, the worker and the policy canary of 02#8, 02#12 and 02#13, which do
not exist yet.
