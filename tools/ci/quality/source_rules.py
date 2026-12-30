"""The 02#32 lints that read Rust source as text: file length, logging and reason codes on errors.

Each rule works on one host crate's `.rs` files, scanned by rust_text.py (comments never count; string
contents count only where a rule reads literals).
- file-length: a file over [limits] max_file_lines physical lines fails, at the first line past the limit.
- logging: `print!`, `println!`, `eprint!`, `eprintln!` only in quality.toml [logging] cli_output files (the
  command line's own output); `dbg!` nowhere; the logging crates ([logging] logging_crates, e.g. `log::`,
  `tracing::`, `use tracing`, `extern crate log`) only inside the [logging] logging_module crates.
- error-reason-code: a `pub` enum or struct named `Error` or `*Error` needs, in the same crate, an `impl` of that name with
  `fn reason_code(&self) -> &'static str`; each string literal in that fn's body must be a reason code of 05
  (codes.json plus the pending overlay); and an `error[<code>]` inside a string literal must name one. A
  `{CONST}` placeholder there is resolved through a `const CONST: &str = "..."` of the same crate.
Limits (text, not types): an error type defined by a macro, or a reason_code fn that returns a const or a call
instead of a literal, is not followed; `error[{name}]` with a lowercase or positional placeholder is skipped
(its value is only known at run time); bare `info!`/`warn!` imported with a glob from another crate are not
seen, only the `use` or path that brings the logging crate in; `writeln!(std::io::stderr(), ..)` is not seen;
two error types of the same name in one crate share whichever impl provides reason_code.
"""

from __future__ import annotations

import re
from pathlib import Path

from quality_common import Finding
from rust_text import Literal, block_end, line_of, scan

PRINTS = re.compile(r"\b(e?print(?:ln)?|dbg)!")
# An allow attribute that would switch the lints off: clippy's function length is forbidden on the command line,
# and these broad groups are refused here.
LINT_OFF = re.compile(r"#!?\[\s*allow\s*\([^\]]*\b(warnings|clippy::all|clippy::too_many_lines)\b")
ERROR_TYPE = re.compile(r"\bpub(?:\s*\([^)]*\))?\s+(?:enum|struct)\s+((?:[A-Z]\w*)?Error)\b")
IMPL = re.compile(r"\bimpl\b(?:\s*<[^{;]*?>)?\s+(?:[\w:<>, ']+?\s+for\s+)?(?:[\w:]+::)?(\w+)\b[^{;]*\{")
REASON_FN = re.compile(r"\bfn\s+reason_code\s*\(\s*&\s*self\s*\)\s*->\s*&\s*'static\s+str\s*\{")
CONST_STR = re.compile(r'\bconst\s+([A-Z][A-Z0-9_]*)\s*:\s*&\s*(?:\'static\s+)?str\s*=\s*"')
ERROR_TAG = re.compile(r"(?<!\{)error\[([^\]\s]*)\]")
CONST_NAME = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")


def file_length(rel: str, text: str, limit: int) -> list[Finding]:
    # Count newline characters only: str.splitlines() also splits on form feeds and Unicode separators.
    count = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
    return [Finding(rel, limit + 1, "file-length", f"{count} lines; the limit is {limit}")] if count > limit else []


def lint_off_findings(rel: str, masked: str) -> list[Finding]:
    return [Finding(rel, masked.count("\n", 0, m.start()) + 1, "lint-off", f"allow({m.group(1)}) switches a lint off")
            for m in LINT_OFF.finditer(masked)]


def logging_pattern(crates: list[str]) -> re.Pattern[str]:
    names = "|".join(sorted({re.escape(name.replace("-", "_")) for name in crates}))
    return re.compile(rf"(?<![\w:])(?:::)?(?:{names})::|\buse\s+(?:::)?(?:{names})\b|\bextern\s+crate\s+(?:{names})\b")


def logging_findings(rel: str, masked: str, settings: dict) -> list[Finding]:
    """Prints outside the command-line output files, dbg! anywhere, logging crates outside the logging module."""
    found, cli = [], rel in settings["cli_output"]
    for match in PRINTS.finditer(masked):
        if match.group(1) == "dbg":
            found.append(Finding(rel, line_of(masked, match.start()), "logging", "`dbg!` is never allowed"))
        elif not cli:
            found.append(Finding(rel, line_of(masked, match.start()), "logging",
                                 f"`{match.group(1)}!` outside the command-line output files of quality.toml; "
                                 "log through the host's logging module"))
    if not any(rel.startswith(root) for root in settings["logging_module"]):
        modules = ", ".join(settings["logging_module"])
        for match in logging_pattern(settings["logging_crates"]).finditer(masked):
            found.append(Finding(rel, line_of(masked, match.start()), "logging",
                                 f"`{match.group(0).strip()}` outside the logging module ({modules})"))
    return found


def _literals_in(literals: list[Literal], start: int, end: int) -> list[Literal]:
    return [literal for literal in literals if start <= literal.start < end]


def _consts(text: str, masked: str, literals: list[Literal]) -> dict[str, str]:
    """`const NAME: &str = "value"` items of one file (not inside comments)."""
    starts = {literal.start: literal.value for literal in literals}
    return {match.group(1): starts[match.end()] for match in CONST_STR.finditer(masked)
            if match.end() in starts and text[match.start()] == "c"}


def _tag_problem(tag: str, consts: dict[str, str], codes: frozenset[str]) -> str | None:
    """Why the code inside `error[...]` is not a reason code, or None when it is (or is a run-time value)."""
    if "{" in tag:
        name = CONST_NAME.fullmatch(tag)
        if name is None:
            return None  # a lowercase or positional placeholder: known only at run time (a documented limit)
        if name.group(1) not in consts:
            return f"`error[{tag}]` names a constant that no `const {name.group(1)}: &str` of the crate defines"
        tag = consts[name.group(1)]
    return None if tag in codes else f"`error[{tag}]`: `{tag}` is not a reason code of 05 (codes.json)"


class CrateSources:
    """One host crate's `.rs` files: the text, the scanned text and the string literals of each."""

    def __init__(self, repo: Path, files: list[str]):
        self.texts = {rel: (repo / rel).read_text(encoding="utf-8") for rel in files}
        self.scanned = {rel: scan(text) for rel, text in self.texts.items()}
        self.consts: dict[str, str] = {}
        for rel, (masked, literals) in self.scanned.items():
            self.consts.update(_consts(self.texts[rel], masked, literals))

    def error_types(self) -> list[tuple[str, str, int]]:
        return [(match.group(1), rel, line_of(masked, match.start()))
                for rel, (masked, _) in self.scanned.items() for match in ERROR_TYPE.finditer(masked)]

    def reason_fns(self, codes: frozenset[str]) -> tuple[set[str], list[Finding]]:
        """Type names with an impl providing reason_code, and the bad literals those fns return."""
        coded, found = set(), []
        for rel, (masked, literals) in self.scanned.items():
            for impl in IMPL.finditer(masked):
                body_end = block_end(masked, impl.end() - 1)
                for fn in REASON_FN.finditer(masked, impl.end(), body_end):
                    coded.add(impl.group(1))
                    found += [Finding(rel, line_of(masked, literal.start), "error-reason-code",
                                      f"reason_code returns `{literal.value}`, not a reason code of 05 (codes.json)")
                              for literal in _literals_in(literals, fn.end(), block_end(masked, fn.end() - 1))
                              if literal.value not in codes]
        return coded, found

    def reason_code_findings(self, codes: frozenset[str]) -> list[Finding]:
        coded, found = self.reason_fns(codes)
        found += [Finding(rel, line, "error-reason-code",
                          f"`{name}` has no `fn reason_code(&self) -> &'static str` in an impl of this crate")
                  for name, rel, line in self.error_types() if name not in coded]
        for rel, (masked, literals) in self.scanned.items():
            for literal in literals:
                for tag in ERROR_TAG.finditer(literal.value):
                    if problem := _tag_problem(tag.group(1), self.consts, codes):
                        found.append(Finding(rel, line_of(masked, literal.start + tag.start()),
                                             "error-reason-code", problem))
        return found


def crate_findings(repo: Path, files: list[str], codes: frozenset[str], config: dict) -> list[Finding]:
    """Every source rule on one crate's files."""
    sources = CrateSources(repo, files)
    found = sources.reason_code_findings(codes)
    for rel, text in sources.texts.items():
        found += file_length(rel, text, config["limits"]["max_file_lines"])
        found += logging_findings(rel, sources.scanned[rel][0], config["logging"])
        found += lint_off_findings(rel, sources.scanned[rel][0])
    return found
