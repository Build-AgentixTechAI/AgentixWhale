"""Rust source as text, for the 02#32 source lints: comments and literals told apart from code.

`scan` returns the source with every comment and the content of every string and char literal blanked (newlines
kept, so offsets and line numbers still match the file), plus each string literal's content and offset. Handled:
line and nested block comments (doc comments too), "..." with escapes, b"..." and c"...", raw strings r#"..."#
(any number of #), char literals versus lifetimes ('a' and '\\n' are literals, 'static is not).
Limits: a lexer, not a parser. Text a macro builds from tokens, and code produced by build scripts or proc
macros, is not seen; a raw identifier such as r#type is code (it has no quote after the #s).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHAR = re.compile(r"'(?:\\(?:u\{[0-9a-fA-F]{1,6}\}|x[0-9a-fA-F]{2}|.)|[^\\'\n])'")
RAW = re.compile(r'(?<![\w])[bc]?r(#*)"')


@dataclass(frozen=True)
class Literal:
    start: int  # the offset of the literal's first content character in the source
    value: str  # the content, exactly as written (escapes are not decoded)


def _blank(chars: list[str], start: int, end: int) -> None:
    for index in range(start, end):
        if chars[index] != "\n":
            chars[index] = " "


def _block_comment_end(text: str, start: int) -> int:
    depth, index = 0, start
    while index < len(text):
        if text.startswith("/*", index):
            depth, index = depth + 1, index + 2
        elif text.startswith("*/", index):
            depth, index = depth - 1, index + 2
            if depth == 0:
                return index
        else:
            index += 1
    return len(text)


def _string_end(text: str, start: int) -> int:
    """The offset of the closing quote of a "..." string whose content starts at `start`."""
    index = start
    while index < len(text) and text[index] != '"':
        index += 2 if text[index] == "\\" else 1
    return min(index, len(text))


def scan(text: str) -> tuple[str, list[Literal]]:
    chars, literals, index, size = list(text), [], 0, len(text)
    while index < size:
        if text.startswith("//", index):
            end = text.find("\n", index)
            end = size if end < 0 else end
            _blank(chars, index, end)
        elif text.startswith("/*", index):
            end = _block_comment_end(text, index)
            _blank(chars, index, end)
        elif raw := RAW.match(text, index):
            close = '"' + raw.group(1)
            found = text.find(close, raw.end())
            content_end = size if found < 0 else found
            literals.append(Literal(raw.end(), text[raw.end():content_end]))
            _blank(chars, raw.end(), content_end)
            end = min(size, content_end + len(close))
        elif text[index] == '"':
            content_end = _string_end(text, index + 1)
            literals.append(Literal(index + 1, text[index + 1:content_end]))
            _blank(chars, index + 1, content_end)
            end = content_end + 1
        elif text[index] == "'" and (char := CHAR.match(text, index)):
            _blank(chars, index + 1, char.end() - 1)
            end = char.end()
        else:
            end = index + 1
        index = end
    return "".join(chars), literals


def block_end(masked: str, open_brace: int) -> int:
    """The offset just after the `}` matching the `{` at `open_brace` (in scanned text, so braces in
    comments and literals do not count)."""
    depth = 0
    for index in range(open_brace, len(masked)):
        if masked[index] == "{":
            depth += 1
        elif masked[index] == "}":
            depth -= 1
            if depth == 0:
                return index + 1
    return len(masked)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1
