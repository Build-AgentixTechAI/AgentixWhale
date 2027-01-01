"""The 02#32 lints that run cargo tools over the host crates: clippy and machete.

- clippy: `cargo clippy -p <crate> --all-targets --locked -- -D warnings -W clippy::too_many_lines` with
  CLIPPY_CONF_DIR set to this folder, whose clippy.toml sets too-many-lines-threshold = 80 (verified to be
  honoured with toolchain 1.100.0). Each diagnostic becomes a finding at its primary span; too_many_lines is
  reported as `function-length`, any other lint as `clippy`.
- machete: `cargo machete <crate folders>` (or the binary in $CARGO_MACHETE); each unused dependency is a
  finding at its line in the crate's Cargo.toml (`unused-dependency`). Machete reads source text, so a
  dependency used only through a macro of another crate can be a false positive: the crate then lists it under
  [package.metadata.cargo-machete] ignored, with its reason in deps.toml.
A tool that is missing or fails without a diagnostic is a finding too, so the lint never passes silently.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from quality_common import DEP_SECTIONS, Finding, key_line

MACHETE_CRATE = re.compile(r"^(\S+) -- (.+Cargo\.toml):$")


def _rel(repo: Path, path: str) -> str:
    full = Path(path) if Path(path).is_absolute() else repo / path
    try:
        return full.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def clippy_messages(repo: Path, stdout: str) -> list[Finding]:
    """Findings from cargo's JSON messages: errors and warnings with a primary span."""
    found = []
    for row in stdout.splitlines():
        message = json.loads(row).get("message") if row.startswith("{") else None
        if not message or message.get("level") not in ("error", "warning"):
            continue
        span = next((s for s in message.get("spans", []) if s.get("is_primary")), None)
        if span is None:
            continue
        code = (message.get("code") or {}).get("code") or ""
        rule = "function-length" if code == "clippy::too_many_lines" else "clippy"
        found.append(Finding(_rel(repo, span["file_name"]), span["line_start"], rule,
                             f"{message['message']} [{code or 'rustc'}]"))
    return found


def run_clippy(repo: Path, folder: str, package: str, conf_dir: Path, locked: bool = True) -> list[Finding]:
    command = ["cargo", "clippy", "-p", package, "--all-targets", "--message-format=json"]
    command += ["--locked"] if locked else []
    command += ["--", "-D", "warnings", "-F", "clippy::too_many_lines"]
    env = {**os.environ, "CLIPPY_CONF_DIR": str(conf_dir.resolve())}
    if shutil.which("cargo") is None:
        return [Finding(f"{folder}/Cargo.toml", 1, "clippy", "cargo is not installed")]
    result = subprocess.run(command, cwd=repo, env=env, capture_output=True, text=True, check=False)
    found = sorted(set(clippy_messages(repo, result.stdout)))  # --all-targets reports a lib's lint twice
    if result.returncode != 0 and not found:
        tail = " ".join(result.stderr.strip().splitlines()[-3:])
        found.append(Finding(f"{folder}/Cargo.toml", 1, "clippy", f"cargo clippy failed: {tail}"))
    return found


def machete_command() -> list[str] | None:
    if binary := os.environ.get("CARGO_MACHETE") or shutil.which("cargo-machete"):
        return [binary]
    return None


def machete_findings(repo: Path, stdout: str) -> list[Finding]:
    """Findings from machete's text report: `<package> -- <path>/Cargo.toml:` then one tab-indented name a line."""
    found, manifest, text = [], None, ""
    for row in stdout.splitlines():
        if match := MACHETE_CRATE.match(row.strip()):
            manifest = _rel(repo, match.group(2))
            text = (repo / manifest).read_text(encoding="utf-8")
        elif manifest and row.startswith("\t") and row.strip():
            name = row.strip().split()[0]
            found.append(Finding(manifest, key_line(text, name, DEP_SECTIONS), "unused-dependency",
                                 f"`{name}` is declared but no source of the crate uses it (cargo machete)"))
        elif not row.strip():
            manifest = None
    return found


def run_machete(repo: Path, folders: list[str]) -> list[Finding]:
    command = machete_command()
    if command is None:
        return [Finding(f"{folders[0]}/Cargo.toml", 1, "unused-dependency",
                        "cargo-machete is not installed (CI pins it in buildx-quality.yml)")]
    result = subprocess.run(command + folders, cwd=repo, capture_output=True, text=True, check=False)
    found = machete_findings(repo, result.stdout)
    if result.returncode not in (0, 1) or (result.returncode == 1 and not found):
        tail = " ".join((result.stderr or result.stdout).strip().splitlines()[-3:])
        found.append(Finding(f"{folders[0]}/Cargo.toml", 1, "unused-dependency", f"cargo machete failed: {tail}"))
    return found


def cargo_findings(repo: Path, crates: dict[str, str], conf_dir: Path, locked: bool = True) -> list[Finding]:
    found = []
    for folder, package in crates.items():
        found += run_clippy(repo, folder, package, conf_dir, locked)
    return found + (run_machete(repo, list(crates)) if crates else [])
