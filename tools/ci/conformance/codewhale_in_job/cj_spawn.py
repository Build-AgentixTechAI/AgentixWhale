"""The spawn rule of 02#29 (R5): only host/host-session/ starts buildx-engine(.exe), and nothing in host/ starts
the upstream `codewhale` binary by name.

Rust is read as text with tools/ci/quality/rust_text.py (comments and string contents blanked, offsets kept), so
a name in a comment, a doc comment, a `#[doc = ".."]` attribute or a log string is not a spawn. A string literal
is a program when, in the code around it, it is:
- the argument of `Command::new(..)` (any path: std::process, tokio::process, or a `use .. Command as X` /
  `type X = ..Command` alias), also through `Path::new`, `PathBuf::from`, `OsStr::new`, `OsString::from`,
  `String::from` or `format!`; a literal containing `buildx-engine` there is flagged;
- the argument of `.join(..)` or `.with_file_name(..)` (an executable path being built);
- bound by `const`, `static` or `let` (with the same wrappers), when the text is a program name: `buildx-engine`
  or `buildx-engine.exe`, alone or at the end of a path. A `codewhale` binding is flagged where the bound name
  is then used as a program (`Command::new(NAME)`, `.join(NAME)`), since `"codewhale"` is also the product name.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[2] / "quality"))
import rust_text  # noqa: E402  (tools/ci/quality/rust_text.py, used read-only)

ENGINE = "buildx-engine"
CODEWHALE = "codewhale"
PROGRAM = {
    ENGINE: re.compile(r"(?:^|[/\\])buildx-engine(?:\.exe)?$"),
    CODEWHALE: re.compile(r"(?:^|[/\\])codewhale(?:\.exe)?$"),
}
WRAPPER = re.compile(r"(?:\b(?:Path|PathBuf|OsStr|OsString|String)\s*::\s*(?:new|from)\s*\(|\bformat!\s*\()\s*&?\s*$")
PATH_CALL = re.compile(r"\.\s*(?:join|with_file_name)\s*\(\s*$")
ASSIGN = re.compile(r"(?<![=!<>+\-*/%&|^])=\s*$")
BINDING = re.compile(r"^\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\s*\([^)]*\))?\s+)?(?:const|static|let)\s+(?:mut\s+)?(\w+)\b")
ALIASES = (re.compile(r"\bCommand\s+as\s+(\w+)"), re.compile(r"\btype\s+(\w+)\s*=\s*[\w:]*\bCommand\s*;"))


def command_names(masked: str) -> list[str]:
    names = {"Command"}
    for pattern in ALIASES:
        names.update(pattern.findall(masked))
    return sorted(names)


def _quote_start(masked: str, content_start: int) -> int:
    """The offset of the literal's first character, prefix included (`"`, `r#"`, `b"`, `br"`)."""
    index = content_start - 1
    while index > 0 and masked[index - 1] == "#":
        index -= 1
    if index > 0 and masked[index - 1] == "r":
        index -= 1
    if index > 0 and masked[index - 1] in "bc":
        index -= 1
    return index


def context(masked: str, content_start: int, names: list[str]) -> tuple[str, str | None]:
    """Where the literal stands: ("command", None), ("path", None), ("binding", name) or ("other", None)."""
    before = masked[:_quote_start(masked, content_start)].rstrip()
    before = before[:-1].rstrip() if before.endswith("&") else before
    while wrapper := WRAPPER.search(before):
        before = before[:wrapper.start()].rstrip()
    if re.search(r"\b(?:%s)\s*::\s*new\s*\(\s*$" % "|".join(map(re.escape, names)), before):
        return "command", None
    if PATH_CALL.search(before):
        return "path", None
    if ASSIGN.search(before):
        head = before[:-1]
        segment = head[max(head.rfind(";"), head.rfind("{"), head.rfind("}")) + 1:]
        if binding := BINDING.match(segment):
            return "binding", binding.group(1)
    return "other", None


def _program_of(value: str, where: str, full: bool) -> str | None:
    """Which program a literal in position `where` starts, or None."""
    if where in ("command", "path") and ENGINE in value:
        return ENGINE
    if not full:
        return None
    for program, pattern in PROGRAM.items():
        if pattern.search(value) and (where in ("command", "path") or (where == "binding" and program == ENGINE)):
            return program
    return None


def _uses(masked: str, name: str, names: list[str]) -> list[int]:
    """Offsets where a bound name is used as a program: Command::new(NAME), .join(NAME), also through a wrapper
    or a path (`consts::NAME`)."""
    head = r"(?:\b(?:%s)\s*::\s*new|\.\s*(?:join|with_file_name))\s*\(\s*&?\s*" % "|".join(map(re.escape, names))
    wrap = r"(?:(?:Path|PathBuf|OsStr|OsString|String)\s*::\s*(?:new|from)\s*\(\s*&?\s*)?"
    pattern = re.compile(head + wrap + r"(?:\w+\s*::\s*)*(" + re.escape(name) + r")\b(?!\s*[(!:])")
    return [match.start(1) for match in pattern.finditer(masked)]


def file_findings(text: str, full: bool = True) -> list[tuple[int, str]]:
    """(line, program) for each spawn of buildx-engine or codewhale in one file. `full` is the host/ scan
    (every rule); otherwise only a `buildx-engine` literal passed to Command::new or .join is looked for."""
    if ENGINE not in text and (not full or CODEWHALE not in text):
        return []
    masked, literals = rust_text.scan(text)
    names = command_names(masked)
    found: set[tuple[int, str]] = set()
    for literal in literals:
        where, bound = context(masked, literal.start, names)
        program = _program_of(literal.value, where, full)
        if program is None and full and where == "binding" and PROGRAM[CODEWHALE].search(literal.value):
            program = CODEWHALE  # reported only where the name is used as a program, below
        if program is None:
            continue
        if where != "binding" or program == ENGINE:
            found.add((rust_text.line_of(text, literal.start), program))
        if bound:
            found.update((rust_text.line_of(text, offset), program) for offset in _uses(masked, bound, names))
    return sorted(found)
