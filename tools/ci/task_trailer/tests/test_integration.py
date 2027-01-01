"""Integration tests on throwaway git repositories: planted commits fail the check, clean ones pass."""

from __future__ import annotations

import tomllib

import pytest
import yaml

import check_changes
import contracts
import tracking as t

GAPS = {"gaps": {"02#1": {"paths": ["host/host-bin/"], "note": "pending D-IMP"}}}
VENDORED = {"buildx_commit": "0" * 40, "sha256": "sha256:" + "0" * 64}
CONTRACT = {"contract/host/VERSION": "atrium-host/1.0\n",
            "contract/host/CHANGELOG.md": "# changelog\n\n## 1.0\n",
            "contract/host/schemas/events/a.json": "{}\n",
            "contract/host/conformance/tests/test_a.py": "pass\n",
            "contract/launcher/VERSION": "launcher-pipe/1.0\n",
            "contract/launcher/launcher-pipe-1.schema.json": "{}\n"}


@pytest.fixture
def history(git_repo, planted):
    """The upstream base (never checked), then a contract commit of 02#4."""
    upstream = git_repo.commit("upstream work, no trailer", {"README.md": "codewhale\n"})
    base = git_repo.commit("contract 1.0\n\nTask: 02#4", CONTRACT)
    return git_repo, upstream, base, tomllib.loads(t.render_map(planted, GAPS, VENDORED))


def _run(history, planted, base=None, exceptions=None):
    repo, upstream, start, ownership = history
    return check_changes.run(repo.root, base or upstream, "HEAD", planted, ownership,
                             exceptions or {}, upstream)


def test_a_clean_history_passes(history, planted):
    repo = history[0]
    repo.commit("store\n\nbody\n\nTask: 02#5\nCo-Authored-By: X <x@y>", {"host/host-store/src/lib.rs": "\n"})
    repo.commit("root files\n\nTask: 02#1", {"Cargo.lock": "x\n", "AGENTS.md": "a\n",
                                             "host/host-bin/src/main.rs": "fn main() {}\n"})
    repo.git("checkout", "-q", "-b", "topic")
    repo.commit("governor\n\nTask: 02#9", {"host/host-supervisor/src/governor/mod.rs": "\n"})
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "-m", "Merge branch 'topic'", "topic")  # merges are skipped
    found, checked = _run(history, planted)
    assert found == [] and checked == 4  # the upstream commit is never checked


def test_a_commit_without_a_trailer_fails_naming_it(history, planted):
    history[0].commit("no trailer here", {"host/host-store/a.rs": "\n"})
    history[0].commit("unknown\n\nTask: 02#77", {"host/host-store/b.rs": "\n"})
    found, _ = _run(history, planted)
    assert len(found) == 2
    assert "(no trailer here): no `Task: 02#<n>` trailer" in found[0]
    assert "`Task: 02#77` is not a task id in tasks.yaml" in found[1]


def test_a_path_outside_the_task_fails_naming_path_and_owner(history, planted):
    history[0].commit("reach\n\nTask: 02#8", {"host/host-supervisor/src/lib.rs": "\n",
                                             "host/host-supervisor/src/governor/x.rs": "\n",
                                             "host/host-store/y.rs": "\n", "web/z.js": "\n"})
    found, _ = _run(history, planted)
    assert len(found) == 3 and all("commit " in f and "(reach)" in f for f in found)
    text = "\n".join(found)
    assert "`host/host-supervisor/src/governor/x.rs` is outside the paths of 02#8 (Supervisor and " \
           "governor); it is owned by 02#9 (Supervisor and governor)" in text
    assert "`host/host-store/y.rs` is outside the paths of 02#8 (Supervisor and governor); it is " \
           "owned by 02#5 (Host local link and store)" in text
    assert "`web/z.js` is outside the paths of 02#8 (Supervisor and governor); it is no owning task" in text


def test_a_task_with_no_agentixwhale_paths_owns_nothing_here(history, planted):
    history[0].commit("buildx task\n\nTask: 03C#1", {"host/host-store/a.rs": "\n"})
    found, _ = _run(history, planted)
    assert len(found) == 2  # wrong id format, and the path is out of scope for an unmapped task
    assert "not in the format" in found[0] and "[scope]" in found[1]


def test_a_task_not_ready_to_start_fails(history, planted):
    planted["tasks"][2]["also_changes"] = "the store's folder is chosen later"
    ownership = tomllib.loads(t.render_map(planted, GAPS, VENDORED))
    history[0].commit("early\n\nTask: 02#5", {"host/host-store/a.rs": "\n"})
    repo, upstream, start, _ = history
    found, _ = check_changes.run(repo.root, upstream, "HEAD", planted, ownership, {}, upstream)
    assert len(found) == 1 and "02#5 is not ready to start" in found[0]


def test_a_schema_change_without_bump_amendment_or_tests_fails(history, planted):
    repo, _, base, _ = history
    repo.commit("schema only\n\nTask: 02#4", {"contract/host/schemas/events/a.json": '{"a": 1}\n'})
    found, _ = _run(history, planted, base=base)
    assert len(found) == 2
    assert "`contract/host/schemas/events/a.json` changes atrium-host/1 without a version bump in " \
           "contract/host/VERSION (now atrium-host/1.0)" in found[0]
    assert "owned by 02#4 (Host local link and store)" in found[0]
    assert "updates no contract tests under contract/host/conformance/" in found[1]


def test_a_changelog_that_already_says_amendment_is_not_enough(history, planted):
    repo, _, base, _ = history
    repo.commit("amend\n\nTask: 02#4", {"contract/host/CHANGELOG.md": "## 1.0 amendment (29 Dec)\n"})
    later = repo.git("rev-parse", "HEAD")
    repo.commit("schema again\n\nTask: 02#4", {"contract/host/schemas/events/a.json": '{"b": 1}\n',
                                               "contract/host/conformance/tests/test_a.py": "x = 1\n"})
    found, _ = _run(history, planted, base=later)
    assert len(found) == 1 and "without a version bump" in found[0]


def test_an_amendment_at_1_0_or_a_bump_with_tests_passes(history, planted):
    repo, _, base, _ = history
    repo.commit("amend\n\nTask: 02#4", {"contract/host/schemas/events/a.json": '{"a": 1}\n',
                                        "contract/host/CHANGELOG.md": "## 1.0\n\n## 1.0 amendment (29 Dec)\n",
                                        "contract/host/conformance/tests/test_a.py": "x = 1\n"})
    assert _run(history, planted, base=base)[0] == []
    after_amend = repo.git("rev-parse", "HEAD")
    repo.commit("pipe 1.1\n\nTask: 02#4", {"contract/launcher/launcher-pipe-1.schema.json": '{"a": 1}\n',
                                           "contract/launcher/VERSION": "launcher-pipe/1.1\n",
                                           "contract/launcher/tests/test_pipe.py": "pass\n"})
    assert _run(history, planted, base=after_amend)[0] == []


def test_an_amendment_after_1_0_is_refused(history, planted):
    repo, _, base, _ = history
    repo.commit("to 1.1\n\nTask: 02#4", {"contract/host/VERSION": "atrium-host/1.1\n"})
    bumped = repo.git("rev-parse", "HEAD")
    repo.commit("amend 1.1\n\nTask: 02#4", {"contract/host/schemas/events/a.json": '{"c": 1}\n',
                                            "contract/host/CHANGELOG.md": "## 1.0 amendment\n",
                                            "contract/host/conformance/tests/test_a.py": "y = 1\n"})
    found, _ = _run(history, planted, base=bumped)
    assert len(found) == 1 and "(now atrium-host/1.1)" in found[0]


def test_recorded_exceptions_waive_only_their_checks(history, planted):
    repo = history[0]
    swept = repo.commit("swept, no trailer", {"contract/host/x.md": "\n", "web/a.js": "\n"})
    fix = repo.commit("fix\n\nTask: 02#4", {"web/a.js": None})
    exceptions = {"commit": [{"sha": swept, "waives": ["trailer", "scope", "contract"]},
                             {"sha": fix[:9], "waives": ["scope"]}]}
    assert _run(history, planted, exceptions=exceptions)[0] == []
    found, _ = _run(history, planted, exceptions={"commit": [{"sha": fix, "waives": ["scope"]}]})
    assert len(found) == 1 and "(swept, no trailer): no `Task: 02#<n>` trailer" in found[0]


def test_the_cli_fails_on_a_digest_mismatch_and_names_findings(history, planted, tmp_path, capsys):
    repo, upstream, base, _ = history
    tasks = tmp_path / "tasks.yaml"
    tasks.write_text(yaml.safe_dump(planted), encoding="utf-8")
    vendored = tmp_path / "VENDORED.toml"
    vendored.write_text(f'buildx_commit = "{"0" * 40}"\nsha256 = "{t.digest(tasks)}"\n', encoding="utf-8")
    gaps = tmp_path / "plan_gaps.toml"
    gaps.write_text('[gaps."02#1"]\npaths = ["host/host-bin/"]\nnote = "pending D-IMP"\n', encoding="utf-8")
    ownership = tmp_path / "ownership.toml"
    exceptions = tmp_path / "exceptions.toml"
    exceptions.write_text(f'upstream_base = "{upstream}"\n', encoding="utf-8")
    import generate_ownership as gen
    common = ["--tasks", str(tasks), "--vendored", str(vendored), "--gaps", str(gaps), "--ownership", str(ownership)]
    assert gen.main(common) == 0
    argv = ["--repo", str(repo.root), "--base", upstream, "--exceptions", str(exceptions), *common]
    assert check_changes.main(argv) == 0
    repo.commit("bad", {"web/a.js": "\n"})
    assert check_changes.main(argv) == 1
    assert "(bad): no `Task: 02#<n>` trailer" in capsys.readouterr().out
    tasks.write_text(tasks.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
    assert check_changes.main(argv) == 1
    assert "[generated] tasks.yaml: digest" in capsys.readouterr().out


def test_the_parser_agrees_with_git_on_planted_commits(history):
    repo = history[0]
    messages = ["a\n\nTask: 02#5", "b\n\nbody\n\nTask: 02#5\nCo-Authored-By: X <x@y>", "c no trailer",
                "d\n\nTask: 02#5\nTask: 02#8", "e\n\nTask: 02#5\n(cherry picked from commit 1234567)"]
    for message in messages:
        sha = repo.commit(message, {})
        by_git = tuple(v.strip() for v in repo.git(
            "log", "-1", "--format=%(trailers:key=Task,valueonly,separator=%x1d)", sha).split("\x1d") if v.strip())
        assert t.parse_trailers(repo.git("log", "-1", "--format=%B", sha)) == by_git, message


def test_non_ascii_paths_are_matched_unquoted(history, planted):
    history[0].commit("unicode\n\nTask: 02#5", {"host/host-store/caf\u00e9.rs": "\n"})
    assert _run(history, planted)[0] == []


def test_a_bump_without_contract_tests_fails_once(history, planted):
    repo, _, base, _ = history
    repo.commit("bump, no tests\n\nTask: 02#4", {"contract/host/schemas/events/a.json": '{"a": 1}\n',
                                                 "contract/host/VERSION": "atrium-host/1.1\n"})
    found, _ = _run(history, planted, base=base)
    assert len(found) == 1 and "updates no contract tests under contract/host/conformance/" in found[0]


@pytest.mark.parametrize("path", ["contract/host/policy.schema.json", "contract/host/export/log.schema.json",
                                  "contract/launcher/launcher-pipe-1.schema.json"])
def test_other_schema_files_need_a_bump_too(history, planted, path):
    repo, _, base, _ = history
    tests = "contract/launcher/tests/t.py" if "launcher" in path else "contract/host/conformance/t.py"
    repo.commit("schema\n\nTask: 02#4", {path: '{"z": 1}\n', tests: "pass\n"})
    found, _ = _run(history, planted, base=base)
    assert len(found) == 1 and f"`{path}` changes" in found[0] and "without a version bump" in found[0]


def test_the_real_02_33_amendment_is_checked_not_skipped():
    """bf5820b5a (02#33) passes because its CHANGELOG adds a 1.0 amendment entry: with that changelog
    hidden, the same range fails once per schema path it changes."""
    repo = t.REPO
    if t.git(repo, "cat-file", "-e", "bf5820b5a^{commit}", missing_ok=True) is None:
        pytest.skip("bf5820b5a is not in this clone")
    commits = t.read_commits(repo, "2bf70c4f9", "bf5820b5a", None)
    tasks = tomllib.loads(t.OWNERSHIP_FILE.read_text(encoding="utf-8"))["tasks"]
    assert contracts.check_contracts(repo, "2bf70c4f9", "bf5820b5a", commits, tasks, {}) == []
    host = contracts.CONTRACTS[0]
    hidden = contracts.Contract(host.name, host.root, host.schemas, host.version_file, "contract/host/NONE.md",
                        host.tests)
    found = contracts.check_contracts(repo, "2bf70c4f9", "bf5820b5a", commits, tasks, {}, (hidden,))
    schema_paths = [p for c in commits for p in c.paths if any(t.covers(s, p) for s in host.schemas)]
    assert schema_paths and len(found) == len(schema_paths)
    assert all("without a version bump" in f for f in found)


def test_a_deleted_version_file_is_not_a_bump(history, planted):
    repo, _, base, _ = history
    repo.commit("drop version\n\nTask: 02#4", {"contract/host/schemas/events/a.json": '{"d": 1}\n',
                                               "contract/host/VERSION": None,
                                               "contract/host/conformance/tests/test_a.py": "z = 1\n"})
    found, _ = _run(history, planted, base=base)
    assert len(found) == 1 and "without a version bump" in found[0]


def test_an_exception_naming_no_commit_in_the_repo_fails(history):
    repo, _, base, _ = history
    assert t.check_exceptions({"commit": [{"sha": base, "waives": ["scope"], "decision": "D"}]},
                              repo.root) == []
    missing = {"commit": [{"sha": "1" * 40, "waives": ["scope"], "decision": "D"}]}
    found = t.check_exceptions(missing, repo.root)
    assert found == ["exceptions.toml: 1111111111 is not a commit in this repository"]
