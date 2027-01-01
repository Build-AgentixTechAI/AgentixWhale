# Path-patched crates

Each directory here replaces a crates.io crate through `[patch.crates-io]` in the root `Cargo.toml`. Cargo.lock
lists a patched crate with no `source` and no `checksum`. cargo-audit still matches it by name and version, so
an advisory against the upstream version still fires.

This file is the one metadata record for all of them (D-IMP-137). For each patch it gives:
- the source, version and crates.io checksum;
- the upstream change it carries;
- why it is needed;
- the release that lets it go.

The sources of crossterm and unicode-width are not owned by a BuildX task, and D-IMP-137 does not change
them. Only their entries here are 02#24's.

## syntect 5.3.0 (B1, 02#24)

- **Source:** crates.io `syntect` 5.3.0, sha256
  `656b45c05d95a5704399aeef6bd0ddec7b2b3531b7c9e900abbf7c4d2190c925`.
  - This equals the Cargo.lock entry on buildx/main `c265b3a7c`, before this patch, and crates.io.
  - Upstream tag v5.3.0 = `e4670846e`, as `.cargo_vcs_info.json` also records. License MIT.
- **Upstream change:** trishume/syntect `7acaeb58af26` ("Replace bincode with serde-wincode", in PR #705,
  merged 2 Dec 2026; not released). It is backported to 5.3.0, because it does not apply as-is.
  - `src/dumps.rs`: the `bincode` calls become upstream's `serde_wincode::Serializer` and `Deserializer`
    code. `bincode::Result` becomes upstream's `DumpError` enum, verbatim; thiserror 2 is already a syntect
    dependency.
  - `Cargo.toml`: the optional `bincode` dependency becomes `serde-wincode` 0.1.2, and the `dump-load` and
    `dump-create` features follow.
  - `src/lib.rs`: `#![allow(warnings)]`. A path crate loses Cargo's cap-lints, and buildx-ci.yml builds
    with `RUSTFLAGS=-Dwarnings`; crossterm below does the same.
  - Not taken from upstream: the plist 1.10 floor (`plist-load` is not enabled and plist is not in
    Cargo.lock), and the doc comment on #719 code, which is not in 5.3.0.
  - Every other file, including the bundled `assets/*.packdump` and `assets/*.themedump`, is byte-identical
    to the crate.
- **Why:** RUSTSEC-2025-0141, bincode is unmaintained. syntect 5.3.0's `parsing` feature requires
  `dump-load` and `dump-create`, and both require bincode. Upstream says serde-wincode "writes the same
  format, so existing dumps still load". A CI test loads the 5.3.0 dumps before this merges to buildx/main
  (D-IMP-137 (2)).
- **Drop when:** a syntect release without bincode is out (milestone 6.0.0).

## cucumber 0.23.0 (H1, 02#24; dev-dependency of codewhale-tui only, never shipped)

- **Source:** crates.io `cucumber` 0.23.0, sha256
  `96a87e18d925b19ebe0fd47ea45316abd216d81ec0879c2448c3f9a0e9da62be`.
  - This equals the Cargo.lock entry on buildx/main `c265b3a7c`, before this patch, and crates.io.
  - Upstream tag v0.23.0 = `022fc0b54`. License MIT OR Apache-2.0.
- **Upstream change:** cucumber-rs/cucumber PR #413, commit `f70b802e61c3fc4eb438f618da6fd22a0a19411e`
  ("Replace unmaintained `humantime` crate with `jiff`"; open, not merged). It applies cleanly to
  `src/cli.rs`, `src/cucumber.rs`, `src/runner/basic.rs` and `tests/wait.rs`.
  - `Cargo.toml` by hand: `humantime` 2.1 out, `jiff` 1.0 (`default-features = false`, `features = ["std"]`)
    in. It resolves to the already locked jiff 1.1.0.
  - The PR's CHANGELOG and book hunks are not taken. No lint change: only the tiny-http-tests job compiles
    this crate, and it does not set `-Dwarnings`.
  - Every other file is byte-identical to the crate.
- **Behaviour:** the PR drops calendar units (days, weeks, months, years) from `--retry-after` and
  `@retry.after()`. This repo uses neither: every harness calls `.with_default_cli()`, and no `.feature` file
  has an `@retry` tag.
- **Why:** RUSTSEC-2026-0542, humantime is unmaintained. cucumber 0.23.0, the latest release, requires it.
- **Drop when:** a cucumber release without humantime is out (PR #413 or #414).

## crossterm 0.29.0 (not owned; its source is unchanged by D-IMP-137)

- **Source:** crates.io `crossterm` 0.29.0, sha256
  `d8b9f2e4c67f833b660cdb0a3523065869fb35570177239812ed4c905aeff87b`. License MIT.
  - It was already a path patch before D-IMP-137, so no Cargo.lock checksum exists to compare.
  - The copy is trimmed: examples, benches, tests, README and CHANGELOG dropped (`ce05e7627`).
- **Upstream change:** the same as crossterm-rs/crossterm#1073 (open). Windows Terminal pastes keep
  non-BMP characters (emoji) instead of dropping them, because upstream pairs a surrogate half with its
  own key-up record (`src/event/sys/windows/parse.rs`).
  - Also: one redundant pair of parentheses dropped, and `#![allow(warnings)]` in `src/lib.rs`.
- **Drop when:** a crossterm release carries #1073.

## unicode-width 0.2.2 (not owned; its source is unchanged by D-IMP-137)

- **Source:** crates.io `unicode-width` 0.2.2, sha256
  `b4ac048d71ede7ee76d585517add45da530660ef4390e49b098733c6e897f254`. License MIT OR Apache-2.0.
  - It was already a path patch, so no Cargo.lock checksum exists to compare.
  - The copy is trimmed (`ce05e7627`).
- **Upstream change:** none upstream. With the `cjk` feature, `width()` uses the CJK tables, so Ratatui
  (which calls `width()`) measures ambiguous-width characters as 2 columns, as CJK terminals render them
  (#4479, `001032646`).
- **Drop when:** Ratatui measures with `width_cjk()` in CJK mode, or unicode-width's `width()` honours
  `cjk`.
