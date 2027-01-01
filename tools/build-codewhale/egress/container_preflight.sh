#!/usr/bin/env bash
# Capability-only preflight of the container egress check (02#2, engine/GATES.md section 5): no codewhale build.
# Passes only if, in a container run with no network (--network none), read-only root, a bounded tmpfs, every
# capability dropped, no-new-privileges, the default seccomp profile and a non-root user:
#   - the container's network namespace differs from the runner's, has only lo (up, 127.0.0.1) and no route;
#   - strace, unprivileged, can trace its own child and records a connect() (a UDP connect to TEST-NET 192.0.2.1,
#     which cannot leave a network-less namespace) with exit records.
# Nothing is mounted into the container; the probe goes in on stdin. No host setting is changed.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
image="buildx-egress-preflight:local"
fail() { echo "preflight: $*"; exit 1; }
command -v docker >/dev/null 2>&1 || fail "docker is not available on this runner"
docker build --pull -q -t "$image" "$here" >/dev/null || fail "the pinned image could not be built"
host_ns="$(readlink /proc/self/ns/net)" || fail "cannot read the runner's network namespace"
out="$(docker run --rm -i --network none --read-only --tmpfs /tmp:rw,size=16m --tmpfs /home/egress:rw,size=16m \
        --cap-drop ALL --security-opt no-new-privileges --user 10001:10001 "$image" bash -s <<'PROBE'
set -u
echo "ns=$(readlink /proc/self/ns/net)"
echo "links=$(ip -o link show | awk -F': ' '{printf "%s;", $2}')"
echo "up=$(ip -o link show up | awk -F': ' '{printf "%s;", $2}')"
echo "lo=$(ip -o addr show dev lo | awk '{printf "%s;", $4}')"
echo "routes4=$(ip route show | tr '\n' ';')"
echo "routes6=$(ip -6 route show | grep -v '^::1 ' | tr '\n' ';')"
strace -f -q -e trace=connect -o /tmp/t python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect(("192.0.2.1", 9))
except OSError as e:
    print("connect:", e.errno)' ; echo "strace_exit=$?"
echo "trace_connect=$(grep -c 'inet_addr("192.0.2.1")' /tmp/t)"
echo "trace_exit=$(grep -c '+++ exited with' /tmp/t)"
PROBE
)" || fail "the container run failed"
echo "$out"
value() { printf '%s\n' "$out" | sed -n "s/^$1=//p"; }
[ -n "$(value ns)" ] && [ "$(value ns)" != "$host_ns" ] || fail "the container shares the runner's network namespace"
[ "$(value up)" = "lo;" ] || fail "interfaces other than lo are up: $(value up)"
for link in $(value links | tr ';' ' '); do  # a kernel's fallback tunnel devices (tunl0@NONE, sit0@NONE) stay down
  [ "$link" = lo ] || [[ "$link" == *@NONE ]] || fail "the container has interface $link"
done
case "$(value lo)" in *127.0.0.1/8*) ;; *) fail "lo has no 127.0.0.1: $(value lo)";; esac
[ -z "$(value routes4)" ] && [ -z "$(value routes6)" ] || fail "the container has routes"
[ "$(value strace_exit)" = 0 ] || fail "strace could not trace its own child (seccomp or ptrace refused)"
[ "$(value trace_connect)" -ge 1 ] && [ "$(value trace_exit)" -ge 1 ] || fail "strace recorded no connect or exit"
echo "preflight: OK (network none: own namespace, lo only, no route; unprivileged strace traces its child)"
