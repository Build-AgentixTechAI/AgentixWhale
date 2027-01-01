"""Conformance kit of atrium-host/1 (02#4, amended by 02#33): schemas, field classes and golden frames.

Run on a contract folder (default: this one) and exit 1 on any finding:
    python kit.py [path/to/contract/host]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

HOST_ROOT = Path(__file__).resolve().parents[1]
LIBRARIES = ("schemas/common.json", "schemas/codes.json")
META = "export/field-classes.schema.json"
MATCHERS = "artifacts/test-facts.matchers.json"
MATCHER_TABLE = "artifacts/test-facts.schema.json#/$defs/matcher_table"
# Golden frames of commands, events and live signals are whole frames; the schema describes one body inside.
WRAPPED = {"commands": "command.json", "events": "events.json", "live": "live.json"}
MESSAGE_LIMIT = 300


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _file_name(kind: str) -> str:
    return kind.replace(".", "_")


def schema_files(root: Path) -> list[Path]:
    """Every schema that must have exactly one golden frame."""
    found = sorted(root.glob("schemas/*/*.json")) + sorted(root.glob("artifacts/*.schema.json"))
    found += sorted(root.glob("export/*.schema.json")) + sorted(root.glob("*.schema.json"))
    return [path for path in found if _rel(root, path) != META]


def golden_path(root: Path, schema: Path) -> Path:
    parts = schema.relative_to(root).parts
    name = schema.name.replace(".schema.json", ".json")
    if parts[0] == "schemas":
        return root / "golden" / parts[1] / name
    return root.joinpath("golden", *parts[:-1], name)


def variant_paths(root: Path, schema: Path) -> list[Path]:
    """Extra golden frames of one message, `<name>.<variant>.json`, for the cases its schema tells apart."""
    parts = schema.relative_to(root).parts
    if parts[0] != "schemas" or parts[1] not in WRAPPED:
        return []
    base = golden_path(root, schema)
    return sorted(base.parent.glob(f"{base.stem}.*.json"))


def registry_for(root: Path) -> Registry:
    resources = []
    for path in sorted(root.rglob("*.schema.json")) + sorted(root.glob("schemas/**/*.json")):
        contents = load_json(path)
        resources.append((path.as_uri(), Resource.from_contents(contents, default_specification=DRAFT202012)))
    return Registry().with_resources(resources)


def errors(registry: Registry, uri: str, instance, label: str) -> list[str]:
    validator = Draft202012Validator({"$ref": uri}, registry=registry, format_checker=FormatChecker())
    found = []
    for error in validator.iter_errors(instance):
        where = "/".join(str(part) for part in error.absolute_path) or "<root>"
        found.append(f"{label}: {where}: [{error.validator}] {error.message[:MESSAGE_LIMIT]}")
    return found


def check_schemas(root: Path, registry: Registry) -> list[str]:
    """Every schema is valid 2020-12 and meets buildx.export/1 (classes on every property, closed objects)."""
    meta = root / META
    if not meta.exists():
        return [f"{META}: missing"]
    findings = []
    for path in schema_files(root) + [root / lib for lib in LIBRARIES] + [meta]:
        label = _rel(root, path)
        schema = load_json(path)
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            findings.append(f"{label}: not a valid 2020-12 schema: {exc.message[:MESSAGE_LIMIT]}")
            continue
        if path != meta:
            findings += errors(registry, meta.as_uri(), schema, f"{label} (buildx.export/1)")
    return findings


def check_pairs(root: Path) -> list[str]:
    """One golden frame per schema (plus its variants), and no golden frame without a schema."""
    expected = {golden_path(root, schema): schema for schema in schema_files(root)}
    findings = [f"{_rel(root, schema)}: no golden frame at {_rel(root, golden)}"
                for golden, schema in expected.items() if not golden.exists()]
    known = set(expected) | {variant for schema in expected.values() for variant in variant_paths(root, schema)}
    for golden in sorted((root / "golden").rglob("*.json")):
        if golden not in known:
            findings.append(f"{_rel(root, golden)}: golden frame with no schema")
    return findings


def _bodies(category: str, frame: dict) -> list[tuple[str, object]]:
    if category == "commands":
        return [(_file_name(str(frame.get("kind"))), frame.get("payload"))]
    if category == "live":
        return [(_file_name(str(frame.get("signal"))), frame.get("data"))]
    return [(_file_name(str(event.get("kind"))), event.get("data")) for event in frame.get("events", [])]


def _fence_names_stream(stream: str, event: dict) -> list[str]:
    """The one routing rule JSON Schema cannot state: an execution stream's events carry that execution's fence."""
    fence = event.get("fence")
    if stream.startswith("execution:") and isinstance(fence, dict):
        if stream != "execution:" + str(fence.get("execution_id")):
            return ["the fence names another execution than the stream"]
    return []


def check_golden(root: Path, registry: Registry, schema: Path, golden, path: Path | None = None) -> list[str]:
    label = _rel(root, path or golden_path(root, schema))
    parts = schema.relative_to(root).parts
    if parts[0] != "schemas" or parts[1] not in WRAPPED:
        return errors(registry, schema.as_uri(), golden, label)
    category = parts[1]
    findings = errors(registry, (root / "schemas" / "frames" / WRAPPED[category]).as_uri(), golden, label)
    if not isinstance(golden, dict):
        return findings
    for name, body in _bodies(category, golden):
        if name != schema.stem:
            findings.append(f"{label}: carries {name}, not {schema.stem}")
        findings += errors(registry, schema.as_uri(), body, label)
    if category == "events":
        stream = str(golden.get("stream", ""))
        findings += [f"{label}: {msg}" for event in golden.get("events", [])
                     for msg in _fence_names_stream(stream, event)]
    return findings


def check_goldens(root: Path, registry: Registry) -> list[str]:
    findings = []
    for schema in schema_files(root):
        for golden in [golden_path(root, schema)] + variant_paths(root, schema):
            if golden.exists():
                findings += check_golden(root, registry, schema, load_json(golden), golden)
    return findings


def check_matchers(root: Path, registry: Registry) -> list[str]:
    path = root / MATCHERS
    if not path.exists():
        return [f"{MATCHERS}: missing"]
    file_part, _, fragment = MATCHER_TABLE.partition("#")
    return errors(registry, (root / file_part).as_uri() + "#" + fragment, load_json(path), MATCHERS)


def check_contract(root: Path = HOST_ROOT) -> list[str]:
    """Every finding for an atrium-host/1 contract folder; empty when it conforms."""
    registry = registry_for(root)
    return (check_schemas(root, registry) + check_pairs(root) + check_goldens(root, registry)
            + check_matchers(root, registry))


def check_launcher(root: Path) -> list[str]:
    """launcher-pipe/1: the schema is valid and each message has one golden frame that validates."""
    schema_path = root / "launcher-pipe-1.schema.json"
    schema = load_json(schema_path)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        return [f"{schema_path.name}: not a valid 2020-12 schema: {exc.message[:MESSAGE_LIMIT]}"]
    uri = schema_path.as_uri()
    registry = Registry().with_resource(uri, Resource.from_contents(schema, default_specification=DRAFT202012))
    messages = {name for name, body in schema["$defs"].items() if "x-direction" in body}
    goldens = {path.stem: path for path in (root / "golden").glob("*.json")}
    findings = [f"launcher message {name}: no golden frame" for name in sorted(messages - goldens.keys())]
    findings += [f"golden/{name}.json: no launcher message {name}" for name in sorted(goldens.keys() - messages)]
    for name in sorted(messages & goldens.keys()):
        frame = load_json(goldens[name])
        findings += errors(registry, f"{uri}#/$defs/{name}", frame, f"golden/{name}.json")
        findings += errors(registry, uri, frame, f"golden/{name}.json")
    return findings


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else HOST_ROOT
    findings = check_contract(root)
    for finding in findings:
        print(finding)
    print(f"{len(findings)} finding(s) in {root}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
