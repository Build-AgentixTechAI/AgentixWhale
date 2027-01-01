"""Unit tests of the 02#31 call-site scanner, on the fixture crates: each planted call site is reported at its
line, and each true negative (comments, log strings, other git commands, Vec::push, the executor) is not."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from conftest import FIXTURES, PLANTED, expected, plant

import check_effects_only as cli
import effects_rules as rules

PLANTED_RUST = sorted(PLANTED.glob("*.rs"))
PLANTED_MANIFESTS = sorted(PLANTED.glob("*.toml"))
NEGATIVES = sorted((FIXTURES / "repo/host/host-a/src").glob("*.rs"))
TAIL = "outside the effect executor (R6, 02#31): only host/host-effects/ may call the code host"


def found(root: Path) -> list[tuple[str, int, str, str]]:
    return [(f.path, f.line, f.kind, f.detail) for f in cli.scan(root)[1]]


def test_the_clean_tree_has_no_finding_and_skips_the_executor_and_target(repo):
    files = [path.relative_to(repo).as_posix() for path in cli.scanned_files(repo)]
    assert cli.scan(repo) == (len(files), [])
    assert "host/host-a/src/vec_push.rs" in files and "host/host-a/tests/lists.rs" in files
    assert "host/host-effects-extra/src/lib.rs" in files
    assert not [rel for rel in files if rel.startswith("host/host-effects/") or "/target/" in rel]


def test_the_executor_itself_pushes_and_calls_the_api():
    text = (FIXTURES / "repo/host/host-effects/src/lib.rs").read_text(encoding="utf-8")
    manifest = (FIXTURES / "repo/host/host-effects/Cargo.toml").read_text(encoding="utf-8")
    kinds = {"git-push", "code-host-cli", "code-host-api", "client-crate"}
    assert {f.kind for f in rules.rust_findings("x.rs", text)} == kinds
    assert rules.manifest_findings("Cargo.toml", manifest)


@pytest.mark.parametrize("negative", NEGATIVES, ids=lambda path: path.stem)
def test_a_true_negative_is_not_a_call_site(negative):
    assert rules.rust_findings(negative.name, negative.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("planted", PLANTED_RUST, ids=lambda path: path.stem)
def test_a_planted_call_site_is_reported_at_its_line(repo, planted):
    marks = expected(planted)
    assert marks, f"{planted.name} marks no violation"
    shutil.copy(planted, repo / "host/host-a/src/planted.rs")
    rel = "host/host-a/src/planted.rs"
    assert found(repo) == [(rel, line, kind, crate) for line, kind, crate in marks]


@pytest.mark.parametrize("planted", PLANTED_MANIFESTS, ids=lambda path: path.stem)
def test_a_client_crate_dependency_is_reported_at_its_line(repo, planted):
    shutil.copy(planted, repo / "host/host-a/Cargo.toml")
    rel = "host/host-a/Cargo.toml"
    assert found(repo) == [(rel, line, kind, crate) for line, kind, crate in expected(planted)]


@pytest.mark.parametrize("folder", ["host/host-a/tests", "host/host-effects-extra/src", "host/loose",
                                    "host/host-a/src/target"])
def test_tests_siblings_of_the_executor_and_loose_files_are_scanned(repo, folder):
    plant(repo, {f"{folder}/push.rs": (PLANTED / "command_chain.rs").read_text(encoding="utf-8")})
    assert found(repo) == [(f"{folder}/push.rs", 7, "git-push", "")]


def test_a_push_in_the_executor_or_under_target_is_not_reported(repo):
    text = (PLANTED / "command_chain.rs").read_text(encoding="utf-8")
    plant(repo, {"host/host-effects/src/more.rs": text, "host/host-effects/tests/push.rs": text,
                 "host/host-a/target/release/push.rs": text, "host/host-effects-extra/target/x.rs": text})
    assert found(repo) == []


def test_each_kind_has_its_message():
    assert rules.Finding("host/a/src/x.rs", 3, "git-push").message() == f"host/a/src/x.rs:3: git push {TAIL}"
    assert rules.Finding("host/a/src/x.rs", 4, "code-host-api").message() == \
        f"host/a/src/x.rs:4: code-host API call {TAIL}"
    assert rules.Finding("host/a/Cargo.toml", 7, "client-crate", "octocrab").message() == \
        f"host/a/Cargo.toml:7: code-host client crate `octocrab` {TAIL}"
    assert rules.Finding("host/a/src/x.rs", 5, "code-host-cli", "gh").message() == \
        f"host/a/src/x.rs:5: code-host CLI `gh` {TAIL}"


@pytest.mark.parametrize(("source", "count"), [("f()", 0), ("f(a)", 1), ("f(a, b)", 2), ("f(a, g(b, c),)", 2),
                                               ("f(&[x, y], None)", 2)])
def test_top_level_arguments_are_counted(source, count):
    assert rules.top_level_args(source, source.index("(")) == count


@pytest.mark.parametrize(("source", "name"), [("remote.push", "remote"), ("self.origin_remote .push", "origin_remote"),
                                              ('repo.find_remote("o")?.push', "find_remote"), ("v.push", "v")])
def test_the_receiver_of_a_push_is_named(source, name):
    masked, _ = rules.rust_text.scan(source)
    assert rules.receiver_name(masked, masked.rindex(".")) == name


def test_a_statement_ends_at_its_semicolon_or_closing_bracket():
    text = "a.b(c; d).e; f"
    assert rules.span_end(text, 0) == text.index("; f")
    assert rules.span_end("{ x.y(); }", 2, stop_at_semicolon=False) == 9


def test_a_root_without_host_is_a_usage_error(tmp_path, capsys):
    assert cli.main(["--root", str(tmp_path)]) == 2
    assert "has no host/ folder" in capsys.readouterr().err
