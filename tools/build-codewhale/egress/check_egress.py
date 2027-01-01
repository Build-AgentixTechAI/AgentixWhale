"""Judge an `strace -f -e trace=connect` record of one run for the 02#2 egress check (02 §5.11).

Passes only when every IPv4/IPv6 connect() names a loopback address (127.0.0.0/8, ::1, ::ffff:127.x) AND at least
one of them reached the loopback model stand-in's port (a positive control: the run really talked to a model)
AND the stand-in logged a chat completion. Unix-domain, netlink and unspecified families are not network egress.
A connect() line that cannot be read is a finding, so a changed strace format fails instead of passing.

    python check_egress.py --trace trace.txt --model-port 43123 --model-log model.log
"""

from __future__ import annotations

import argparse
import ipaddress
import re
import sys
from pathlib import Path

CONNECT = re.compile(r"connect\(\d+, \{sa_family=(AF_[A-Z0-9]+)(.*?)\}, \d+\)")
V4 = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([^"]+)"\)')
V6 = re.compile(r'sin6_port=htons\((\d+)\).*?inet_pton\(AF_INET6, "([^"]+)"')
NOT_NETWORK = {"AF_UNIX", "AF_LOCAL", "AF_NETLINK", "AF_UNSPEC"}


def judge(trace: str, model_port: int, model_log: str) -> list[str]:
    findings, reached = [], False
    for line in trace.splitlines():
        if "connect(" not in line or "resumed>" in line:
            continue
        match = CONNECT.search(line)
        if not match:
            findings.append(f"unreadable connect() record: {line.strip()[:160]}")
            continue
        family, rest = match.groups()
        if family in NOT_NETWORK:
            continue
        address = V4.search(rest) if family == "AF_INET" else V6.search(rest) if family == "AF_INET6" else None
        if not address:
            findings.append(f"connect() of family {family} with no readable address: {line.strip()[:160]}")
            continue
        port, host = int(address.group(1)), address.group(2)
        ip = ipaddress.ip_address(host)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_loopback:
            findings.append(f"egress to {host}:{port}, not loopback")
        elif port == model_port:
            reached = True
    if not reached:
        findings.append(f"no connect() to the loopback model on port {model_port}: the run never reached a model")
    if "/chat/completions" not in model_log:
        findings.append("the loopback model logged no chat completion")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--model-port", type=int, required=True)
    parser.add_argument("--model-log", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        trace = args.trace.read_text(encoding="utf-8", errors="replace")
        model_log = args.model_log.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        print(f"egress: cannot read the evidence: {error}")
        return 1
    findings = judge(trace, args.model_port, model_log)
    for line in findings:
        print(line)
    if findings:
        print(f"egress: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print("egress: OK (every connect() was loopback and the loopback model was reached)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
