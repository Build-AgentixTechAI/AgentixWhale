"""Judge an strace record of one run for the 02#2 egress check (02 §5.11). Standard library only.

The record comes from `strace -f -q -e trace=connect,sendto,sendmsg,sendmmsg,io_uring_setup -o FILE`. Findings are
typed, so a caller can tell "egress seen" from "evidence unusable":

- `egress`: an IPv4/IPv6 destination other than exactly 127.0.0.1 in connect/sendto/sendmsg/sendmmsg (02 §5.11
  names 127.0.0.1; `::1` and other 127/8 addresses are findings too; `::ffff:127.0.0.1` is 127.0.0.1);
- `unreadable`: a traced call whose address cannot be read (a changed strace format fails, never passes);
- `io_uring`: io_uring was set up, so connections may bypass the traced syscalls;
- `incomplete`: the record is empty, has no `+++ exited` record, or a process was killed by a signal (the caller
  checks the traced command's own exit status);
- `no_contact`: no connect() reached the loopback model's port; `no_chat`: the model logged no chat completion.
Unix-domain, netlink and unspecified families are not network egress. sendto/sendmsg without an address use the
socket's connect(), which is judged itself.

    check_egress.py --trace T --model-port P --model-log L                 # exit 0: clean
    check_egress.py --trace T --model-port P --model-log L --expect-egress-to 192.0.2.1
                                                  # exit 0 only if the ONLY findings are egress to that address
"""

from __future__ import annotations

import argparse
import ipaddress
import re
import sys
from pathlib import Path

CALLS = ("connect", "sendto", "sendmsg", "sendmmsg")
LINE = re.compile(r"^(?:\[pid\s+)?(\d+)\]?\s+(\w+)\(")
ADDRESS = re.compile(r"sa_family=(AF_[A-Z0-9]+)((?:[^{}]|\{[^{}]*\})*)\}")
V4 = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([^"]+)"\)')
V6 = re.compile(r'sin6_port=htons\((\d+)\).*?inet_pton\(AF_INET6, "([^"]+)"')
EXITED = re.compile(r"^(\d+)\s+\+\+\+ exited with (\d+) \+\+\+")
KILLED = re.compile(r"^(\d+)\s+\+\+\+ killed by (\S+)")
NOT_NETWORK = {"AF_UNIX", "AF_LOCAL", "AF_NETLINK", "AF_UNSPEC"}
ALLOWED = ipaddress.ip_address("127.0.0.1")


def _host(family: str, rest: str) -> tuple[int, str] | None:
    found = V4.search(rest) if family == "AF_INET" else V6.search(rest) if family == "AF_INET6" else None
    return (int(found.group(1)), found.group(2)) if found else None


def judge(trace: str, model_port: int, model_log: str) -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    reached = False
    lines = [line for line in trace.splitlines() if line.strip()]
    if not lines:
        return [("incomplete", "the trace is empty")]
    for line in lines:
        head = LINE.match(line)
        if "resumed>" in line:
            continue  # the address was on the matching <unfinished ...> line
        call = head.group(2) if head else None
        if call == "io_uring_setup":
            findings.append(("io_uring", f"io_uring was set up; connections may bypass the trace: {line[:120]}"))
            continue
        if call not in CALLS:
            continue
        addresses = ADDRESS.findall(line)
        if call == "connect" and not addresses:
            findings.append(("unreadable", f"connect() with no readable address: {line.strip()[:160]}"))
            continue
        for family, rest in addresses:
            if family in NOT_NETWORK:
                continue
            parsed = _host(family, rest)
            if parsed is None:
                findings.append(("unreadable", f"{call}() of family {family} with no readable address: "
                                               f"{line.strip()[:160]}"))
                continue
            port, host = parsed
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                findings.append(("unreadable", f"{call}() to an unparseable address {host!r}"))
                continue
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            if ip != ALLOWED:
                findings.append(("egress", f"{call}() to {host}:{port}, not 127.0.0.1"))
            elif call == "connect" and port == model_port:
                reached = True
    exits = [m.groups() for m in (EXITED.match(line) for line in lines) if m]
    killed = [m.groups() for m in (KILLED.match(line) for line in lines) if m]
    if not exits:
        findings.append(("incomplete", "the trace has no exit record (strace must run with one -q, not -qq)"))
    for pid, signal in killed:
        findings.append(("incomplete", f"process {pid} was killed by {signal}"))
    if not reached:
        findings.append(("no_contact", f"no connect() to 127.0.0.1:{model_port}: the run never reached the model"))
    if "POST " not in model_log or "/chat/completions" not in model_log:
        findings.append(("no_chat", "the loopback model logged no chat completion"))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--model-port", type=int, required=True)
    parser.add_argument("--model-log", type=Path, required=True)
    parser.add_argument("--expect-egress-to", help="negative control: the only findings must be egress to this")
    args = parser.parse_args(argv)
    try:
        trace = args.trace.read_text(encoding="utf-8", errors="replace")
        model_log = args.model_log.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        print(f"egress: cannot read the evidence: {error}")
        return 1
    findings = judge(trace, args.model_port, model_log)
    for kind, message in findings:
        print(f"{kind}: {message}")
    if args.expect_egress_to:
        target = f" to {args.expect_egress_to}:"
        ok = bool(findings) and all(kind == "egress" and target in message for kind, message in findings)
        print(f"egress negative control: {'refused as expected' if ok else 'NOT as expected'}")
        return 0 if ok else 1
    if findings:
        print(f"egress: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print("egress: OK (every traced destination was 127.0.0.1 and the loopback model answered)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
