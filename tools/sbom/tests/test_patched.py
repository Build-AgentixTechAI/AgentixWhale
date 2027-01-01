"""Path-patched crates (02#24, D-IMP-137): the record, the copy, the lock, the inventory and the upstream."""

import hashlib
import io
import json
import tarfile
from pathlib import Path

import patched_crates
import patched_download
import patched_sbom
from conftest import REAL_REPO

LIB = b"pub fn f() {}\n"
OLD = b"old\n"
NEW = b"new\n"
MANIFEST = b'[package]\nname = "demo"\nversion = "1.0.0"\n'


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def crate_archive(files: dict[str, bytes], prefix: str = "demo-1.0.0") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel, data in files.items():
            info = tarfile.TarInfo(f"{prefix}/{rel}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


UPSTREAM = {"Cargo.toml": MANIFEST, "src/lib.rs": LIB, "src/dumps.rs": OLD}
ARCHIVE = crate_archive(UPSTREAM)


def make(tmp_path: Path, *, lock_source: bool = False, human: str | None = None) -> tuple[Path, Path]:
    root = tmp_path / "repo"
    (root / "patches/demo-1.0.0/src").mkdir(parents=True)
    (root / "Cargo.toml").write_text('[workspace]\nmembers = []\n\n[patch.crates-io]\n'
                                     'demo = { path = "patches/demo-1.0.0" }\n')
    source = 'source = "registry+https://github.com/rust-lang/crates.io-index"\n' if lock_source else ""
    (root / "Cargo.lock").write_text(f'version = 4\n\n[[package]]\nname = "demo"\nversion = "1.0.0"\n{source}')
    copy = root / "patches/demo-1.0.0"
    (copy / "Cargo.toml").write_bytes(MANIFEST)
    (copy / "src/lib.rs").write_bytes(LIB)
    (copy / "src/dumps.rs").write_bytes(NEW)
    (root / "patches/PATCHES.md").write_text(human if human is not None else f"demo 1.0.0 sha256 {sha(ARCHIVE)}\n")
    record = tmp_path / "patched_crates.toml"
    pristine = "\n".join(f'"{k}" = "{sha(v)}"' for k, v in UPSTREAM.items())
    record.write_text(f'[[crate]]\nname = "demo"\nversion = "1.0.0"\ndir = "patches/demo-1.0.0"\n'
                      f'checksum = "{sha(ARCHIVE)}"\nverify_files = true\nchanged = ["src/dumps.rs"]\n\n'
                      f'[crate.pristine]\n{pristine}\n')
    return root, record


def findings(root: Path, record: Path) -> list[str]:
    return patched_crates.check(root, record)[0]


def test_a_recorded_patch_is_clean(tmp_path):
    root, record = make(tmp_path)
    assert patched_crates.check(root, record) == ([], 1)


def test_an_unrecorded_edit_of_an_upstream_file_fails(tmp_path):
    root, record = make(tmp_path)
    (root / "patches/demo-1.0.0/src/lib.rs").write_bytes(b"pub fn evil() {}\n")
    assert any("src/lib.rs differs from upstream" in f for f in findings(root, record))


def test_an_added_file_fails(tmp_path):
    root, record = make(tmp_path)
    (root / "patches/demo-1.0.0/build.rs").write_text("fn main() {}\n")
    assert any("build.rs is neither an upstream file" in f for f in findings(root, record))


def test_a_removed_upstream_file_fails(tmp_path):
    root, record = make(tmp_path)
    (root / "patches/demo-1.0.0/src/lib.rs").unlink()
    assert any("pristine file src/lib.rs is missing" in f for f in findings(root, record))


def test_an_unrecorded_path_patch_fails(tmp_path):
    root, record = make(tmp_path)
    with (root / "Cargo.toml").open("a") as toml:
        toml.write('other = { path = "patches/other-2.0.0" }\n')
    assert any("other: patched at patches/other-2.0.0 but not recorded" in f for f in findings(root, record))


def test_a_lock_entry_with_a_source_fails(tmp_path):
    root, record = make(tmp_path, lock_source=True)
    assert any("no source-less entry demo 1.0.0" in f for f in findings(root, record))


def test_patches_md_must_name_the_checksum(tmp_path):
    root, record = make(tmp_path, human="demo 1.0.0, checksum to follow\n")
    assert any("PATCHES.md does not name demo 1.0.0" in f for f in findings(root, record))


def test_a_copy_of_another_version_fails(tmp_path):
    root, record = make(tmp_path)
    (root / "patches/demo-1.0.0/Cargo.toml").write_bytes(MANIFEST.replace(b"1.0.0", b"1.0.1"))
    found = findings(root, record)
    assert any("Cargo.toml is demo 1.0.1, recorded demo 1.0.0" in f for f in found)


def test_the_download_matches_the_record(tmp_path):
    _, record = make(tmp_path)
    assert patched_download.verify(record, get=lambda url: ARCHIVE) == ([], 1)


def test_a_different_archive_fails_the_download_check(tmp_path):
    _, record = make(tmp_path)
    found, _ = patched_download.verify(record, get=lambda url: crate_archive({**UPSTREAM, "src/lib.rs": b"x"}))
    assert any("sha256 is not the recorded checksum" in f for f in found)


def test_a_record_that_lies_about_a_file_fails_even_with_the_right_archive(tmp_path):
    _, record = make(tmp_path)
    record.write_text(record.read_text().replace(sha(LIB), sha(b"forged")))
    found, _ = patched_download.verify(record, get=lambda url: ARCHIVE)
    assert any("src/lib.rs's recorded sha256 is not the archive's" in f for f in found)


def test_a_failed_download_is_a_finding(tmp_path):
    _, record = make(tmp_path)

    def offline(url):
        raise OSError("no network")
    found, _ = patched_download.verify(record, get=offline)
    assert found and "cannot download" in found[0]


def test_an_archive_entry_outside_its_directory_fails(tmp_path):
    _, record = make(tmp_path)
    bad = crate_archive({"../evil": b"x"}, prefix="demo-1.0.0")
    found, _ = patched_download.verify(record, get=lambda url, data=bad: data)
    assert found  # checksum differs first; the archive reader is tested directly below
    try:
        patched_download.archive_files(crate_archive({"x": b"x"}, prefix="other-1.0.0"), "demo-1.0.0")
    except ValueError as error:
        assert "outside demo-1.0.0/" in str(error)
    else:
        raise AssertionError("an entry outside the crate directory was read")


def metadata(tmp_path: Path, extra_path_pkg: bool = False, dev_only: bool = False) -> Path:
    member = "ws 0.1.0 (path+file:///ws)"
    demo = "demo 1.0.0 (path+file:///ws/patches/demo-1.0.0)"
    packages = [{"id": member, "name": "ws", "version": "0.1.0", "source": None},
                {"id": demo, "name": "demo", "version": "1.0.0", "source": None}]
    nodes = [{"id": member, "deps": [{"pkg": demo, "dep_kinds": [{"kind": "dev" if dev_only else None}]}]},
             {"id": demo, "deps": []}]
    if extra_path_pkg:
        sneaky = "sneaky 0.1.0 (path+file:///ws/vendor/sneaky)"
        packages.append({"id": sneaky, "name": "sneaky", "version": "0.1.0", "source": None})
        nodes[0]["deps"].append({"pkg": sneaky, "dep_kinds": [{"kind": None}]})
        nodes.append({"id": sneaky, "deps": []})
    path = tmp_path / "metadata.json"
    path.write_text(json.dumps({"packages": packages, "resolve": {"nodes": nodes}, "workspace_members": [member]}))
    return path


def test_the_inventory_lists_a_shipped_patch_as_required(tmp_path):
    _, record = make(tmp_path)
    bom, found = patched_sbom.build(metadata(tmp_path), record, serial="00000000-0000-0000-0000-000000000000")
    assert found == []
    (component,) = bom["components"]
    assert (component["purl"], component["scope"]) == ("pkg:cargo/demo@1.0.0", "required")
    assert component["hashes"] == [{"alg": "SHA-256", "content": sha(ARCHIVE)}]


def test_the_inventory_lists_a_dev_only_patch_as_excluded(tmp_path):
    _, record = make(tmp_path)
    bom, found = patched_sbom.build(metadata(tmp_path, dev_only=True), record)
    assert found == [] and bom["components"][0]["scope"] == "excluded"


def test_an_unrecorded_path_package_fails_the_inventory(tmp_path):
    _, record = make(tmp_path)
    _, found = patched_sbom.build(metadata(tmp_path, extra_path_pkg=True), record)
    assert any("sneaky 0.1.0 is a path package outside the workspace members but not recorded" in f for f in found)


def test_the_real_repository_is_clean():
    found, count = patched_crates.check(REAL_REPO)
    assert found == [] and count >= 1, found
