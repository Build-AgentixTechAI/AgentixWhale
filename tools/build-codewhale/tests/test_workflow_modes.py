"""The 02#2 workflow's dispatch modes: each mode runs exactly one job, and push/PR runs none of them."""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "buildx-codewhale-patches.yml"
PUSH_ONLY = "${{ github.event_name != 'workflow_dispatch' }}"


def _jobs() -> dict[str, str]:
    text = WORKFLOW.read_text()
    body = "\n".join(line for line in text[text.index("\njobs:\n"):].splitlines() if not line.startswith("  #"))
    parts = re.split(r"\n  ([a-z][a-z-]*):\n", body)[1:]
    return dict(zip(parts[::2], parts[1::2], strict=True))


def _condition(job: str) -> str:
    found = re.search(r"^    if: (.+)$", job, re.M)
    assert found, job[:200]
    return found.group(1)


def test_every_dispatch_mode_selects_exactly_one_job_and_push_runs_only_the_push_jobs():
    text = WORKFLOW.read_text()
    options = re.search(r"options: \[(.+)\]", text).group(1).split(", ")
    assert options == ["acceptance", "egress", "egress-preflight", "windows-job"]
    jobs = {name: _condition(job) for name, job in _jobs().items()}
    assert [name for name, cond in jobs.items() if cond == PUSH_ONLY] == ["patches", "windows-compile"]
    for mode in options:
        selected = [name for name, cond in jobs.items()
                    if cond == f"${{{{ github.event_name == 'workflow_dispatch' && inputs.mode == '{mode}' }}}}"]
        assert selected == [mode], (mode, selected)
    assert set(jobs) == {"patches", "windows-compile", *options}


def test_the_windows_job_runs_only_the_contained_runner_test_on_windows():
    job = _jobs()["windows-job"]
    assert "runs-on: windows-latest" in job and "persist-credentials: false" in job
    runs = re.findall(r"^\s+run: (.+)$", job, re.M)
    assert runs == ["cargo test -p codewhale-runtime --locked --lib process_tree::windows_tests -- --test-threads=1"]
    assert "secrets." not in job and "permissions:" not in job


def test_the_push_time_windows_compile_job_does_not_run_the_contained_runner_test():
    assert "windows_tests" not in _jobs()["windows-compile"]
