"""CI check 02#24 (02 §15.4): SBOMs and dependency scanning, one command line for each part.

    python tools/sbom/check_supply_chain.py sbom <sbom.json>... [--lock Cargo.lock]
        [--dev-sbom <dev.cdx.json> --metadata <metadata.json>]
    python tools/sbom/check_supply_chain.py dev-sbom --metadata <m.json> --lock Cargo.lock --out <dev.cdx.json>
    python tools/sbom/check_supply_chain.py advisories (--cargo-audit <report.json> | --pip-audit <report.json>)
    python tools/sbom/check_supply_chain.py deny-waivers [--deny-toml deny.toml]
    python tools/sbom/check_supply_chain.py manifest-attach --manifest <m.json> --artifact <name> --sbom <s.json>
    python tools/sbom/check_supply_chain.py manifest-verify --manifest <m.json>
    python tools/sbom/check_supply_chain.py gate [--results <dir>] [--needs-json <json>]
    python tools/sbom/check_supply_chain.py record --out <dir> --check <name> --tool <tool> ...
    python tools/sbom/check_supply_chain.py planted --audit-report <json> --audit-exit <n> ...
    python tools/sbom/check_supply_chain.py patched-crates
    python tools/sbom/check_supply_chain.py patched-sbom --metadata <metadata.json> --out <patched.cdx.json>
    python tools/sbom/check_supply_chain.py patched-download

`advisories`, `deny-waivers` and `planted` take --waivers (default tools/sbom/waivers.toml) and --today
(YYYY-MM-DD, default the UTC date). Exit 0 when clean (one "OK" line), 1 on any finding (one line each, input
that cannot be read counts), 2 on a usage error.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import advisories  # noqa: E402
import deny_waivers  # noqa: E402
import dev_only  # noqa: E402
import dev_sbom  # noqa: E402
import gate  # noqa: E402
import manifest  # noqa: E402
import patched_crates  # noqa: E402
import patched_download  # noqa: E402
import patched_sbom  # noqa: E402
import planted  # noqa: E402
import sbom_check  # noqa: E402
import waivers as waivers_mod  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CHECK_NAME = re.compile(r"^[a-z0-9-]+$")


def _check_name(text: str) -> str:
    if not CHECK_NAME.match(text):
        raise argparse.ArgumentTypeError(f"check name {text!r} must match [a-z0-9-]+")
    return text


def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"not a date YYYY-MM-DD: {text!r}") from error


def _policy_options(sub: argparse.ArgumentParser) -> None:
    sub.add_argument("--waivers", type=Path, default=HERE / "waivers.toml", help="the waivers file")
    sub.add_argument("--today", type=_date, default=dt.datetime.now(dt.UTC).date(), help="date for expiry checks")


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description="02#24: SBOMs and dependency scanning.")
    subs = top.add_subparsers(dest="command", required=True)
    sub = subs.add_parser("sbom", help="validate CycloneDX 1.5 SBOMs")
    sub.add_argument("sboms", type=Path, nargs="+")
    sub.add_argument("--lock", type=Path, help="Cargo.lock whose registry/sparse/git packages must be in the SBOMs")
    sub.add_argument("--require", action="append", default=[], metavar="CRATE",
                     help="a crate whose SBOM must be given (metadata.component.name); repeatable")
    sub.add_argument("--dev-sbom", type=Path,
                     help="the dev-only SBOM (dev-sbom); covers the lock packages only workspace dev-dependencies "
                          "reach (needs --lock and --metadata)")
    sub.add_argument("--metadata", type=Path,
                     help="cargo metadata --format-version 1 --all-features --locked output of the same lock")
    sub = subs.add_parser("dev-sbom", help="write the dev-only CycloneDX 1.5 SBOM from cargo metadata")
    sub.add_argument("--metadata", type=Path, required=True)
    sub.add_argument("--lock", type=Path, required=True)
    sub.add_argument("--out", type=Path, required=True)
    sub = subs.add_parser("advisories", help="apply the advisory policy to an audit report")
    kind = sub.add_mutually_exclusive_group(required=True)
    kind.add_argument("--cargo-audit", type=Path)
    kind.add_argument("--pip-audit", type=Path)
    _policy_options(sub)
    sub = subs.add_parser("deny-waivers", help="every deny.toml ignore needs an expiring waiver")
    sub.add_argument("--deny-toml", type=Path, default=REPO / "deny.toml")
    _policy_options(sub)
    sub = subs.add_parser("manifest-attach", help="attach an SBOM to a release-manifest artifact (provisional)")
    sub.add_argument("--manifest", type=Path, required=True)
    sub.add_argument("--artifact", required=True)
    sub.add_argument("--sbom", type=Path, required=True)
    sub = subs.add_parser("manifest-verify", help="every artifact carries a valid SBOM by hash (provisional)")
    sub.add_argument("--manifest", type=Path, required=True)
    sub = subs.add_parser("gate", help="required results and jobs all passed")
    sub.add_argument("--pins", type=Path, default=HERE / "pins.toml")
    sub.add_argument("--results", type=Path, help="folder of <check>.result.json files")
    sub.add_argument("--needs-json", help="toJSON(needs) of the GitHub Actions gate job")
    sub.add_argument("--results-only", action="store_true", help="check the required results, not the jobs")
    _record_parser(subs)
    _planted_parser(subs)
    _patched_parsers(subs)
    return top


def _record_parser(subs) -> None:
    sub = subs.add_parser("record", help="write <check>.result.json for the gate")
    sub.add_argument("--out", type=Path, required=True, help="results folder")
    sub.add_argument("--check", required=True, type=_check_name, help="the result's name, [a-z0-9-]+")
    sub.add_argument("--tool", required=True)
    sub.add_argument("--version-output", required=True, help="the tool's --version output")
    sub.add_argument("--exit-code", type=int, required=True)
    sub.add_argument("--target", required=True)
    sub.add_argument("--findings-file", type=Path, help="the step's output; its lines become findings")


def _planted_parser(subs) -> None:
    sub = subs.add_parser("planted", help="prove the planted vulnerable crate failed both tools")
    sub.add_argument("--audit-report", type=Path, required=True)
    sub.add_argument("--audit-exit", type=int, required=True)
    sub.add_argument("--deny-output", type=Path, required=True, help="cargo deny --format json output (JSON lines)")
    sub.add_argument("--deny-exit", type=int, required=True)
    sub.add_argument("--id", default=planted.PLANTED_ID)
    _policy_options(sub)


def _patched_parsers(subs) -> None:
    subs.add_parser("patched-crates", help="every path-patched crate is recorded and equals its upstream (offline)")
    sub = subs.add_parser("patched-sbom", help="write the patched-crates SBOM from cargo metadata")
    sub.add_argument("--metadata", type=Path, required=True, help="cargo metadata --format-version 1 output")
    sub.add_argument("--out", type=Path, required=True)
    subs.add_parser("patched-download", help="each recorded upstream is the real crates.io crate (network)")


def report(command: str, findings: list[str], ok: str, notes: list[str] | None = None) -> int:
    for line in notes or []:
        print(f"note: {line}", file=sys.stderr)
    for line in findings:
        print(line)
    if findings:
        print(f"supply chain {command}: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(f"supply chain {command}: OK ({ok})")
    return 0


def cmd_sbom(args) -> int:
    if bool(args.dev_sbom) != bool(args.metadata) or (args.dev_sbom and not args.lock):
        print("sbom: --dev-sbom and --metadata go together, with --lock", file=sys.stderr)
        return 2
    dev, problems = dev_only.dev_only(args.metadata, args.lock) if args.metadata else (None, [])
    findings, components, packages = sbom_check.check(args.sboms, args.lock, args.require,
                                                      args.dev_sbom, None if problems else dev)
    findings = problems + findings
    lock = f", {packages} lock packages" if args.lock else ""
    covered = f" ({len(dev)} of them in the dev-only SBOM)" if args.dev_sbom and dev and not findings else ""
    return report("sbom", findings, f"{len(args.sboms)} SBOMs, {components} components{lock}{covered}")


def cmd_dev_sbom(args) -> int:
    args.out.unlink(missing_ok=True)  # a failed run leaves no earlier dev SBOM behind
    bom, problems = dev_sbom.build(args.metadata, args.lock)
    if bom is None:
        return report("dev-sbom", problems, "")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(bom, indent=2) + "\n", encoding="utf-8")
    return report("dev-sbom", [], f"{len(bom['components'])} dev-only packages in {args.out.as_posix()}")


def cmd_advisories(args) -> int:
    path = args.cargo_audit or args.pip_audit
    data, error = advisories.read_json(path)
    if error:
        return report("advisories", [error], "")
    parsed = advisories.parse_cargo_audit(data) if args.cargo_audit else advisories.parse_pip_audit(data)
    failures, notes = advisories.evaluate(parsed, waivers_mod.load(args.waivers), args.today)
    ok = f"{parsed.source}, {parsed.dependencies} dependencies, {len(parsed.advisories)} advisories, " \
         f"{parsed.warnings} warnings"
    return report("advisories", failures, ok, notes)


def cmd_deny_waivers(args) -> int:
    findings, count = deny_waivers.check(args.deny_toml, waivers_mod.load(args.waivers), args.today)
    return report("deny-waivers", findings, f"{count} ignored advisories, each with a valid waiver")


def cmd_manifest(args) -> int:
    try:
        if args.command == "manifest-attach":
            digest = manifest.attach(args.manifest, args.artifact, args.sbom)
            return report(args.command, [], f"{args.artifact} carries {args.sbom.name} sha256 {digest}")
        findings, count = manifest.verify(args.manifest)
    except manifest.ManifestError as error:
        return report(args.command, [str(error)], "")
    return report(args.command, findings, f"{count} artifacts, each with a valid SBOM")


def cmd_gate(args) -> int:
    try:
        pins = gate.load_pins(args.pins)
    except gate.PinsError as error:
        return report("gate", [str(error)], "")
    if args.results_only:
        if args.needs_json is not None or args.results is None:
            return report("gate", ["--results-only takes --results and no --needs-json"], "")
        pins["gate"]["required_jobs"] = []
    findings, count = gate.run(args.results, pins, args.needs_json)
    return report("gate", findings, f"{count} required results and jobs passed")


def cmd_record(args) -> int:
    findings = []
    if args.findings_file is not None and args.findings_file.is_file():
        text = args.findings_file.read_text(encoding="utf-8", errors="replace")
        findings = [line for line in text.splitlines() if line.strip()][:500]
    result = gate.make_result(args.check, args.tool, args.version_output, args.exit_code, findings, args.target)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{args.check}.result.json"
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"supply chain record: {path.as_posix()} outcome {result['outcome']}")
    return 0


def cmd_planted(args) -> int:
    problems = planted.verify(args.audit_report, args.audit_exit, args.deny_output, args.deny_exit,
                              waivers_mod.load(args.waivers), args.today, args.id)
    return report("planted", problems, f"{args.id} failed cargo-audit, cargo-deny and the 02#24 policy")


def cmd_patched_crates(args) -> int:
    findings, count = patched_crates.check(REPO)
    verified = patched_crates.verified_count()
    return report("patched-crates", findings, f"{count} patched crates recorded; {verified} compared file by file with "
                  f"their upstream outside their recorded changes, {count - verified} recorded only (manifest, "
                  f"lock entry, PATCHES.md)")


def cmd_patched_sbom(args) -> int:
    findings, shipped, dev = patched_sbom.write(args.metadata, args.out)
    return report("patched-sbom", findings, f"{shipped} shipped and {dev} dev-only patched crates in "
                  f"{args.out.as_posix()}")


def cmd_patched_download(args) -> int:
    findings, count = patched_download.verify()
    return report("patched-download", findings, f"{count} recorded upstreams equal crates.io")


COMMANDS = {"sbom": cmd_sbom, "dev-sbom": cmd_dev_sbom, "advisories": cmd_advisories,
            "deny-waivers": cmd_deny_waivers,
            "manifest-attach": cmd_manifest, "manifest-verify": cmd_manifest, "gate": cmd_gate,
            "record": cmd_record, "planted": cmd_planted, "patched-crates": cmd_patched_crates,
            "patched-sbom": cmd_patched_sbom, "patched-download": cmd_patched_download}


def main(argv: list[str] | None = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit as stop:  # argparse exits 2 on a usage error and 0 on --help
        return int(stop.code or 0)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
