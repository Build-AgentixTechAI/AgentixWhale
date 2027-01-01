"""The command types of atrium-host/1, read at run time from contract/host/schemas/commands/*.json (02#28).

Each schema gives one command: its Rust type name is the schema `title` (e.g. StepStart) and its wire name is
the one in the description, which starts with "Command <wire.name>:" (e.g. "Command step.start:"). Nothing is
hard-coded here, so a contract amendment (02#33) that adds a command needs no edit. The command frame's own
`type` constant (frames/command.json, "command") is read too: a host that builds a command frame decides.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

WIRE = re.compile(r"^Command ([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+):")
TITLE = re.compile(r"^[A-Z][A-Za-z0-9]*$")


class ContractError(Exception):
    """The contract could not be read; the check exits 2."""


@dataclass(frozen=True)
class Commands:
    by_title: dict[str, str]  # Rust type name -> wire name
    frame_type: str | None  # the command frame's `type` constant, when frames/command.json gives one

    def wire_names(self) -> dict[str, str]:
        """Wire name -> the type it names, for the JSON rule (the frame type counts as its own type)."""
        names = {wire: title for title, wire in self.by_title.items()}
        if self.frame_type:
            names.setdefault(self.frame_type, "Command")
        return names


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ContractError(f"{path}: cannot read the schema: {error}") from error
    if not isinstance(data, dict):
        raise ContractError(f"{path}: the schema is not a JSON object")
    return data


def _command(path: Path) -> tuple[str, str]:
    data = _read(path)
    title, description = data.get("title"), data.get("description")
    if not isinstance(title, str) or not TITLE.match(title):
        raise ContractError(f"{path}: no type name: `title` must be a Rust type name, got {title!r}")
    match = WIRE.match(description) if isinstance(description, str) else None
    if not match:
        raise ContractError(f'{path}: the description must start with "Command <wire.name>:", got {description!r}')
    return title, match.group(1)


def _frame_type(contract: Path) -> str | None:
    frame = contract / "schemas" / "frames" / "command.json"
    if not frame.is_file():
        return None
    const = _read(frame).get("properties", {}).get("type", {}).get("const")
    return const if isinstance(const, str) and const else None


def load(contract: Path) -> Commands:
    """The commands of `contract`: the contract folder (holding schemas/commands/) or the commands folder itself."""
    folder = contract / "schemas" / "commands"
    if not folder.is_dir() and contract.is_dir() and any(contract.glob("*.json")):
        folder, contract = contract, contract.parent.parent
    if not folder.is_dir():
        raise ContractError(f"{folder}: no command schemas folder")
    by_title: dict[str, str] = {}
    for path in sorted(folder.glob("*.json")):
        title, wire = _command(path)
        if title in by_title:
            raise ContractError(f"{path}: type {title} is defined twice")
        if wire in by_title.values():
            raise ContractError(f"{path}: wire name {wire} is defined twice")
        by_title[title] = wire
    if not by_title:
        raise ContractError(f"{folder}: no command schemas")
    return Commands(by_title, _frame_type(contract))
