"""Construction is flagged, mentions are not: one planted fixture per violation, one per true negative."""

from __future__ import annotations

import pytest
from conftest import COMMANDS, FIXTURES, marked_lines

import hd_construct

NEGATIVES = sorted((FIXTURES / "negatives").glob("*.rs"))
VIOLATIONS = sorted((FIXTURES / "violations").glob("*.rs"))


def findings(text: str) -> list[tuple[int, str, str]]:
    return hd_construct.file_findings(text, COMMANDS.by_title, COMMANDS.wire_names())


@pytest.mark.parametrize("path", NEGATIVES, ids=lambda p: p.stem)
def test_true_negative(path):
    assert findings(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("path", VIOLATIONS, ids=lambda p: p.stem)
def test_planted_violation(path):
    text = path.read_text(encoding="utf-8")
    expected = marked_lines(text)
    assert expected, "a violation fixture marks its lines with // VIOLATION"
    assert {line for line, _, _ in findings(text)} == expected


def test_the_fixture_sets_are_there():
    assert len(NEGATIVES) >= 10 and len(VIOLATIONS) >= 7


def test_step_start_and_timer_findings_name_the_type_and_wire():
    start = findings((FIXTURES / "violations/step_start_module.rs").read_text(encoding="utf-8"))
    assert start == [(5, "StepStart", "step.start")]
    timer = findings((FIXTURES / "violations/timer_check.rs").read_text(encoding="utf-8"))
    assert timer == [(8, "CheckRun", "check.run")]


def test_json_findings_name_the_type_of_the_wire_name():
    text = (FIXTURES / "violations/json_wire.rs").read_text(encoding="utf-8")
    got = {(line, title, wire) for line, title, wire in findings(text)}
    assert (3, "StepStart", "step.start") in got
    assert (8, "Command", "command") in got and (8, "EffectPerform", "effect.perform") in got
    assert (10, "StepCancel", "step.cancel") in got


def test_one_finding_per_line_and_type():
    text = "fn f() { send(Command::StepStart(StepStart { a: 1 }), StepStart::new()); }\n"
    assert findings(text) == [(1, "StepStart", "step.start")]


def test_comments_and_strings_are_not_code():
    text = '// let s = StepStart { a: 1 };\n/* CheckRun::new() */\nfn f() { log("StepStart { a }"); }\n'
    assert findings(text) == []


def test_longer_names_are_not_confused():
    text = "fn f() { let a = StepStarted { a: 1 }; let b = MyCheckRun::new(); let c = CheckRunner::default(); }\n"
    assert findings(text) == []


def test_a_command_added_to_the_contract_is_caught():
    by_title = {**COMMANDS.by_title, "PlanMake": "plan.make"}
    wires = {**COMMANDS.wire_names(), "plan.make": "PlanMake"}
    text = 'fn f() {\n let p = PlanMake { a: 1 };\n let q = json!({"kind": "plan.make"});\n}\n'
    got = hd_construct.file_findings(text, by_title, wires)
    assert got == [(2, "PlanMake", "plan.make"), (3, "PlanMake", "plan.make")]
