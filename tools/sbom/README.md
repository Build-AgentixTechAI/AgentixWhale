# SBOM and dependency scanning (02#24)

02 §15.4: every release artifact carries a CycloneDX SBOM, attached to the release manifest by hash. cargo deny
and cargo audit run on every merge request, pip-audit runs on the wheel set. A high-severity advisory with a fix
fails the build; one without a fix needs a recorded waiver with an expiry. Release checklist 06 §9.5 item 3 asks
for the same before a release.

SBOM generation and validation are kept apart from the advisory scan. The scanners are pinned release binaries
that run on CI only. Every required result must be present and passing: a skipped or missing result fails.
The scan of the real workspace runs only after owner approval (see CI below); until then the workflow is red.

## What each piece checks

- `sbom_check.py` (`check_supply_chain.py sbom <sbom>... [--lock Cargo.lock]`): bomFormat is `CycloneDX`,
  specVersion is exactly `1.5`, serialNumber is `urn:uuid:<lowercase uuid>`, metadata.component has a name, and
  every component (nested ones too) has a name, a version and a purl `pkg:cargo/<name>@<version>` or
  `pkg:pypi/<name>@<version>` (percent-decoded, both parts non-empty). `components` may be empty or absent: a
  crate without dependencies (host-bin) has none. Completeness comes from `--lock`: every Cargo.lock package
  from a `registry+`, `sparse+` or `git+` source must be in the SBOMs as `pkg:cargo/<name>@<version>`
  (qualifiers ignored), and a lock with no such package fails. Several SBOMs (cargo-cyclonedx writes one per
  crate) cover the lock together. `--require <crate>` fails unless an SBOM's metadata.component.name is that
  crate; CI requires `buildx-host-bin` (host/host-bin) and `codewhale-cli` (crates/cli).
- `dev_only.py` and `dev_sbom.py` (`dev-sbom --metadata <m.json> --lock Cargo.lock --out <dev.cdx.json>`, then
  `sbom ... --lock Cargo.lock --dev-sbom <dev.cdx.json> --metadata <m.json>`): cargo-cyclonedx 0.5.10 leaves
  dev-dependencies out of every SBOM it writes (they are not in the shipped binaries; no flag includes them).
  So that no lock package goes unlisted, the packages only workspace dev-dependencies reach go into one separate
  CycloneDX 1.5 SBOM, `workspace-dev-dependencies.cdx.json`: each component has `scope: "excluded"` and the
  property `buildx:dependency-kind = dev-only`, its metadata has `buildx:sbom-kind = dev-only`, and it is never
  shipped or attached to a release. The dev-only set comes from the resolve graph of
  `cargo metadata --format-version 1 --all-features --locked` (every target): reached from the workspace
  members along every edge but not along normal and build edges. The check then requires every lock package
  to be in a shipped SBOM or in the dev SBOM, and the dev SBOM to hold exactly the dev-only set: a false entry,
  a missing entry, a wrong scope or marker, nested components, or an entry that a shipped (cargo-cyclonedx) SBOM
  also contains (an independent cross-check of the classification) fails, and a failing dev SBOM covers
  nothing. Metadata that cannot be read, has no resolve graph or workspace members, has a dependency kind other
  than normal, build or dev, an edge to a missing node, a repeated node or package id, or packages (name,
  version, source) other than the lock's is a finding; no dev SBOM is written from it and the strict rule
  (every lock package in a shipped SBOM) applies. `--dev-sbom` and `--metadata` go together; without them the
  strict rule applies. No lock package is ever exempted.
- `advisories.py` (`advisories --cargo-audit <json>` or `--pip-audit <json>`): the advisory policy.
  - High means a CVSS v3.0/v3.1 base score of 7.0 or more (`cvss.py`, FIRST's formula with Roundup).
  - No CVSS vector, an unreadable one, or a pip-audit finding (pip-audit gives no severity) counts as high.
  - High with a fix (non-empty `patched` / `fix_versions`) fails. A waiver does not excuse it.
  - High without a fix fails unless `waivers.toml` has a valid waiver for its id and package.
  - Below high is reported on stderr, not failed.
  - A report that cannot be parsed, audited no dependency (`dependency-count` 0, empty `dependencies`), or has
    counts that disagree fails. `settings` must be an object with `severity` present and null and `ignore` a
    list of strings.
  - cargo-audit always runs unfiltered: no `--ignore` and no `audit.toml` (CI deletes both before the run). A
    report whose `settings.ignore` is not empty fails, waiver or not. So every advisory shows with its
    `patched` data, and the waiver rule applies only to highs without a fix.
  - A dependency pip-audit skipped fails.
  - cargo-audit warnings (unmaintained, unsound, yanked) are counted, not failed: cargo-deny's advisories
    check owns them (deny.toml sets `unmaintained` and `unsound` to `"all"`).
- `waivers.py`, `waivers.toml`: `[[waiver]]` with id, package, reason, expires (YYYY-MM-DD) and owner. Valid up
  to and including the expiry day. A waiver with a missing or malformed field fails and excuses nothing.
  Waivers are the owner's decision. None is recorded.
- `deny_waivers.py` (`deny-waivers [--deny-toml deny.toml]`): cargo-deny's `[advisories].ignore` has no expiry,
  so each ignored id needs a valid waiver in `waivers.toml`. A deny.toml ignore never hides a fixable high:
  cargo-audit runs unfiltered, sees the ignored advisory too, and the policy fails it if it is high with a fix.
- `manifest.py` (`manifest-attach`, `manifest-verify`): adds `"sbom": {"path", "sha256", "format":
  "cyclonedx-1.5"}` to an artifact of a release manifest `{"artifacts": [{"name", "sha256", ...}]}`, and checks
  that every artifact has one, its path resolves (symlinks included) inside the manifest's folder, the file
  exists, its sha256 matches and it passes `sbom_check`. **Provisional:**
  An SBOM with no components fails unless its artifact says `"dependency_free": true`.
  02#23 owns the release manifest and has not defined it yet. This module follows it once it does.
- `gate.py` (`gate`, `record`): each CI step writes `<check>.result.json` {check, tool, tool_version, outcome,
  exit_code, findings, target} with `record` (check names match `[a-z0-9-]+`). The gate fails on a missing or
  unparseable result, an outcome other than `pass` (`skipped` included), a tool other than `[gate.tools]`
  names, a tool version other than the pin, and a nonzero exit code reported as pass. With `--needs-json` (GitHub's `toJSON(needs)`), every job in
  `[gate].required_jobs` must be `success`.
- `planted.py` (`planted`): proves the planted crate fails. It passes only when cargo-audit exited nonzero and
  lists RUSTSEC-2021-0003, the policy rejects that report, and cargo-deny exited nonzero and its
  `--format json` output has an error diagnostic whose `advisory.id` is the id (parsed, not a substring match).
  The diagnostic shape (`{"type": "diagnostic", "fields": {"severity", "advisory": {"id"}, ...}}`, one JSON
  object per line) is not verified here; any other shape fails the proof.
- `pins.toml`: the three tools (version, release asset, sha256, URL) and the gate's required results and jobs.
  The workflow repeats the pins in its `env` block; `tests/test_workflow.py` fails when they differ.
- `install_pinned.sh`: CI only. Downloads one asset, checks it with `sha256sum --check`, installs the binary and
  checks `cargo <tool> --version` prints the pinned version.
- `fixtures/planted/`: its own workspace (an empty `[workspace]` table; the root Cargo.toml lists members by
  path), depending on `smallvec = "=1.6.0"` with a hand-written Cargo.lock. RUSTSEC-2021-0003 (CVSS 9.8,
  patched >= 1.6.1) hits it. It is scanned, never built. Its files do not name the advisory, so the proof comes
  from the tools. GitHub dependency alerts (Dependabot) may flag `fixtures/planted/Cargo.lock`: that is on
  purpose. Dismiss the alert as a test fixture; do not upgrade the crate.

Exit codes: 0 clean (one `OK` line), 1 on any finding (one line each; unreadable input counts), 2 on a usage
error.

## CI (`.github/workflows/buildx-supply-chain.yml`)

- `selftest`: these tests.
- `planted`: pinned cargo-audit and cargo-deny on the planted crate; passes only when the proof above holds.
- `workspace-scan`: `cargo deny check advisories bans licenses sources`, `cargo audit` with the policy (its
  exit code must be 0 or 1; anything else fails the result),
  `cargo cyclonedx --spec-version 1.5` checked against Cargo.lock, and `deny-waivers`. Each writes a result
  file; the results and SBOMs are uploaded. It runs only when the repository variable
  `BUILDX_SUPPLY_CHAIN_SCAN` is `approved`. The owner sets it.
- `gate`: always runs. It fails while `workspace-scan` is skipped, so the workflow is red until the owner
  approves the scan, instead of passing on a scan that never ran.
- `tiny-http-tests` (not a gate job; scan branch or by hand only): the workspace tests that use tiny_http
  (account-cli `handoff::tests`, tui `integration` `skill_cli`, and in tui `cucumber` only
  `plugin_e2e_acceptance::hermetic_model_server_answers_http11_keepalive_post`), built from the locked tree,
  as evidence for the Cargo.lock change to tiny_http 0.12.2 (RUSTSEC-2026-0729, -0730). Each step fails when
  its filter selects no test. The binary acceptance tests (they need `target/debug/codewhale` or the
  `long-running-tests` feature) belong to 02#2.

cargo-deny is stricter than the 02#24 rule: its advisories check fails on every vulnerability, whatever the
severity and whether or not a fix exists, and on unmaintained and unsound crates. A medium advisory the policy
only reports still fails the `cargo-deny` result. The owner settles such a finding with an upgrade, or with a
deny.toml ignore plus an expiring waiver in `waivers.toml`.

## Path-patched crates (D-IMP-137)

Root `Cargo.toml` replaces four crates.io crates with copies under `patches/`: B1 syntect 5.3.0 (bincode ->
serde-wincode, RUSTSEC-2025-0141), H1 cucumber 0.23.0 (humantime -> jiff, RUSTSEC-2026-0542, dev-only),
crossterm 0.29.0 and unicode-width 0.2.2. Cargo.lock lists them with no source, so the SBOM cross-check and
the dev SBOM above do not see them. Three checks cover them instead:

- `patched-crates` (offline, `patched_crates.py`, record `patched_crates.toml`): every path patch is recorded;
  the copy's manifest, the source-less lock entry and `patches/PATCHES.md` agree; for B1 and H1 every file
  equals the crates.io crate except the files listed as changed, and no file outside that list is added. The
  contents of the listed changed files are not pinned (follow-up). crossterm and unicode-width are trimmed
  copies, recorded only: manifest, lock entry and PATCHES.md, not their files.
- `patched-download` (network, `patched_download.py`): each recorded checksum is the crates.io archive's, and
  for B1 and H1 the archive's file set and hashes are the record's. Nothing from the archive is written or run.
- `patched-sbom` (workspace scan, `patched_sbom.py`): `sbom-patched/workspace-patched-crates.cdx.json` lists
  every patched crate the workspace reaches (shipped `required`, dev-only `excluded`, purl of the crates.io
  version, upstream sha256); a path package outside the members that is not recorded fails.

The `patched` job runs the first two and `fixtures/dump-load` (its own workspace): syntect 5.3.0's bundled
dumps load with the B1 patch exactly as with the crates.io 5.3.0 (every syntax, every theme, the highlighted
spans of a fixed line set for every syntax under every theme). It also cross-reads a `SyntaxSet` dump written
by either crate in the other; that covers the outer encoding only, because the per-syntax contexts are carried
as the bundled bincode bytes (`serialized_lazy_contexts`), and theme dumps are not re-written. cargo-audit still matches a source-less package by name and version (rustsec 0.34 `Query::package`).

## Run the tests

    export UV_CACHE_DIR=$HOME/.cache/uv
    uv run --no-project --python 3.12 --with-requirements tools/sbom/requirements.txt \
        python -m pytest -q -p no:cacheprovider tools/sbom

The checks use the standard library only (Python 3.12). pytest runs the tests, from the hash-pinned
`requirements.txt` shared with the other BuildX checks. The tests need no network and no Rust tools.

## Test fixtures

`tests/fixtures/cargo_audit_planted.json` is hand-written from the rustsec 0.30.2 `Report` struct (src/report.rs,
vulnerability.rs, advisory/metadata.rs, advisory/versions.rs and cargo-lock's Package), field names as serde
writes them. It is not real cargo-audit output. The pip-audit fixture is hand-written from pip-audit's JSON
format; its advisory id is illustrative. The SBOM fixture is hand-written CycloneDX 1.5.

## Limits: not verified locally

- Real tool output. The tools run on CI only, never here. The first owner-approved run (52940545832, 31 Dec)
  showed: cargo-deny 0.22.3 rejects `--config` after `check` (it is a top-level option; fixed); cargo-audit
  exits 1 with findings; cargo-cyclonedx names each SBOM's metadata.component after the package. cargo-deny's
  `--format json` diagnostic shape was read from its 0.22.3 source (`diag/grapher.rs` `cs_diag_to_json`,
  `diag_to_json`), matching `planted.py`; the planted job's CI run is the test.
- SBOM completeness. In that run the 51 SBOMs covered all 806 lock packages that normal or build edges reach;
  the 50 others are reached only by workspace dev-dependencies (cucumber, insta, tiny_http, rio-vt and their
  dependencies), which cargo-cyclonedx leaves out. They are now listed in the separate dev-only SBOM (above);
  the first run that writes it is the test of the workflow step.
- deny.toml now ignores one advisory, RUSTSEC-2026-0543 (chrono), and `waivers.toml` records no waiver, so
  `deny-waivers` fails on the real deny.toml. The owner decided on 1 Jan 2027: no waivers, and the dependencies
  are replaced. bincode (RUSTSEC-2025-0141) and humantime (RUSTSEC-2026-0542) are replaced by the B1 and H1
  path patches (D-IMP-137, above) and their ignores are gone. chrono is used directly by 20 workspace crates and
  by oauth2 5.x, with no released replacement, so its ignore stays and the gate stays red until the chrono
  migration is done.
- The dev-only SBOM as the inventory of the packages only dev-dependencies reach: approved by the owner on
  1 Jan 2027.
- The release manifest: 02#23 has not defined it, so no release carries an SBOM yet. `manifest.py` is ready.

## Pending

- pip-audit and cyclonedx-py on the frozen wheel set, and the python-build-standalone version in the SBOM. The
  wheel set does not exist yet. `advisories --pip-audit` and `sbom` already accept their output; no CI job is
  faked for them.
- Attaching the host and Codewhale SBOMs to each release manifest (with 02#23).
