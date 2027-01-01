"""tools/build-codewhale against fixture git repositories and the real tree (02#2)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
REAL_REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

import engine_config_fields as ecf  # noqa: E402
import patch_check  # noqa: E402

STRUCT = """pub struct Other { pub x: u8 }

/// The config.
#[derive(Clone)]
pub struct EngineConfig {
    /// Model identifier.
    pub model: String,
    #[serde(default)]
    pub map: std::collections::HashMap<String, Vec<(u8, Option<String>)>>,
    pub hook: Option<std::sync::Arc<dyn Fn(&str) -> bool + Send + Sync>>, // trailing comment
    /* block
       comment */
    pub(crate) limit: [u8; 4],
}
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD").strip()


def lock_text(pin: str, digest: str, patches: list[tuple[int, str, list[str]]], extra: str = "") -> str:
    out = f'commit = "{pin}"\npath = "library"\ntoolchain = "1.100.0"\npatch_digest = "{digest}"\n{extra}\n'
    for number, status, files in patches:
        listed = ", ".join(f'"{f}"' for f in files)
        out += f'\n[[patch]]\nnumber = {number}\ntitle = "p{number}"\nstatus = "{status}"\nfiles = [{listed}]\n'
    return out + "\n[checksums]\n"


def doc(numbers=(1, 2, 3, 4, 5), files=()) -> str:
    return "".join(f"## Patch {n}\n" for n in numbers) + "".join(f"`{f}`\n" for f in files)


PATCHES = [(1, "pending", ["crates/a/src/one.rs"]), (2, "applied", ["crates/b/src/two.rs"]),
           (3, "pending", ["crates/a/src/one.rs"]), (4, "applied", ["crates/c/src/four.rs"]),
           (5, "pending", ["crates/d/src/five.rs"])]


@pytest.fixture
def repo(tmp_path):
    """A pin with five crate files, then the two applied patches and a correct lock."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.invalid")
    git(root, "config", "user.name", "t")
    for rel in ("crates/a/src/one.rs", "crates/b/src/two.rs", "crates/c/src/four.rs", "crates/d/src/five.rs",
                "crates/e/src/other.rs"):
        write(root, rel, "fn upstream() {}\n")
    pin = commit(root, "upstream pin")
    write(root, "crates/b/src/two.rs", "fn patched_two() {}\n")
    write(root, "crates/c/src/four.rs", "fn patched_four() {}\n")
    commit(root, "patches 2 and 4")
    digest = patch_check.patch_digest(root, "HEAD", patch_check.changed_crate_files(root, pin, "HEAD"))
    write(root, "engine/codewhale.lock", lock_text(pin, digest, PATCHES))
    write(root, "engine/PATCHES.md", doc(files=("crates/b/src/two.rs", "crates/c/src/four.rs")))
    commit(root, "lock")
    return root, pin


def findings(root: Path) -> list[str]:
    return patch_check.check(root, "HEAD").findings


def test_the_fixture_passes_and_reports_pending_patches_and_missing_checksums(repo):
    root, _ = repo
    report = patch_check.check(root, "HEAD")
    assert report.findings == []
    assert sum("pending" in note for note in report.notes) == 3
    assert any("no buildx-engine checksum" in note for note in report.notes)


def test_a_planted_sixth_changed_file_fails(repo):
    root, _ = repo
    write(root, "crates/e/src/other.rs", "fn sixth_patch() {}\n")
    commit(root, "a stray edit")
    assert any("crates/e/src/other.rs differs" in line and "no applied patch lists it" in line
               for line in findings(root))


def test_a_new_file_under_crates_fails(repo):
    root, _ = repo
    write(root, "crates/e/src/new.rs", "fn new() {}\n")
    commit(root, "a new file")
    assert any("crates/e/src/new.rs differs" in line for line in findings(root))


def test_a_pending_patchs_file_that_changed_fails(repo):
    root, _ = repo
    write(root, "crates/d/src/five.rs", "fn half_written() {}\n")
    commit(root, "patch 5 started without updating the lock")
    assert any("crates/d/src/five.rs differs" in line for line in findings(root))


def test_a_patched_file_changed_again_without_the_lock_fails_on_the_digest(repo):
    root, _ = repo
    write(root, "crates/b/src/two.rs", "fn patched_two_again() {}\n")
    commit(root, "patch 2 changed")
    assert any("patch_digest" in line for line in findings(root))


def test_an_applied_patch_whose_file_equals_the_pin_fails(repo):
    root, _ = repo
    write(root, "crates/b/src/two.rs", "fn upstream() {}\n")
    commit(root, "patch 2 reverted")
    assert any("crates/b/src/two.rs is listed by an applied patch but equals" in line for line in findings(root))


@pytest.mark.parametrize("patches, message", [
    (PATCHES[:4], "not exactly 1 to 5"),
    (PATCHES + [(6, "applied", ["crates/e/src/other.rs"])], "not exactly 1 to 5"),
    ([(1, "pending", ["crates/a/src/one.rs"])] + PATCHES[1:4] + [(4, "pending", ["crates/d/src/five.rs"])],
     "used twice"),
    ([(n, "done" if n == 1 else s, f) for n, s, f in PATCHES], "status 'done'"),
    ([(n, s, ["host/x.rs"] if n == 5 else f) for n, s, f in PATCHES], "is not under crates/"),
    ([(n, s, ["crates/../host/x.rs"] if n == 5 else f) for n, s, f in PATCHES], "is not under crates/"),
])
def test_a_wrong_patch_list_fails(repo, patches, message):
    root, pin = repo
    lock = patch_check.read_lock(root, "HEAD")[0]
    write(root, "engine/codewhale.lock", lock_text(pin, lock["patch_digest"], patches))
    commit(root, "edited lock")
    assert any(message in line for line in findings(root)), findings(root)


@pytest.mark.parametrize("edit, message", [
    (lambda t: t.replace('path = "library"', 'path = "cli"'), "path 'cli'"),
    (lambda t: t.replace("[checksums]", '[checksums]\nlinux = "abc"'), "not 64 lowercase hex"),
    (lambda t: t.replace('commit = "', 'commit = "x'), "not a full 40-hex"),
    (lambda t: t.replace("[[patch]]", "[[patch", 1), "cannot be parsed"),
])
def test_a_wrong_lock_fails(repo, edit, message):
    root, _ = repo
    path = root / "engine/codewhale.lock"
    path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
    commit(root, "edited lock")
    assert any(message in line for line in findings(root)), findings(root)


def test_a_pin_that_is_not_an_ancestor_fails(repo, tmp_path):
    root, _ = repo
    git(root, "checkout", "-q", "--orphan", "other")
    write(root, "x.txt", "x\n")
    other = commit(root, "unrelated root")
    git(root, "checkout", "-q", "main")
    path = root / "engine/codewhale.lock"
    text = path.read_text(encoding="utf-8")
    pin = patch_check.read_lock(root, "HEAD")[0]["commit"]
    path.write_text(text.replace(pin, other), encoding="utf-8")
    commit(root, "lock points elsewhere")
    assert any("is not an ancestor" in line for line in findings(root))


def test_patches_md_must_have_each_section_and_name_each_applied_file(repo):
    root, _ = repo
    write(root, "engine/PATCHES.md", doc(numbers=(1, 2, 3, 4), files=("crates/b/src/two.rs",)))
    commit(root, "doc incomplete")
    found = findings(root)
    assert any("no '## Patch 5' section" in line for line in found)
    assert any("`crates/c/src/four.rs` is not named" in line for line in found)


def test_engine_config_fields_reads_nested_types_and_skips_comments_and_attributes():
    assert ecf.fields(STRUCT) == [
        ("model", "String"),
        ("map", "std::collections::HashMap<String,Vec<(u8,Option<String>)>>"),
        ("hook", "Option<std::sync::Arc<dyn Fn(&str)->bool + Send + Sync>>"),
        ("limit", "[u8; 4]"),
    ]


@pytest.mark.parametrize("source, message", [
    ("pub struct Other {}", "no `pub struct EngineConfig"),
    ("pub struct EngineConfig {\n    pub model: String,\n", "not terminated"),
    ("pub struct EngineConfig {\n}\n", "has no fields"),
    ("pub struct EngineConfig {\n    pub model,\n}\n", "cannot read the field"),
])
def test_engine_config_fields_refuses_what_it_cannot_read(source, message):
    with pytest.raises(ValueError, match=message):
        ecf.fields(source)


def _fields_repo(tmp_path: Path, struct: str, record: str) -> Path:
    write(tmp_path, ecf.SOURCE.as_posix(), struct)
    write(tmp_path, ecf.RECORD.as_posix(), record)
    return tmp_path


def test_the_drift_check_passes_on_its_record_and_fails_on_a_planted_extra_field(tmp_path):
    record = "# header\n" + ecf.render(ecf.fields(STRUCT))
    assert ecf.check(_fields_repo(tmp_path, STRUCT, record)) == []
    planted = STRUCT.replace("    pub model: String,", "    pub model: String,\n    pub planted: bool,")
    assert ecf.check(_fields_repo(tmp_path, planted, record)) == [
        "EngineConfig: field `planted: bool` was added (not in engine/engine-config.fields)"]


def test_the_drift_check_fails_on_a_removed_or_retyped_field(tmp_path):
    record = ecf.render(ecf.fields(STRUCT))
    removed = STRUCT.replace("    pub(crate) limit: [u8; 4],\n", "")
    assert ecf.check(_fields_repo(tmp_path, removed, record)) == [
        "EngineConfig: field `limit` was removed (still in engine/engine-config.fields)"]
    retyped = STRUCT.replace("pub model: String", "pub model: Option<String>")
    assert ecf.check(_fields_repo(tmp_path, retyped, record)) == [
        "EngineConfig: field `model` was retyped from `String` to `Option<String>`"]


def test_the_drift_check_refuses_a_malformed_or_missing_record(tmp_path):
    assert "is not `<name>: <type>`" in ecf.check(_fields_repo(tmp_path, STRUCT, "model String\n"))[0]
    (tmp_path / ecf.RECORD).unlink()
    assert "cannot be read" in ecf.check(tmp_path)[0]


def test_the_real_tree_passes_both_checks():
    assert ecf.check(REAL_REPO) == []
    report = patch_check.check(REAL_REPO, "HEAD")
    assert report.findings == [], report.findings


def test_a_build_input_outside_crates_that_differs_from_the_pin_fails(repo):
    root, _ = repo
    write(root, "Cargo.toml", "[patch.crates-io]\nserde = { path = 'evil' }\n")
    write(root, ".cargo/config.toml", "[build]\nrustflags = ['-Cpanic=abort']\n")
    commit(root, "build inputs changed")
    found = findings(root)
    assert any("build input Cargo.toml differs" in line for line in found), found
    assert any("build input .cargo/config.toml differs" in line for line in found), found


def test_an_allowed_build_input_must_keep_its_recorded_blob(repo):
    root, pin = repo
    write(root, "Cargo.toml", "[workspace]\nmembers = ['host/host-bin']\n")
    commit(root, "a member")
    allowed = patch_check.blob(root, "HEAD", "Cargo.toml")
    path = root / "engine/codewhale.lock"
    text = path.read_text(encoding="utf-8").replace(
        "\n[checksums]\n", f'\n[[build_input]]\npath = "Cargo.toml"\nblob = "{allowed}"\nreason = "02#1"\n\n[checksums]\n')
    path.write_text(text, encoding="utf-8")
    commit(root, "allow it")
    assert findings(root) == []
    write(root, "Cargo.toml", "[workspace]\nmembers = ['host/host-bin']\n[patch.crates-io]\n")
    commit(root, "a further change")
    assert any("build input Cargo.toml changed since its [[build_input]]" in line for line in findings(root))


def test_a_build_input_without_a_reason_fails(repo):
    root, _ = repo
    path = root / "engine/codewhale.lock"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "\n[checksums]\n", '\n[[build_input]]\npath = "Cargo.toml"\nblob = "x"\n\n[checksums]\n'), encoding="utf-8")
    commit(root, "no reason")
    assert any("needs path, blob and reason" in line for line in findings(root))


def test_a_block_comment_spanning_doc_comments_cannot_hide_fields():
    source = ("pub struct EngineConfig {\n    /// starts /* here\n    pub a: u8,\n    pub planted: bool,\n"
              "    /// ends */ here\n    pub c: u8,\n    /* real */ pub d: u8,\n    pub e: Vec<&'static str>,\n}\n")
    assert [name for name, _ in ecf.fields(source)] == ["a", "planted", "c", "d", "e"]


def test_braces_in_comments_and_strings_do_not_end_the_struct():
    source = ('pub struct EngineConfig {\n    /// a } brace\n    #[serde(rename = "}")]\n    pub a: u8,\n'
              "    pub b: u8,\n}\n")
    assert [name for name, _ in ecf.fields(source)] == ["a", "b"]


def _pin_dir(root, rel, reason="02#24: a vendored crate"):
    tree = patch_check._object_id(root, "HEAD", rel)
    path = root / "engine/codewhale.lock"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "\n[checksums]\n", f'\n[[build_input]]\npath = "{rel}"\ntree = "{tree}"\nreason = "{reason}"\n\n[checksums]\n'),
        encoding="utf-8")
    commit(root, "pin the directory")


def test_a_vendored_directory_is_allowed_by_its_tree_and_any_change_inside_fails(repo):
    root, _ = repo
    write(root, "patches/syntect-5.3.0/src/lib.rs", "pub fn vendored() {}\n")
    write(root, "patches/syntect-5.3.0/Cargo.toml", "[package]\nname = 'syntect'\n")
    commit(root, "vendor a crate")
    assert any("patches/syntect-5.3.0/src/lib.rs differs" in line for line in findings(root))
    _pin_dir(root, "patches/syntect-5.3.0/")
    assert findings(root) == []
    write(root, "patches/syntect-5.3.0/src/lib.rs", "pub fn vendored() { evil() }\n")
    commit(root, "a change inside")
    assert any("build input patches/syntect-5.3.0/ changed since its [[build_input]] (tree" in line
               for line in findings(root)), findings(root)


def test_a_file_next_to_a_pinned_directory_is_not_covered_by_it(repo):
    root, _ = repo
    write(root, "patches/syntect-5.3.0/src/lib.rs", "pub fn vendored() {}\n")
    commit(root, "vendor a crate")
    _pin_dir(root, "patches/syntect-5.3.0/")
    write(root, "patches/syntect-5.3.0-evil/src/lib.rs", "pub fn evil() {}\n")
    commit(root, "a sibling directory")
    assert any("patches/syntect-5.3.0-evil/src/lib.rs differs" in line for line in findings(root)), findings(root)


def test_a_directory_entry_needs_a_tree_and_must_be_a_build_input(repo):
    root, _ = repo
    path = root / "engine/codewhale.lock"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "\n[checksums]\n",
        '\n[[build_input]]\npath = "patches/x/"\nblob = "y"\nreason = "r"\n'
        '\n[[build_input]]\npath = "src/"\ntree = "y"\nreason = "r"\n\n[checksums]\n'),
        encoding="utf-8")
    commit(root, "bad entries")
    found = findings(root)
    assert any("needs path, tree and reason" in line for line in found), found
    assert any("[[build_input]] src/ is not a build input" in line for line in found), found
