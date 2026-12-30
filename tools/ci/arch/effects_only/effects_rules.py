"""The call-site rules of the 02#31 effects-only check, over one Rust file or one Cargo.toml.

Rule R6: every external side effect goes through the effects ledger; on the host, only the effect executor
(host/host-effects/, D-IMP-71) calls the code host. A call site is one of three kinds:
- git-push: `git push` run as a process. A `Command::new(..)` (std or tokio, by any path or `use .. as` alias)
  whose program is git (a "git" literal or path in its argument, or a const/static/let bound to one), with an exact
  "push" literal among the arguments of its builder chain, or of a later `<name>.arg(s)(..)` on the name the
  builder was bound to (`let mut cmd = Command::new("git");`), up to the end of the enclosing block. A "push"
  right after a "stash" literal is `git stash push`, which is not a push. Any program whose
  arguments hold a literal like "git push" or "git -C dir push" (`sh -c "git push"`) counts too.
  git2 or gix: a two-argument `.push(refspecs, options)` on a receiver whose name has "remote" in it (Vec::push
  takes one argument), `Remote::push(`, `PushOptions::new(` and, in a file that names gix, `Direction::Push`.
- code-host-cli: the GitHub or GitLab CLI, gh or glab, run as a process with any subcommand: a `Command::new(..)`
  whose program is one of them, found as git's is (a literal, a path, or a const/static/let bound to one).
- code-host-api: a string literal of a code host's HTTP API (api.github.com, a GitHub or GitLab REST path).
- client-crate: the octocrab or gitlab crate used from code (`use octocrab`, `octocrab::..`) or declared as a
  dependency of the crate's Cargo.toml (any dependency table, renames included).
Comments and doc comments never count: rust_text blanks them before any rule looks.
"""

from __future__ import annotations

import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "quality"))
import rust_text  # noqa: E402  (02#32's lexer, read-only: comments and literals told apart from code)

EXECUTOR = "host/host-effects/"
CLIENT_CRATES = ("octocrab", "gitlab")
DEP_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")
CLIS = ("gh", "glab")
PROGRAMS = ("git", *CLIS)
WHAT = {"git-push": "git push", "code-host-api": "code-host API call"}

COMMAND_NEW = re.compile(r"(?<![\w:])(?:::\s*)?(?:[A-Za-z_]\w*\s*::\s*)*(\w+)\s*::\s*new\s*\(")
COMMAND_ALIAS = re.compile(r"\bCommand\s+as\s+(\w+)")
BINDING = re.compile(r"\blet\s+(?:mut\s+)?(\w+)\s*(?::[^=;]*)?=\s*$")
NAMED_LITERAL = re.compile(r"\b(?:const|static|let)\s+(?:mut\s+)?(\w+)\s*(?::[^=;]*)?=\s*$")
SHELL_PUSH = re.compile(r"\bgit(?:\s+-\S+(?:\s+[^\s-]\S*)?)*\s+push\b")
REMOTE_PUSH = re.compile(r"\.\s*push\s*\(")
GIT2_PUSH = re.compile(r"(?<![\w])(?:Remote\s*::\s*push|PushOptions\s*::\s*new)\s*\(")
GIX_PUSH = re.compile(r"\bDirection\s*::\s*Push\b")
CLIENT_USE = re.compile(r"(?<![\w:])(?:use\s+|extern\s+crate\s+|::\s*)?(octocrab|gitlab)\s*::|"
                        r"\b(?:use|extern\s+crate)\s+(octocrab|gitlab)\b")
API_PATTERNS = (("api.github.com",), ("/repos/", "/pulls"), ("/merge_requests",), ("/issues/", "/comments"),
                ("/actions/runs/", "/rerun"), ("/api/v4/projects",), ("/pipelines/", "/retry"))
OPEN, CLOSE = "([{", ")]}"


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    line: int
    kind: str  # git-push, code-host-cli, code-host-api or client-crate
    detail: str = ""

    def message(self) -> str:
        noun = "CLI" if self.kind == "code-host-cli" else "client crate"
        what = WHAT.get(self.kind) or f"code-host {noun} `{self.detail}`"
        return (f"{self.path}:{self.line}: {what} outside the effect executor (R6, 02#31): "
                f"only {EXECUTOR} may call the code host")


@dataclass(frozen=True)
class Source:
    text: str
    masked: str
    literals: tuple[rust_text.Literal, ...]

    def within(self, start: int, end: int) -> list[rust_text.Literal]:
        return [lit for lit in self.literals if start <= lit.start < end]

    def line(self, offset: int) -> int:
        return rust_text.line_of(self.text, offset)


def span_end(masked: str, start: int, stop_at_semicolon: bool = True) -> int:
    """The end of the expression starting at `start`: a `;` at its own depth, or the bracket closing it."""
    depth = 0
    for index in range(start, len(masked)):
        char = masked[index]
        if char in OPEN:
            depth += 1
        elif char in CLOSE:
            depth -= 1
            if depth < 0:
                return index
        elif char == ";" and depth == 0 and stop_at_semicolon:
            return index
    return len(masked)


def program_of(value: str) -> str | None:
    """git, gh or glab when a literal names that program, bare or as a path (`/usr/bin/git`, `gh.exe`)."""
    base = value.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")
    return base if base in PROGRAMS else None


def program_names(src: Source) -> dict[str, str]:
    """{name: program} for each const, static or let bound straight to a git, gh or glab literal."""
    names = {}
    for lit in src.literals:
        if not (program := program_of(lit.value)):
            continue
        if match := NAMED_LITERAL.search(src.masked, max(0, lit.start - 300), lit.start - 1):
            names[match.group(1)] = program
    return names


def command_program(src: Source, open_paren: int, names: dict[str, str]) -> str | None:
    """The program a `Command::new(` runs, when it is git, gh or glab: a literal in its argument, or a name."""
    close = span_end(src.masked, open_paren + 1)
    for lit in src.within(open_paren, close):
        if program := program_of(lit.value):
            return program
    name = re.match(r"\w*", src.masked[open_paren + 1:close].strip().lstrip("&").strip()).group(0)
    return names.get(name)


def push_offset(src: Source, chains: list[tuple[int, int]], git: bool) -> int | None:
    """The offset of the literal that makes the chains (one builder) run `git push`, if they do."""
    literals = [lit for start, end in chains for lit in src.within(start, end)]
    for index, lit in enumerate(literals):
        if git and lit.value == "push" and (index == 0 or literals[index - 1].value != "stash"):
            return lit.start
    for lit in literals:
        if SHELL_PUSH.search(lit.value):
            return lit.start
    return None


def bound_uses(src: Source, name: str, after: int) -> list[tuple[int, int]]:
    """The statements calling a method on `<name>` (`cmd.arg(..)`, `cmd.current_dir(d).args(..)`) from `after`
    to the end of the enclosing block."""
    block = span_end(src.masked, after, stop_at_semicolon=False)
    pattern = re.compile(rf"(?<![\w.]){re.escape(name)}\s*\.\s*\w+\s*\(")
    return [(m.start(), span_end(src.masked, m.start())) for m in pattern.finditer(src.masked, after, block)]


def command_calls(src: Source, aliases: set[str]) -> list[tuple[int, str, str]]:
    """(offset, kind, program) of each `Command` that runs `git push`, or runs gh or glab at all."""
    names, found = program_names(src), []
    for match in COMMAND_NEW.finditer(src.masked):
        if match.group(1) not in aliases:
            continue
        program = command_program(src, match.end() - 1, names)
        if program in CLIS:
            found.append((match.start(), "code-host-cli", program))
            continue
        end = span_end(src.masked, match.start())
        chains = [(match.start(), end)]
        if binding := BINDING.search(src.masked, max(0, match.start() - 300), match.start()):
            chains += bound_uses(src, binding.group(1), end)
        if (offset := push_offset(src, chains, program == "git")) is not None:
            found.append((offset, "git-push", ""))
    return found


def receiver_name(masked: str, dot: int) -> str:
    """The name the `.push` at `dot` is called on: `remote`, `self.remote`, `repo.find_remote(..)?` -> find_remote."""
    index = dot
    while index > 0 and masked[index - 1] in " \t\n?":
        index -= 1
    if index > 0 and masked[index - 1] == ")":
        depth = 0
        while index > 0:
            index -= 1
            depth += {")": 1, "(": -1}.get(masked[index], 0)
            if depth == 0:
                break
    match = re.search(r"(\w+)\s*$", masked[:index])
    return match.group(1) if match else ""


def top_level_args(masked: str, open_paren: int) -> int:
    close = span_end(masked, open_paren + 1)
    inner = masked[open_paren + 1:close]
    if not inner.strip():
        return 0
    depth, count = 0, 1
    for char in inner:
        depth += 1 if char in OPEN else -1 if char in CLOSE else 0
        count += char == "," and depth == 0
    return count - (inner.rstrip().endswith(",") and depth == 0)


def library_pushes(src: Source) -> list[int]:
    found = [m.start() for m in GIT2_PUSH.finditer(src.masked)]
    if re.search(r"\bgix\b", src.masked):
        found += [m.start() for m in GIX_PUSH.finditer(src.masked)]
    for match in REMOTE_PUSH.finditer(src.masked):
        name = receiver_name(src.masked, match.start()).lower()
        if "remote" in name and top_level_args(src.masked, match.end() - 1) == 2:
            found.append(match.start())
    return found


def rust_findings(rel: str, text: str) -> list[Finding]:
    masked, literals = rust_text.scan(text)
    src = Source(text, masked, tuple(literals))
    aliases = {"Command"} | set(COMMAND_ALIAS.findall(masked))
    found = [Finding(rel, src.line(at), kind, program) for at, kind, program in command_calls(src, aliases)]
    found += [Finding(rel, src.line(at), "git-push") for at in library_pushes(src)]
    for lit in src.literals:
        if any(all(part in lit.value for part in parts) for parts in API_PATTERNS):
            found.append(Finding(rel, src.line(lit.start), "code-host-api"))
    for match in CLIENT_USE.finditer(masked):
        found.append(Finding(rel, src.line(match.start()), "client-crate", match.group(1) or match.group(2)))
    return sorted(set(found))


def manifest_tables(manifest: dict) -> list[dict]:
    tables = [manifest.get(name, {}) for name in DEP_TABLES]
    for target in manifest.get("target", {}).values():
        tables += [target.get(name, {}) for name in DEP_TABLES]
    return tables


def manifest_findings(rel: str, text: str) -> list[Finding]:
    """A dependency on a code-host client crate, by its key or its `package = ".."` rename."""
    found = []
    for table in manifest_tables(tomllib.loads(text)):
        for key, spec in table.items():
            crate = spec.get("package", key) if isinstance(spec, dict) else key
            if crate in CLIENT_CRATES:
                found.append(Finding(rel, dependency_line(text, key), "client-crate", crate))
    return sorted(set(found))


def dependency_line(text: str, key: str) -> int:
    pattern = re.compile(rf"^[ \t]*(?:{re.escape(key)}[ \t]*[.=]|\[[^\]]*\.{re.escape(key)}\])", re.MULTILINE)
    match = pattern.search(text)
    return text.count("\n", 0, match.start()) + 1 if match else 1
