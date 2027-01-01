#!/usr/bin/env bash
# The CLI-only egress check of 02#2 (02 §5.11, engine/GATES.md section 5), for a Linux CI job that already built
# target/debug/codewhale and has strace. Nothing here can reach outside the runner:
# - enforcement: the checks run in a fresh network namespace (unprivileged `unshare -rn`, else `sudo -n unshare -n`)
#   with only `lo` up and no route; the script verifies that before anything runs. No host firewall or host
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
  if [[ "$model_pid" =~ ^[1-9][0-9]*$ ]]; then kill -- "$model_pid" 2>/dev/null || true; fi
  if [[ -n "$work" && -d "$work" && "$(basename "$work")" == egress.* ]]; then rm -rf -- "$work"; fi
}
trap cleanup EXIT
TRACE_SET="connect,sendto,sendmsg,sendmmsg,io_uring_setup"

command -v strace >/dev/null 2>&1 || fail "strace is not installed"
bin="${CODEWHALE_BIN:-target/debug/codewhale}"
[ -x "$bin" ] || fail "the codewhale binary $bin is not executable"
bin="$(realpath "$bin")"

if [ "${EGRESS_IN_NETNS:-}" != 1 ]; then
  export EGRESS_IN_NETNS=1 CODEWHALE_BIN="$bin"
  if unshare -rn true 2>/dev/null; then
    exec unshare -rn bash "$0"
  elif sudo -n unshare -n true 2>/dev/null; then
    exec sudo -n unshare -n -- env EGRESS_IN_NETNS=1 CODEWHALE_BIN="$bin" PATH="$PATH" \
      EGRESS_UID="$(id -u)" EGRESS_GID="$(id -g)" bash "$0"
  fi
  fail "no network namespace is available (neither unshare -rn nor sudo -n unshare -n)"
fi

# Inside the namespace: loopback up, nothing else.
ip link set lo up || fail "cannot bring lo up in the namespace"
links="$(ip -o link show)" || fail "cannot list the namespace's interfaces"
up="$(printf '%s\n' "$links" | awk -F': ' '$2 != "lo" && $3 ~ /[<,]UP[,>]/ {print $2}')"
[ -z "$up" ] || fail "the namespace has other interfaces up: $up"  # down tunnel devices (sit0, tunl0) carry nothing
routes4="$(ip route show)" || fail "cannot list IPv4 routes"
routes6="$(ip -6 route show)" || fail "cannot list IPv6 routes"
[ -z "$routes4" ] || fail "the namespace has IPv4 routes: $routes4"
[ -z "$(printf '%s\n' "$routes6" | grep -v -e '^::1 ' -e '^$' || true)" ] || fail "the namespace has IPv6 routes"
as_user=()
if [ -n "${EGRESS_UID:-}" ]; then as_user=(setpriv "--reuid=$EGRESS_UID" "--regid=$EGRESS_GID" --init-groups --); fi

work="$(mktemp -d "${TMPDIR:-/tmp}/egress.XXXXXX")"
chmod 755 "$work"
[ -z "${EGRESS_UID:-}" ] || chown "$EGRESS_UID:$EGRESS_GID" "$work"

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

timeout 60 "${as_user[@]}" strace -f -q -e "trace=$TRACE_SET" -o "$work/positive.trace" python3 -I -c "$(client False)"
check "$work/positive.trace" || fail "the positive control did not pass"

timeout 60 "${as_user[@]}" strace -f -q -e "trace=$TRACE_SET" -o "$work/negative.trace" python3 -I -c "$(client True)"
check "$work/negative.trace" --expect-egress-to 192.0.2.1 || fail "the negative control was not refused as expected"

: > "$work/model.log"
mkdir -p "$work/home" "$work/engine" "$work/workspace" "$work/tmp"
: > "$work/config.toml"
[ -z "${EGRESS_UID:-}" ] || chown -R "$EGRESS_UID:$EGRESS_GID" "$work"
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
