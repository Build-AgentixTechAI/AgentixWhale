"""The upstream half of the drift test (02#2; 02 §2.2): the fields of Codewhale's `EngineConfig`.

The worker builds `EngineConfig` with its own builder, copied from upstream; the drift test fails when a field
is added, removed or retyped without a matching builder line. The builder is the worker's (02#12), so until it
exists this check pins the field list itself: `engine/engine-config.fields` records `<name>: <type>` for every
field of `pub struct EngineConfig` in `crates/engine/src/core/engine.rs`, and `check` fails on any field added,
removed or retyped against it. A move of the pin (or a patch that changes the struct) updates the record in the
same change, where review sees it.

The reader is a small brace- and bracket-aware scanner over the struct body, not a Rust parser: it skips
comments and attributes and reads `[pub] name: Type,` with nested `<>`, `()` and `[]`. Anything it cannot read
(a struct it cannot find, a field without a type, an unterminated body) is a finding, never an empty pass.
"""

from __future__ import annotations

import re
from pathlib import Path

SOURCE = Path("crates/engine/src/core/engine.rs")
RECORD = Path("engine/engine-config.fields")
STRUCT = re.compile(r"^pub struct EngineConfig\s*\{", re.MULTILINE)
FIELD = re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+)$", re.DOTALL)


def _strip_comments(text: str) -> str:
    """The text without `//` and (nested) `/* */` comments, and with every string literal emptied."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            if depth:
                raise ValueError(f"{SOURCE}: unterminated block comment")
            out.append(" ")
        elif text[i] == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append('""')  # contents never matter for a field's name or type
            i = j + 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _body(source: str) -> str:
    match = STRUCT.search(source)
    if not match:
        raise ValueError(f"{SOURCE}: no `pub struct EngineConfig {{`")
    depth, start = 1, match.end()
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index]
    raise ValueError(f"{SOURCE}: `EngineConfig` body is not terminated")


def _split_fields(body: str) -> list[str]:
    parts, depth, current = [], 0, []
    for index, char in enumerate(body):
        if char in "<([":
            depth += 1
        elif char in ">)]" and not (char == ">" and index and body[index - 1] == "-"):  # `->` is no bracket
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def fields(source: str) -> list[tuple[str, str]]:
    """(name, type) of every field of `EngineConfig`, in declaration order, types with whitespace collapsed."""
    body = _body(_strip_comments(source))
    body = re.sub(r"#\[[^\]]*(?:\[[^\]]*\][^\]]*)*\]", " ", body)
    result = []
    for part in _split_fields(body):
        text = " ".join(part.split())
        if not text:
            continue
        match = FIELD.match(text)
        if not match:
            raise ValueError(f"{SOURCE}: cannot read the field {text!r} of EngineConfig")
        name, typ = match.group(1), re.sub(r"\s*([<>(),\[\]:&])\s*", r"\1", match.group(2)).strip()
        result.append((name, typ))
    if not result:
        raise ValueError(f"{SOURCE}: EngineConfig has no fields")
    return result


def render(pairs: list[tuple[str, str]]) -> str:
    return "".join(f"{name}: {typ}\n" for name, typ in pairs)


def check(repo: Path) -> list[str]:
    """Findings: each field added, removed or retyped against the record."""
    try:
        current = fields((repo / SOURCE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [str(error)]
    try:
        lines = (repo / RECORD).read_text(encoding="utf-8").splitlines()
    except OSError as error:
        return [f"{RECORD}: cannot be read: {error}"]
    recorded = {}
    for line in lines:
        if not line.strip() or line.startswith("#"):
            continue
        name, sep, typ = line.partition(": ")
        if not sep:
            return [f"{RECORD}: line {line!r} is not `<name>: <type>`"]
        recorded[name] = typ
    now = dict(current)
    found = [f"EngineConfig: field `{n}: {now[n]}` was added (not in {RECORD})" for n in now if n not in recorded]
    found += [f"EngineConfig: field `{n}` was removed (still in {RECORD})" for n in recorded if n not in now]
    found += [f"EngineConfig: field `{n}` was retyped from `{recorded[n]}` to `{now[n]}`"
              for n in now if n in recorded and recorded[n] != now[n]]
    return found
