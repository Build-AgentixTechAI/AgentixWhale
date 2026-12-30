"""Shared fixtures of the 02#32 quality-lint tests: a throwaway workspace with a clean host crate."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
REAL_REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))

CODES = json.loads((REAL_REPO / "contract/host/schemas/codes.json").read_text(encoding="utf-8"))
CODE = CODES["$defs"]["reason_code"]["enum"][0]

WORKSPACE = '[workspace]\nmembers = ["crates/up", "host/host-a", "host/host-bin"]\nresolver = "2"\n'
UP_TOML = '[package]\nname = "up"\nversion = "0.1.0"\nedition = "2024"\n\n[dependencies]\nserde = "1"\n'
HOST_A_TOML = ('[package]\nname = "buildx-host-a"\nversion = "0.1.0"\nedition = "2024"\n\n'
               '[dependencies]\nup = { path = "../../crates/up" }\n')
HOST_BIN_TOML = '[package]\nname = "buildx-host-bin"\nversion = "0.1.0"\nedition = "2024"\n'
HOST_A_LIB = f'''//! A clean host crate. println!("in a doc comment") and tracing::info! here are not code.

/// The store's error.
pub enum StoreError {{
    Missing,
}}

impl StoreError {{
    pub fn reason_code(&self) -> &'static str {{
        match self {{
            StoreError::Missing => "{CODE}",
        }}
    }}
}}

pub fn name() -> &'static str {{
    let _ = up::NAME;
    "dbg!(x) and log::warn! inside a string are not code"
}}
'''
HOST_BIN_MAIN = '''const REASON: &str = "usage_error";

fn main() {
    println!("buildx-host 0.1.0");
    eprintln!("error[{REASON}]: no arguments");
}
'''
# Upstream code breaks every rule; it is never linted.
UP_LIB = 'pub const NAME: &str = "up";\npub fn f() { println!("x"); dbg!(1); }\npub struct BadError;\n' * 200
DEPS = '[buildx-host-a]\nup = "The upstream crate the fixture reads a name from."\n'


def plant(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A workspace with one upstream crate and two clean host crates, and this folder's lint and settings."""
    root = tmp_path / "repo"
    shutil.copytree(HERE, root / "tools/ci/quality",
                    ignore=shutil.ignore_patterns("tests", "__pycache__", "deps.toml"))
    plant(root, {"contract/host/schemas/codes.json": json.dumps(CODES),
                 "tools/ci/quality/deps.toml": DEPS, "Cargo.toml": WORKSPACE,
                 "crates/up/Cargo.toml": UP_TOML, "crates/up/src/lib.rs": UP_LIB,
                 "host/host-a/Cargo.toml": HOST_A_TOML, "host/host-a/src/lib.rs": HOST_A_LIB,
                 "host/host-bin/Cargo.toml": HOST_BIN_TOML, "host/host-bin/src/main.rs": HOST_BIN_MAIN})
    return root
