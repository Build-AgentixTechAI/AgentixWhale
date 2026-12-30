"""Where host code CONSTRUCTS a command (02#28, rule R2: the host executes, never decides).

Mentions are fine: the host decodes commands and matches on them. Read as text by rust_text.py (comments and
string contents blanked, offsets kept), a command type T (a contract title, or a `use .. as` / `type` alias of
one) counts as constructed at:
- `T { .. }` in expression position: a struct literal, also inside `Command::T(T { .. })` or `vec![..]`;
- an associated fn that builds one: `T::new*`, `T::with_*`, `T::from*`, `T::try_from`, `T::builder`,
  `T::default`, also as `<T>::..` or `<T as Trait>::..`;
- a string literal holding a wire name (or the command frame's type, "command") paired with a message-type
  key: `json!({"type": "step.start"})`, `"kind": "check.run"`, `.insert("type", "step.start")`, or JSON text
  inside one literal such as `r#"{"kind":"check.run"}"#`, or set as a `type` / `kind` field of a struct
  literal (`CommandFrame { kind: "step.start".into() }`).
A `T {` is NOT a construction (heuristic, by its neighbours) when it follows `struct`, `enum`, `union`,
`trait`, `type`, `mod`, `impl`, `for` or `->` (a definition, an impl or a return type before a body), lies
inside an enum body (a struct-like variant), lies inside `matches!(x, ..)`, follows `if` / `while` / `match` at
the same bracket depth (a condition, where Rust allows no struct literal), ends its body with a rest `..`, or
when its closing `}` (after any `)` or `]`, or the rest of a tuple or slice) is followed by `=>`, `=`, `|`,
`:`, `@`, `if` or `in` (a match arm, a let / if let / for pattern, a parameter pattern). `#[cfg(test)] mod`
blocks are skipped (tests may play the orchestrator, as D-IMP-71 lets a dev-dependency do).
See README.md for what this text heuristic cannot see.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "quality"))
from rust_text import Literal, block_end, line_of, scan  # noqa: E402  (read-only reuse of 02#32's lexer)

KEYS = ("type", "kind", "command", "cmd", "op", "method", "message_type", "msg_type")
CONSTRUCTOR = r"(?:new\w*|with_\w+|from\w*|try_from|builder|default)"  # associated fns that build a value
CFG_TEST_MOD = re.compile(r"#\[\s*cfg\s*\(\s*test\s*\)\s*\](?:\s*#!?\[[^\]]*\])*\s*"
                          r"(?:pub(?:\s*\([^)]*\))?\s+)?mod\s+\w+\s*\{")
ENUM_BODY = re.compile(r"\benum\s+\w+[^{;]*\{")
PATH_PREFIX = re.compile(r"(?:(?:[A-Za-z_]\w*)?\s*::\s*)*$")
ITEM_BEFORE = re.compile(r"(?:->|\b(?:struct|enum|union|trait|type|mod|for)\b|\bimpl\b(?:\s*<[^{};]*>)?)\s*$")
REF_PREFIX = re.compile(r"(?:&\s*(?:'[A-Za-z_]\w*\s*)?(?:mut\b\s*)?|\*\s*(?:const|mut)\b\s*|\bdyn\b\s*)*$")
CONDITION = re.compile(r"\b(?:if|while|match)\b")
MATCHES_BEFORE = re.compile(r"\bmatches!\s*\([^;{}]*,[^;{}]*$")
REST_AT_END = re.compile(r"(?:^|[,{\s])\.\.\s*$")
PATTERN_AFTER = re.compile(r"[\s)\]]*(?:=>|=(?!=)|\|(?!\|)|:(?!:)|@|\bif\b|\bin\b)")
GAP = re.compile(r"^\s*(?:\.\s*(?:into|to_string|to_owned)\s*\(\s*\)\s*)?[:,]\s*(?:[\w:!\s]*\(\s*)?"
                 r"(?:[bc]?r#*)?\"$")
CLOSE = re.compile(r"\"#*")
FIELD_BEFORE = re.compile(r"(?:^|[^\w#])(?:r#)?(?:type|kind)\s*:\s*(?:[\w:!\s]*\(\s*)?(?:[bc]?r#*)?\"$")
COMMA = re.compile(r"\s*,")


def _regions(masked: str, pattern: re.Pattern[str]) -> list[tuple[int, int]]:
    """(start, end) of each block opened by the `{` that ends a match of `pattern`."""
    return [(m.start(), block_end(masked, m.end() - 1)) for m in pattern.finditer(masked)]


def _blank_tests(masked: str) -> str:
    chars = list(masked)
    for start, end in _regions(masked, CFG_TEST_MOD):
        for index in range(start, end):
            if chars[index] != "\n":
                chars[index] = " "
    return "".join(chars)


def _aliases(masked: str, titles: list[str]) -> dict[str, str]:
    """Name -> command type: each title, plus `use path::T as Name;` and `type Name = path::T;`."""
    names = {title: title for title in titles}
    group = "|".join(map(re.escape, titles))
    for match in re.finditer(rf"\b({group})\s+as\s+([A-Za-z_]\w*)\b(?!\s*>)", masked):
        names.setdefault(match.group(2), match.group(1))
    for match in re.finditer(rf"\btype\s+(\w+)\s*=\s*(?:\w+\s*::\s*)*({group})\s*;", masked):
        names.setdefault(match.group(1), match.group(2))
    return names


def _inside(offset: int, regions: list[tuple[int, int]]) -> bool:
    return any(start < offset < end for start, end in regions)


def _is_pattern_or_item(masked: str, start: int, brace: int, enums: list[tuple[int, int]]) -> bool:
    before = masked[max(0, start - 400):start]
    stripped = before[:PATH_PREFIX.search(before).start()]
    stripped = stripped[:REF_PREFIX.search(stripped).start()]
    if ITEM_BEFORE.search(stripped) or MATCHES_BEFORE.search(before) or _inside(start, enums):
        return True
    if _in_condition(before):
        return True
    end = block_end(masked, brace)
    if REST_AT_END.search(masked[brace + 1:end - 1]):
        return True
    return _pattern_follows(masked, end)


def _in_condition(before: str) -> bool:
    """After `if`, `while` or `match` at the same bracket depth, a `{` opens the block: Rust allows no struct
    literal there without parentheses (`if k == Kind::StepStart {`)."""
    for match in reversed(list(CONDITION.finditer(before))):
        tail = before[match.end():]
        if ";" in tail or "{" in tail or "}" in tail or "=>" in tail:
            return False
        return tail.count("(") == tail.count(")") and tail.count("[") == tail.count("]")
    return False


def _group_close(masked: str, index: int) -> int:
    """The offset of the `)` or `]` closing the group `index` is in, or -1 at a `;`, `{` or `}` first."""
    depth = 0
    for at in range(index, len(masked)):
        char = masked[at]
        if char in "([":
            depth += 1
        elif char in ")]":
            if depth == 0:
                return at
            depth -= 1
        elif char in ";{}" and depth == 0:
            return -1
    return -1


def _pattern_follows(masked: str, end: int) -> bool:
    """A pattern context after the literal's `}`: directly, or after the rest of a tuple or slice pattern."""
    index = end
    while not PATTERN_AFTER.match(masked, index):
        comma = COMMA.match(masked, index)
        index = _group_close(masked, comma.end()) if comma else -1
        if index < 0:
            return False
    return True


def type_constructions(masked: str, titles: list[str]) -> list[tuple[int, str]]:
    """(offset, command type) of each construction of a command type in scanned text."""
    if not titles:
        return []
    names = _aliases(masked, titles)
    group = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    enums = _regions(masked, ENUM_BODY)
    found = []
    uses = re.compile(rf"(?<![\w$])({group})\b\s*(?:(\{{)|::\s*{CONSTRUCTOR}\b(?!\s*::))")
    for match in uses.finditer(masked):
        brace = match.start(2) if match.group(2) else -1
        if brace >= 0 and _is_pattern_or_item(masked, match.start(), brace, enums):
            continue
        found.append((match.start(), names[match.group(1)]))
    trait = r"(?:as\s+(?:\w+\s*::\s*)*\w+\s*(?:<[^<>;{}]*>\s*)?)?"  # `as Default`, `as From<String>`
    qualified = re.compile(rf"<\s*(?:\w+\s*::\s*)*({group})\s*{trait}>\s*::\s*{CONSTRUCTOR}\b")
    found += [(m.start(), names[m.group(1)]) for m in qualified.finditer(masked)]
    return found


def _literal_end(text: str, literal: Literal) -> int:
    end = literal.start + len(literal.value)
    close = CLOSE.match(text, end)
    return close.end() if close else end


def wire_constructions(text: str, masked: str, literals: list[Literal], wires: dict[str, str],
                       skip: list[tuple[int, int]]) -> list[tuple[int, str, str]]:
    """(offset, command type, wire name) of each message built with a wire name as its type."""
    found = []
    keys = "|".join(map(re.escape, KEYS))
    names = "|".join(map(re.escape, sorted(wires, key=len, reverse=True)))
    inline = re.compile(rf'\\?"(?:{keys})\\?"\s*:\s*\\?"({names})\\?"')
    for index, literal in enumerate(literals):
        if _inside(literal.start, skip):
            continue
        for match in inline.finditer(literal.value):
            found.append((literal.start + match.start(), wires[match.group(1)], match.group(1)))
        if literal.value not in wires or index == 0:
            continue
        key = literals[index - 1]
        if key.value in KEYS and GAP.match(masked[_literal_end(text, key):literal.start]):
            found.append((literal.start, wires[literal.value], literal.value))
        elif _field_value(masked, literal.start):
            found.append((literal.start, wires[literal.value], literal.value))
    return found


def _enclosing_brace(masked: str, offset: int) -> int:
    depth = 0
    for at in range(offset - 1, -1, -1):
        if masked[at] == "}":
            depth += 1
        elif masked[at] == "{":
            if depth == 0:
                return at
            depth -= 1
    return -1


def _field_value(masked: str, start: int) -> bool:
    """A wire literal set as the `type` or `kind` field of a struct literal (`Frame { kind: "step.start" }`);
    the same field in a struct pattern (`Frame { kind: "step.start", .. } =>`) is matching, not building."""
    if not FIELD_BEFORE.search(masked[max(0, start - 120):start]):
        return False
    brace = _enclosing_brace(masked, start)
    if brace < 0:
        return True
    end = block_end(masked, brace)
    return not (REST_AT_END.search(masked[brace + 1:end - 1]) or _pattern_follows(masked, end))


def file_findings(text: str, by_title: dict[str, str], wires: dict[str, str]) -> list[tuple[int, str, str]]:
    """(line, command type, wire name) of each construction in one Rust file, one per line and type."""
    masked, literals = scan(text)
    tests = _regions(masked, CFG_TEST_MOD)
    masked = _blank_tests(masked)
    hits = [(offset, title, by_title.get(title, "")) for offset, title in type_constructions(masked, list(by_title))]
    hits += wire_constructions(text, masked, literals, wires, tests)
    seen, out = set(), []
    for offset, title, wire in sorted(hits):
        key = (line_of(text, offset), title)
        if key not in seen:
            seen.add(key)
            out.append((key[0], title, wire))
    return out
