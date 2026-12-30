# Effects-only check (02#31, rule R6)

Every external side effect goes through the effects ledger (atrium-host/1 `effect.perform` and
`effect.reconcile`). On the host, only the effect executor, `host/host-effects/` (D-IMP-71), may call the
code host. This check fails a merge request that calls it from anywhere else.

## What it does

It scans every `.rs` file and every `Cargo.toml` under `host/`, except `host/host-effects/` itself and build
output (a `target/` folder directly under `host/` or a crate; a `src/target/` module is scanned). Crate `tests/` folders are scanned too, because a test that pushes is still a push. A sibling
such as `host/host-effects-extra/` is scanned like any other crate.

It reports four kinds of call site, one line each, as `<file>:<line>: <what> outside the effect executor
(R6, 02#31): only host/host-effects/ may call the code host`:

| Kind | What counts |
|---|---|
| `git push` | A `Command::new(..)` whose program is git and whose builder has an exact `"push"` argument. Covers std, tokio and `use .. as` aliases. The program counts as git when it is a `"git"` literal or path, or a `const`, `static` or `let` bound to one. The builder is the call's statement plus each later statement calling a method on the name it was bound to (`cmd.current_dir(d).arg("push")`), to the end of the block. A `"push"` right after `"stash"` is `git stash push` and does not count. Any command with a `"git push"` or `"git -C dir push"` argument also counts, such as `sh -c`. So do git2 and gix calls: a two-argument `.push(..)` on a receiver whose name contains `remote`, `Remote::push(`, `PushOptions::new(`, and `Direction::Push` in a file that names gix. |
| code-host CLI | `gh` or `glab` run as a process with any subcommand: a `Command::new(..)` whose program is one of them, found the same way as git (a literal, a path such as `/usr/local/bin/gh` or `glab.exe`, or a `const`, `static` or `let` bound to one). Programs merely named like them (`ghc`, `glab-config-lint`) do not count. |
| code-host API call | A string literal holding `api.github.com`, `/repos/` with `/pulls`, `/merge_requests`, `/issues/` with `/comments`, `/actions/runs/` with `/rerun`, `/api/v4/projects`, or `/pipelines/` with `/retry`. |
| code-host client crate | `octocrab` or `gitlab` used from code (`use octocrab`, `octocrab::..`, `extern crate`). Also either crate declared in any dependency table of a host crate's `Cargo.toml`, including target-specific tables and `package = ".."` renames. |

Comments and doc comments never count. The check reads the source through `tools/ci/quality/rust_text.py`
(02#32, imported read-only), which blanks comments and literal contents while keeping offsets.

Exit codes: 0 when clean (`effects-only check: OK (<n> files scanned)`), 1 on any finding, 2 on a usage
error (an unknown option, or a `--root` that has no `host/` folder).

## Heuristic limits

This is a lexer-level check, not a compiler pass. These cases are not caught or are approximate:

- Arguments the check cannot see: a program held in something other than a literal or a name bound straight to
  one (`Command::new(git_path())` with no `"git"` literal inside, a struct field, an env var). Also arguments
  built elsewhere, such as `.args(&args)` with a `Vec` filled in another function, or a `const PUSH: [&str; 1]`.
- `Command::new(program).arg("push")` where `program` is not known to be git is not reported. Otherwise
  `docker push` would be a false positive.
- Builder tracking is by name only, within the enclosing block. Shadowing, reassignment, and a builder passed
  to another function are not followed.
- A helper that takes the arguments, such as `fn git(args: &[&str])` called as `git(&["push"])`, is not caught:
  the `"push"` is outside the `Command` builder.
- `gh` or `glab` inside a shell string (`sh -c "gh pr create"`) is not reported; only `git push` is matched
  inside strings. A program name that comes from a function or env var is missed, as for git.
- `Remote::push(` and `PushOptions::new(` match any type with those names, not only git2's.
- Text built by macros from tokens, and code from build scripts or proc macros, is not seen. A crate's own
  module named `gitlab`, used as `gitlab::..`, would be reported.
- A code-host URL counts wherever it appears as a string literal, including in a log message, or a fake code
  host's routes in a host test outside host-effects. A bare host such
  as `"https://github.com/..."` is not an API call and is not reported. An HTTP call to a URL assembled from
  pieces that match none of the patterns is not caught.
- The git2 rule relies on the receiver's name (`remote`, `find_remote(..)`) and the two arguments of
  `Remote::push`. A remote held under another name, such as `let r = repo.find_remote(..)?; r.push(..)`, is
  caught only by `PushOptions::new(`, if present.

## Run it

```sh
python tools/ci/arch/effects_only/check_effects_only.py [--root <repo>]
python -m pip install --require-hashes -r tools/ci/arch/effects_only/requirements.txt
python -m pytest -q tools/ci/arch/effects_only
```

The check itself uses only the standard library (Python 3.12). pytest runs its tests. The fixture trees under
`tests/fixtures/` are plain files, never workspace members:

- `repo/` holds the clean tree and the true negatives.
- `planted/` holds one call site per file, with each reported line marked `VIOLATION: <kind>`.

CI runs the tests and the check on every merge request to `buildx/main`
(`.github/workflows/buildx-effects-only.yml`).
