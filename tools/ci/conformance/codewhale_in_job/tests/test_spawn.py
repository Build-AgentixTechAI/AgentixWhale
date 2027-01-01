"""The spawn rule on .rs fixtures: every planted spawn is found on its line, no mention is."""

from __future__ import annotations

import pytest
from conftest import FIXTURES, marked_lines

import cj_spawn

SPAWN = FIXTURES / "spawn"


def lines_of(name: str, full: bool = True) -> tuple[str, list[tuple[int, str]]]:
    text = (SPAWN / name).read_text(encoding="utf-8")
    return text, cj_spawn.file_findings(text, full)


@pytest.mark.parametrize("name, program", [("engine_spawns.rs", "buildx-engine"),
                                           ("codewhale_spawns.rs", "codewhale")])
def test_every_planted_spawn_is_found_on_its_line(name, program):
    text, found = lines_of(name)
    assert {line for line, _ in found} == marked_lines(text)
    assert {prog for _, prog in found} == {program}


def test_mentions_in_comments_docs_and_log_strings_are_not_spawns():
    assert lines_of("mentions.rs") == (lines_of("mentions.rs")[0], [])


def test_the_session_spawn_is_found_by_the_rule_the_cli_exempts_it():
    assert lines_of("session_spawn.rs")[1] == [(7, "buildx-engine")]


def test_outside_host_only_engine_literals_given_to_command_or_join_count():
    text, found = lines_of("engine_spawns.rs", full=False)
    lines = {line for line, _ in found}
    assert {12, 13, 14, 15, 16, 20, 21, 25, 31, 39} == lines  # not the const, static or let bindings
    assert lines_of("codewhale_spawns.rs", full=False)[1] == []
    assert lines_of("mentions.rs", full=False)[1] == []


@pytest.mark.parametrize("snippet", [
    'let _ = std::process::Command::new(&"buildx-engine.exe");',
    'let _ = Command::new(Path::new("buildx-engine.exe"));',
    'let _ = Command::new(br"buildx-engine.exe");',
    'use tokio::process::{Child, Command as Tk};\nfn f() { Tk::new("buildx-engine"); }',
    'const E: &str = "buildx-engine";',
    'let mut e: String = "x/buildx-engine.exe".into();',
])
def test_more_spawn_shapes(snippet):
    assert cj_spawn.file_findings(snippet)


@pytest.mark.parametrize("snippet", [
    '// let x = Command::new("buildx-engine.exe");',
    '#[doc = "let x = \\"buildx-engine\\";"]\nstruct S;',
    'assert_eq!(name, "buildx-engine.exe");',
    'let ok = name == "buildx-engine.exe";',
    'let v = vec!["buildx-engine.exe"];',
    'let s = format!("buildx-engine {}", 1);',
    'const NAME: &str = "codewhale";\nfn f() { println!("{NAME}"); NAME.len(); }',
    'fn f() { codewhale::run(); let _ = Command::new("codewhale-helper"); }',
])
def test_more_non_spawns(snippet):
    assert cj_spawn.file_findings(snippet) == []


def test_command_aliases_are_read():
    masked = "use std::process::Command as Proc;\ntype Cmd = tokio::process::Command;"
    assert cj_spawn.command_names(masked) == ["Cmd", "Command", "Proc"]
