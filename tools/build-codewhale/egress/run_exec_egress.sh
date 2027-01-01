#!/usr/bin/env bash
# The CLI-only egress check of 02#2 (02 §5.11, engine/GATES.md section 5), for a Linux CI job that already built
# target/debug/codewhale and has strace. Nothing here can reach outside the runner:
# - enforcement: the checks run in a fresh unprivileged network namespace (`unshare -rn`, never sudo), proved by
#   its own identity and by having only a down `lo` and no route before `lo` is brought up. No host firewall or host
#   interface is touched. An attempt to reach another address fails with ENETUNREACH and sends no packet.
# - evidence: strace records connect/sendto/sendmsg/sendmmsg and io_uring_setup of the whole process tree;
#   check_egress.py fails on any destination other than 127.0.0.1, on unreadable records, on io_uring, on an
#   incomplete trace, and without real model contact.
# Steps: (1) positive control: a client that talks to the loopback model passes; (2) negative control: the same
# client plus a UDP connect and sendto to TEST-NET 192.0.2.1 must yield egress findings to that address and nothing
# else; (3) `codewhale exec` with a cleared environment (no telemetry variable), a temporary home and engine home,
# answered by the loopback model: it must print the model's reply, pass the checker, and leave no telemetry file
# anywhere in the sandbox. Limits: a connection made by a path strace cannot see (other than io_uring, which fails
# the check) would not be recorded, but the namespace still keeps it from leaving the runner.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
work=""
model_pid=""
fail() { echo "egress: $*"; exit 1; }
cleanup() {
  if [[ "$model_pid" =~ ^[1-9][0-9]*$ ]] && grep -qa loopback_model.py "/proc/$model_pid/cmdline" 2>/dev/null; then
    kill -- "$model_pid" 2>/dev/null || true  # only our own stand-in, never a recycled PID
  fi
  if [[ -n "$work" && -d "$work" && "$(basename "$work")" == egress.* ]]; then rm -rf -- "$work"; fi
}
trap cleanup EXIT
TRACE_SET="connect,sendto,sendmsg,sendmmsg,io_uring_setup"

command -v strace >/dev/null 2>&1 || fail "strace is not installed"
bin="${CODEWHALE_BIN:-target/debug/codewhale}"
[ -x "$bin" ] || fail "the codewhale binary $bin is not executable"
bin="$(realpath "$bin")"

# Enter a fresh network namespace, unprivileged only (no sudo: repository code never runs as root). No flag or
# environment variable decides whether we are isolated: the inner half proves it itself before touching a link.
if [ "${1:-}" != "--inner" ]; then
  outer_ns="$(readlink /proc/self/ns/net 2>/dev/null)" || fail "cannot read this process's network namespace"
  unshare -rn true 2>/dev/null || fail "an unprivileged network namespace is not available (unshare -rn failed)"
  exec unshare -rn -- bash "$0" --inner "$outer_ns"
fi
inner_ns="$(readlink /proc/self/ns/net 2>/dev/null)" || fail "cannot read the namespace's identity"
[ -n "${2:-}" ] && [ "$inner_ns" != "$2" ] || fail "not in a new network namespace ($inner_ns)"
links="$(ip -o link show)" || fail "cannot list the namespace's interfaces"
names="$(printf '%s\n' "$links" | awk -F': ' 'NF > 1 {print $2}')"
[ "$names" = "lo" ] || fail "the namespace has interfaces other than lo: $names"
printf '%s\n' "$links" | grep -q 'state DOWN' || fail "lo is not down in the fresh namespace"
routes4="$(ip route show)" || fail "cannot list IPv4 routes"
routes6="$(ip -6 route show)" || fail "cannot list IPv6 routes"
[ -z "$routes4$routes6" ] || fail "the fresh namespace already has routes"
ip link set lo up || fail "cannot bring lo up in the namespace"
after4="$(ip route show)" || fail "cannot list IPv4 routes after lo up"
after6="$(ip -6 route show)" || fail "cannot list IPv6 routes after lo up"
[ -z "$after4" ] || fail "the namespace has IPv4 routes after lo up"
[ -z "$(printf '%s\n' "$after6" | grep -v -e '^::1 ' -e '^$' || true)" ] || fail "the namespace has IPv6 routes beyond ::1"
as_user=()

work="$(mktemp -d "${TMPDIR:-/tmp}/egress.XXXXXX")"

"${as_user[@]}" python3 -I "$here/loopback_model.py" --port-file "$work/port" --log "$work/model.log" &
model_pid=$!
for _ in $(seq 1 100); do [ -s "$work/port" ] && break; sleep 0.1; done
[ -s "$work/port" ] || fail "the loopback model did not start"
port="$(cat "$work/port")"

client() { # $1 = also try 192.0.2.1
  cat <<PY
import json, socket, urllib.request
r = urllib.request.Request("http://127.0.0.1:$port/v1/chat/completions", data=b'{"stream":true}', method="POST")
assert "loopback-7f3a91" in urllib.request.urlopen(r, timeout=10).read().decode()
if $1:
    for send in (lambda s: s.connect(("192.0.2.1", 9)), lambda s: s.sendto(b"x", ("192.0.2.1", 9))):
        try:
            send(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        except OSError:
            pass
PY
}
check() { python3 -I "$here/check_egress.py" --trace "$1" --model-port "$port" --model-log "$work/model.log" "${@:2}"; }

: > "$work/model.log"
timeout 60 "${as_user[@]}" strace -f -q -e "trace=$TRACE_SET" -o "$work/positive.trace" python3 -I -c "$(client False)"
check "$work/positive.trace" || fail "the positive control did not pass"

: > "$work/model.log"
timeout 60 "${as_user[@]}" strace -f -q -e "trace=$TRACE_SET" -o "$work/negative.trace" python3 -I -c "$(client True)"
check "$work/negative.trace" --expect-egress-to 192.0.2.1 || fail "the negative control was not refused as expected"

: > "$work/model.log"
mkdir -p "$work/home" "$work/engine" "$work/workspace" "$work/tmp"
: > "$work/config.toml"
(cd "$work/workspace" && timeout 300 "${as_user[@]}" env -i PATH="$PATH" TMPDIR="$work/tmp" HOME="$work/home" USERPROFILE="$work/home" \
   CODEWHALE_HOME="$work/engine" CODEWHALE_CONFIG_PATH="$work/config.toml" \
   DEEPSEEK_API_KEY="synthetic-egress-key" DEEPSEEK_BASE_URL="http://127.0.0.1:$port/v1" \
   strace -f -q -e "trace=$TRACE_SET" -o "$work/run.trace" "$bin" exec "Reply with the word you were given" \
   > "$work/stdout.txt" 2> "$work/stderr.txt") || { cat "$work/stderr.txt"; fail "codewhale exec failed or timed out"; }
grep -q "loopback-7f3a91" "$work/stdout.txt" || { cat "$work/stdout.txt"; fail "the reply did not come from the loopback model"; }
check "$work/run.trace" || fail "the codewhale exec run did not pass the checker"
leaks="$(find "$work" \( -name telemetry -o -name dryrun.jsonl -o -name buffer.jsonl \) -print)"
[ -z "$leaks" ] || fail "telemetry files were written: $leaks"
echo "egress: OK (positive and negative controls as expected; codewhale exec reached only 127.0.0.1; no telemetry)"
