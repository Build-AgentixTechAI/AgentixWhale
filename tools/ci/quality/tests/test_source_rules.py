"""Unit tests of the 02#32 source lints: each rule fails on its planted fixture; the clean fixture passes."""

from __future__ import annotations

from pathlib import Path

from conftest import CODE, plant

import check_quality as quality
from rust_text import scan

LIB = "host/host-a/src/lib.rs"


def found(repo: Path, rule: str | None = None) -> list[tuple[str, int, str]]:
    return sorted((f.path, f.line, f.rule) for f in quality.run(repo, False) if rule in (None, f.rule))


def test_the_clean_fixture_passes_and_upstream_is_never_linted(repo):
    assert found(repo) == []


def test_the_real_tree_passes():
    assert quality.run(quality.REPO, False) == []


def test_a_file_over_500_lines_fails_at_line_501(repo):
    plant(repo, {"host/host-a/src/long.rs": "// x\n" * 500, "host/host-bin/src/longer.rs": "// x\n" * 501})
    assert found(repo) == [("host/host-bin/src/longer.rs", 501, "file-length")]


def test_a_dependency_without_a_reason_fails_at_its_manifest_line(repo):
    plant(repo, {"host/host-a/Cargo.toml": (repo / "host/host-a/Cargo.toml").read_text()
                 + '\n[dev-dependencies]\nfoo = { workspace = true }\n\n[target.\'cfg(unix)\'.build-dependencies]\nbar = "1"\n'})
    assert found(repo) == [("host/host-a/Cargo.toml", 10, "dependency-reason"),
                           ("host/host-a/Cargo.toml", 13, "dependency-reason")]


def test_a_stale_reason_and_a_non_host_section_fail(repo):
    plant(repo, {"tools/ci/quality/deps.toml": '[buildx-host-a]\nup = "x"\ngone = "y"\n\n[up]\nserde = "z"\n'})
    assert found(repo) == [("tools/ci/quality/deps.toml", 3, "dependency-reason"),
                           ("tools/ci/quality/deps.toml", 5, "dependency-reason")]


def test_an_empty_reason_fails(repo):
    plant(repo, {"tools/ci/quality/deps.toml": '[buildx-host-a]\nup = "  "\n'})
    assert found(repo) == [("host/host-a/Cargo.toml", 7, "dependency-reason")]


def test_an_error_type_without_reason_code_fails(repo):
    plant(repo, {"host/host-a/src/b.rs": "pub(crate) enum LinkError {\n    Down,\n}\n"
                                          "impl std::fmt::Display for LinkError {}\n"})
    assert found(repo) == [("host/host-a/src/b.rs", 1, "error-reason-code")]


def test_a_type_named_error_needs_reason_code_too(repo):
    plant(repo, {"host/host-a/src/b.rs": "pub enum Error {}\n"})
    assert found(repo) == [("host/host-a/src/b.rs", 1, "error-reason-code")]
    plant(repo, {"host/host-a/src/b.rs": f'pub enum Error {{}}\nimpl Error {{\n    pub fn reason_code(&self) -> &\'static str {{ "{CODE}" }}\n}}\n'})
    assert found(repo) == []


def test_a_reason_code_impl_in_another_file_counts(repo):
    plant(repo, {"host/host-a/src/b.rs": "pub struct LinkError;\n",
                 "host/host-a/src/c.rs": f'impl crate::b::LinkError {{\n    fn reason_code(&self) -> &\'static str {{ "{CODE}" }}\n}}\n'})
    assert found(repo) == []


def test_an_unknown_reason_code_literal_fails(repo):
    plant(repo, {LIB: (repo / LIB).read_text().replace(f'"{CODE}"', '"not_a_code"')})
    assert found(repo) == [(LIB, 11, "error-reason-code")]


def test_an_error_tag_must_name_a_reason_code(repo):
    plant(repo, {"host/host-a/src/b.rs": 'const BAD: &str = "nope";\n'
                 f'pub fn f() -> [&\'static str; 5] {{\n    ["error[{CODE}]: ok", "error[bogus]: x",\n'
                 '     "error[{BAD}]", "error[{MISSING}]", "error[{name}] run time"]\n}\n'})
    assert found(repo) == [("host/host-a/src/b.rs", 3, "error-reason-code"),
                           ("host/host-a/src/b.rs", 4, "error-reason-code"),
                           ("host/host-a/src/b.rs", 4, "error-reason-code")]


def test_usage_error_passes_only_through_the_pending_overlay(repo):
    (repo / "tools/ci/quality/reason_codes_pending.toml").unlink()
    assert found(repo) == [("host/host-bin/src/main.rs", 5, "error-reason-code")]


def test_a_pending_code_already_in_codes_json_fails(repo):
    plant(repo, {"tools/ci/quality/reason_codes_pending.toml": f'[pending.usage_error]\nnote = "x"\n\n[pending.{CODE}]\nnote = "y"\n'})
    assert found(repo) == [("tools/ci/quality/reason_codes_pending.toml", 4, "error-reason-code")]


def test_prints_only_in_the_command_line_output_files_and_dbg_nowhere(repo):
    plant(repo, {"host/host-a/src/b.rs": 'pub fn f() {\n    println!("x");\n    eprint!("y");\n}\n',
                 "host/host-bin/src/main.rs": HOST_MAIN_DBG})
    assert found(repo) == [("host/host-a/src/b.rs", 2, "logging"), ("host/host-a/src/b.rs", 3, "logging"),
                           ("host/host-bin/src/main.rs", 2, "logging")]


HOST_MAIN_DBG = 'fn main() {\n    dbg!(1);\n    println!("ok");\n}\n'


def test_logging_crates_only_in_the_logging_module(repo):
    plant(repo, {"host/host-a/src/b.rs": "use tracing::info;\npub fn f() { log::warn!(\"x\"); }\n"
                                          "#[macro_use]\nextern crate log;\n",
                 "host/host-a/src/c.rs": "mod catalog;\npub fn g() { catalog::x(); crate::log::y(); }\n"})
    assert found(repo) == [("host/host-a/src/b.rs", 1, "logging"), ("host/host-a/src/b.rs", 2, "logging"),
                           ("host/host-a/src/b.rs", 4, "logging")]


def test_the_logging_module_may_log_and_depend_on_a_logging_crate(repo):
    workspace = (repo / "Cargo.toml").read_text().replace('"host/host-bin"', '"host/host-bin", "host/host-telemetry"')
    plant(repo, {"Cargo.toml": workspace,
                 "host/host-telemetry/Cargo.toml": '[package]\nname = "buildx-host-telemetry"\n\n[dependencies]\ntracing = "0.1"\n',
                 "host/host-telemetry/src/lib.rs": "use tracing::info;\npub fn f() { info!(\"x\"); }\n",
                 "tools/ci/quality/deps.toml": (repo / "tools/ci/quality/deps.toml").read_text()
                 + '\n[buildx-host-telemetry]\ntracing = "The log sinks."\n'})
    assert found(repo) == []
    plant(repo, {"host/host-a/Cargo.toml": (repo / "host/host-a/Cargo.toml").read_text() + 'log = "0.4"\n',
                 "tools/ci/quality/deps.toml": (repo / "tools/ci/quality/deps.toml").read_text().replace(
                     'up = "', 'log = "x"\nup = "')})
    assert found(repo) == [("host/host-a/Cargo.toml", 8, "logging")]


def test_the_clippy_threshold_must_match_the_function_limit(repo):
    plant(repo, {"tools/ci/quality/clippy.toml": "too-many-lines-threshold = 100\n"})
    assert found(repo) == [("tools/ci/quality/clippy.toml", 1, "function-length")]


def test_scan_blanks_comments_and_literals_but_keeps_lifetimes_and_lines():
    text = 'let a = r#"x " y"#; /* /* nested */ println!() */ let c = \'"\';\nfn f<\'a>(s: &\'static str) {} // dbg!()\n'
    masked, literals = scan(text)
    assert [lit.value for lit in literals] == ['x " y']
    assert "println" not in masked and "dbg" not in masked and "'static" in masked and "<'a>" in masked
    assert masked.count("\n") == text.count("\n") and len(masked) == len(text)


def test_an_allow_attribute_that_switches_a_lint_off_fails(repo):
    plant(repo, {"host/host-a/src/b.rs": "#![allow(warnings)]\n#[allow(clippy::too_many_lines)]\npub fn f() {}\n"
                                          "// #[allow(warnings)] in a comment is fine\n#[allow(dead_code)]\nfn g() {}\n"})
    assert found(repo, "lint-off") == [("host/host-a/src/b.rs", 1, "lint-off"), ("host/host-a/src/b.rs", 2, "lint-off")]


def test_a_form_feed_does_not_count_as_a_line(repo):
    plant(repo, {"host/host-a/src/b.rs": "\x0c" + "// x\n" * 500})
    assert found(repo, "file-length") == []
