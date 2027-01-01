"""Unit tests: the trailer parser, the path matcher, the generator, the digest and §2.1 coverage."""

from __future__ import annotations

import tomllib

import pytest

import generate_ownership as gen
import tracking as t

GAPS = {"gaps": {"02#1": {"paths": ["host/host-bin/"], "note": "pending D-IMP"}}}
VENDORED = {"buildx_commit": "0" * 40, "sha256": "sha256:" + "0" * 64}


# --- trailer parser -----------------------------------------------------------------------------------

@pytest.mark.parametrize("message, ids", [
    ("feat: x\n\nbody\n\nTask: 02#4\nCo-Authored-By: A <a@b>\n", ("02#4",)),
    ("feat: x\n\nbody only\n", ()),
    ("feat: x\n\nTask: 02#4 in the body, then text\nmore prose\n", ()),
    ("feat: x\n\nTask: 02#4\nTask: 02#5\n", ("02#4", "02#5")),
    ("Task: 02#4\n", ()),  # a subject line is never a trailer block
    ("feat: x\n\nTask: 02#7\n  continued\n", ("02#7",)),
])
def test_trailer_parser(message, ids):
    assert t.parse_trailers(message) == ids


def test_trailer_findings():
    known = {"02#4", "03C#1"}
    assert t.trailer_finding(("02#4",), known) is None
    assert "no `Task: 02#<n>` trailer" in t.trailer_finding((), known)
    assert "2 `Task:` trailers" in t.trailer_finding(("02#4", "02#4"), known)
    assert "not in the format" in t.trailer_finding(("02-4",), known)
    assert "not in the format" in t.trailer_finding(("02#04",), known)
    assert "not in the format" in t.trailer_finding(("03C#1",), known)  # AgentixWhale carries 02# ids
    assert "is not a task id in tasks.yaml" in t.trailer_finding(("02#99",), known)


# --- path matcher -------------------------------------------------------------------------------------

def test_covers_directories_files_and_one_segment_globs():
    assert t.covers("host/host-store/", "host/host-store/src/lib.rs")
    assert not t.covers("host/host-store/", "host/host-store")
    assert not t.covers("host/host-store/", "host/host-storex/a.rs")
    assert t.covers("Cargo.toml", "Cargo.toml") and not t.covers("Cargo.toml", "crates/Cargo.toml")
    assert t.covers("host/host-policy/tests/corpus/*.toml", "host/host-policy/tests/corpus/a.toml")
    assert not t.covers("host/host-policy/tests/corpus/*.toml", "host/host-policy/tests/corpus/x/a.toml")


def _map(planted, gaps=GAPS) -> dict:
    return tomllib.loads(t.render_map(planted, gaps, VENDORED))["tasks"]


def test_scope_paths_except_adds_to_also_changes_and_root(planted):
    tasks = _map(planted)
    one, four, eight = tasks["02#1"], tasks["02#4"], tasks["02#8"]
    assert t.in_scope("Cargo.lock", one) and t.in_scope("AGENTS.md", one)  # repository root
    assert not t.in_scope("crates/Cargo.toml", one)  # root files only, not everything
    assert t.in_scope(".github/workflows/ci.yml", one) and t.in_scope("host/host-bin/src/main.rs", one)
    assert t.in_scope("host/host-supervisor/src/lib.rs", eight)
    assert not t.in_scope("host/host-supervisor/src/governor/mod.rs", eight)  # 02#9's, most specific
    assert t.in_scope("host/host-supervisor/src/governor/mod.rs", tasks["02#9"])
    assert not t.in_scope("contract/host/schemas/events/provider_call.json", four)  # 02#33's
    assert t.in_scope("contract/host/VERSION", tasks["02#33"])  # adds_to
    assert tasks["02#33"]["adds_to"] == ["contract/host/"]  # BuildX paths left out
    assert "03C#1" not in tasks  # no AgentixWhale paths
    assert t.owner_of("host/host-supervisor/src/governor/a.rs", tasks) == \
        "owned by 02#9 (Supervisor and governor)"
    assert t.owner_of("web/package.json", tasks) == "no owning task"


def test_also_changes_resolution():
    paths, root, unresolved = t.resolve_also_changes(
        "repository root; upstream CLAUDE.md and AGENTS.md replaced; upstream CI workflows switched off; "
        "the `host/x/` folder; something vague")
    assert root and paths == [".github/workflows/", "AGENTS.md", "CLAUDE.md", "host/x/"]
    assert unresolved == ["something vague"]


# --- generator ----------------------------------------------------------------------------------------

def test_generator_is_deterministic_and_toml(planted):
    first = t.render_map(planted, GAPS, VENDORED)
    assert first == t.render_map(planted, GAPS, VENDORED)
    assert first.startswith("# GENERATED") and VENDORED["sha256"] in first
    parsed = tomllib.loads(first)
    assert parsed["tasks"]["02#1"]["gap_paths"] == ["host/host-bin/"]
    assert parsed["tasks"]["02#8"]["except"] == {"host/host-supervisor/src/governor/": "02#9"}


def test_gap_entries_are_checked(planted):
    assert t.check_gaps(planted, GAPS) == []
    bad = {"gaps": {"02#99": {"paths": ["x/"], "note": "n"},
                    "02#5": {"paths": ["host/host-store/"]}}}
    found = t.check_gaps(planted, bad)
    assert any("02#99 is not a task id" in f for f in found)
    assert any("already in tasks.yaml" in f for f in found)
    assert any("no `note`" in f for f in found)


def test_committed_map_equals_a_fresh_generation():
    text, found = gen.expected(t.TASKS_FILE, t.VENDORED_FILE, t.PLAN_GAPS_FILE)
    assert found == []
    assert gen.check_generated(t.OWNERSHIP_FILE, text) == []


def test_a_hand_edit_of_the_map_fails(tmp_path):
    text, _ = gen.expected(t.TASKS_FILE, t.VENDORED_FILE, t.PLAN_GAPS_FILE)
    edited = tmp_path / "ownership.toml"
    edited.write_text(text.replace('paths = ["Cargo.toml"', 'paths = ["Cargo.toml", "web/"', 1),
                      encoding="utf-8")
    assert "differs from the generated text" in gen.check_generated(edited, text)[0]


# --- digest -------------------------------------------------------------------------------------------

def test_the_vendored_copy_matches_its_record():
    assert t.check_digest() == []
    assert tomllib.loads(t.VENDORED_FILE.read_text())["source"] == "BuildX tasks.yaml"


def test_digest_mismatch_fails_and_crlf_does_not(tmp_path):
    tasks = tmp_path / "tasks.yaml"
    tasks.write_bytes(b"version: 1\ntasks: []\n")
    record = tmp_path / "VENDORED.toml"
    record.write_text(f'buildx_commit = "abc"\nsha256 = "{t.digest(tasks)}"\n', encoding="utf-8")
    assert t.check_digest(tasks, record) == []
    tasks.write_bytes(b"version: 1\r\ntasks: []\r\n")
    assert t.check_digest(tasks, record) == []
    tasks.write_bytes(b"version: 1\ntasks: [x]\n")
    assert "differs from" in t.check_digest(tasks, record)[0]


# --- §2.1 coverage ------------------------------------------------------------------------------------

HOST_MEMBERS = ("host-bin", "host-link", "host-provider", "host-store", "host-worker", "host-session",
                "host-policy", "host-supervisor", "host-platform", "host-worktree", "host-checks",
                "host-effects", "host-services", "host-qa-env", "host-qa-runner", "host-knowledge",
                "host-preview", "host-lifecycle", "host-telemetry", "launcher")
LAYOUT = ("crates/", "host/", *(f"host/{m}/" for m in HOST_MEMBERS), "contract/host/", "contract/launcher/",
          "engine/", "runtime/python/", "testing/scripted-provider/", "testing/simulated-orchestrator/",
          "testing/fixtures/", "tools/")
# The 02 §2.1 entries no task of the pinned tasks.yaml owns as a whole (plan gaps, reported to the plan
# owner, not filled in here). host/ is a member set; the others have owners for some of their sub-paths
# only.
EXPECTED_PLAN_GAPS = {"host/", "host/host-lifecycle/", "testing/fixtures/", "tools/"}


def test_every_section_2_1_path_is_owned_except_the_recorded_plan_gaps():
    data = t.load_tasks()
    owned = [p for task in data["tasks"] for p in t._local(task["paths"])]  # tasks.yaml alone
    unowned = {entry for entry in LAYOUT if not any(t.covers(p, entry) for p in owned)}
    assert unowned == EXPECTED_PLAN_GAPS
    tasks = tomllib.loads(t.OWNERSHIP_FILE.read_text(encoding="utf-8"))["tasks"]
    assert t.owner_of("host/host-bin/src/main.rs", tasks) == "owned by 02#1 (CI conformance)"


def test_the_02_30_entry_covers_this_tasks_files():
    entry = tomllib.loads(t.OWNERSHIP_FILE.read_text(encoding="utf-8"))["tasks"]["02#30"]
    for path in ("tools/ci/task_trailer/tracking.py", "tools/ci/ownership.toml",
                 ".github/workflows/buildx-change-tracking.yml"):
        assert t.in_scope(path, entry)
    assert not t.in_scope("tools/ci/quality/x.py", entry)


def test_cherry_picked_and_lower_case_trailers_are_read():
    assert t.parse_trailers("x\n\nTask: 02#4\n(cherry picked from commit abc)\n") == ("02#4",)
    assert t.parse_trailers("x\n\ntask: 02#4\n") == ("02#4",)


def test_the_recorded_exceptions_are_well_formed(tmp_path):
    assert t.check_exceptions(t.load_toml(t.EXCEPTIONS_FILE), t.REPO) == []
    bad = {"commit": [{"sha": "7cd95ef6", "waives": ["everything"]}]}
    assert len(t.check_exceptions(bad)) == 3
