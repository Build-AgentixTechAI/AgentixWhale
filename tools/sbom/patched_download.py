"""The recorded upstream of each path-patched crate is the real crates.io crate (02#24, D-IMP-137; network).

For every crate in patched_crates.toml it:
- downloads `https://static.crates.io/crates/<name>/<name>-<version>.crate`;
- requires its sha256 to equal the recorded `checksum`;
- for `verify_files` crates, reads the archive in memory and requires its file set and every file's sha256 to
  equal `[crate.pristine]` exactly.

Nothing from the archive is written to disk or run. A download that fails is a finding, not a pass.
"""

from __future__ import annotations

import io
import tarfile
import urllib.request
from pathlib import Path
from typing import Callable

import patched_crates

RULE = "a patched crate's recorded upstream must be the real crates.io crate (02#24)"
URL = "https://static.crates.io/crates/{name}/{name}-{version}.crate"
LIMIT = 64 << 20  # refuse an archive over 64 MiB


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "buildx-supply-chain-check"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 (fixed https URL)
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError(f"{url}: larger than {LIMIT} bytes")
    return data


def archive_files(data: bytes, prefix: str) -> dict[str, str]:
    """{path under `<prefix>/`: sha256} of every regular file in the .crate (a gzip tar)."""
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            head, _, rel = member.name.partition("/")
            if head != prefix or not rel:
                raise ValueError(f"archive entry {member.name!r} is outside {prefix}/")
            handle = tar.extractfile(member)
            files[rel] = patched_crates.sha256(handle.read() if handle else b"")
    return files


def verify(record: Path = patched_crates.RECORD, get: Callable[[str], bytes] = fetch) -> tuple[list[str], int]:
    crates, findings = patched_crates.load_record(record)
    if findings:
        return [f"{f} ({RULE})" for f in findings], 0
    for crate in crates:
        name, version = crate["name"], crate["version"]
        url = URL.format(name=name, version=version)
        try:
            data = get(url)
        except (OSError, ValueError) as error:
            findings.append(f"{name} {version}: cannot download {url}: {error}")
            continue
        if patched_crates.sha256(data) != crate["checksum"]:
            findings.append(f"{name} {version}: the crates.io archive's sha256 is not the recorded checksum")
            continue
        if not crate["verify_files"]:
            continue
        try:
            files = archive_files(data, f"{name}-{version}")
        except (tarfile.TarError, ValueError, OSError) as error:
            findings.append(f"{name} {version}: cannot read the archive: {error}")
            continue
        pristine = crate["pristine"]
        for rel in sorted(set(files) ^ set(pristine)):
            where = "in the archive only" if rel in files else "recorded but not in the archive"
            findings.append(f"{name} {version}: {rel} is {where}")
        for rel in sorted(set(files) & set(pristine)):
            if files[rel] != pristine[rel]:
                findings.append(f"{name} {version}: {rel}'s recorded sha256 is not the archive's")
    return [f"{f} ({RULE})" for f in findings], len(crates)
