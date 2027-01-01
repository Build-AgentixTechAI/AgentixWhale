#!/usr/bin/env bash
# Runs INSIDE the 02#2 egress container (engine/GATES.md section 5), started by run_container_egress.sh with
# --network none, a read-only root, bounded tmpfs, no capabilities, no-new-privileges, the default seccomp profile,
# a non-root user and no mount. It changes no interface: it only proves the isolation, then runs the same positive
# and negative controls and the `codewhale exec` run as run_exec_egress.sh, judged by check_egress.py.
set -euo pipefail
here=/opt/egress
bin="$here/codewhale"
work=""
model_pid=""
fail() { echo "egress: $*"; exit 1; }
cleanup() {
  if [[ "$model_pid" =~ ^[1-9][0-9]*$ ]] && grep -qa loopback_model.py "/proc/$model_pid/cmdline" 2>/dev/null; then
    kill -- "$model_pid" 2>/dev/null || true
  fi
  if [[ -n "$work" && -d "$work" && "$(basename "$work")" == egress.* ]]; then rm -rf -- "$work"; fi
}
trap cleanup EXIT
TRACE_SET="connect,sendto,sendmsg,sendmmsg,io_uring_setup"
[ "$(id -u)" != 0 ] || fail "the container runs as root"
inner_ns="$(readlink /proc/self/ns/net)" || fail "cannot read the container's network namespace"
[ -n "${EGRESS_HOST_NS:-}" ] && [ "$inner_ns" != "$EGRESS_HOST_NS" ] || fail "the container shares the runner's network namespace"
links="$(ip -o link show)" || fail "cannot list interfaces"
up="$(ip -o link show up)" || fail "cannot list interfaces that are up"
[ "$(printf '%s\n' "$up" | awk -F': ' 'NF > 1 {print $2}')" = lo ] || fail "interfaces other than lo are up"
for link in $(printf '%s\n' "$links" | awk -F': ' 'NF > 1 {print $2}'); do
  [ "$link" = lo ] || [[ "$link" == *@NONE ]] || fail "the container has interface $link"
done
routes4="$(ip route show)" || fail "cannot list IPv4 routes"
routes6="$(ip -6 route show)" || fail "cannot list IPv6 routes"
[ -z "$routes4" ] || fail "the container has IPv4 routes"
[ -z "$(printf '%s\n' "$routes6" | grep -v -e '^::1 ' -e '^$' || true)" ] || fail "the container has IPv6 routes"
ip -o addr show dev lo | grep -q ' 127.0.0.1/8 ' || fail "lo has no 127.0.0.1"
echo "egress: isolation proved (own namespace $inner_ns, lo only, no route)"
# The engine's HTTP client builds a TLS verifier from the system trust store even for a loopback http URL;
# with no CA bundle it fails before any request ("builder error", run 53181500906). Prove the store is there.
[ -s /etc/ssl/certs/ca-certificates.crt ] || fail "the image has no system CA bundle, so the engine cannot build its client"

work="$(mktemp -d "${TMPDIR:-/tmp}/egress.XXXXXX")"

python3 -I "$here/loopback_model.py" --port-file "$work/port" --log "$work/model.log" &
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
timeout 60 strace -f -q -e "trace=$TRACE_SET" -o "$work/positive.trace" python3 -I -c "$(client False)"
check "$work/positive.trace" || fail "the positive control did not pass"

: > "$work/model.log"
timeout 60 strace -f -q -e "trace=$TRACE_SET" -o "$work/negative.trace" python3 -I -c "$(client True)"
check "$work/negative.trace" --expect-egress-to 192.0.2.1 || fail "the negative control was not refused as expected"

: > "$work/model.log"
mkdir -p "$work/home" "$work/engine" "$work/workspace" "$work/tmp"
: > "$work/config.toml"
# The environment of the green exec harness (crates/tui/tests/integration/exec_prompt_input.rs run_exec): base URL
# at the server root, both provider and generic variables, a pinned model, --workspace and --no-project-config.
sealed=(env -i PATH="$PATH" TMPDIR="$work/tmp" TERM=dumb LANG=C.UTF-8 HOME="$work/home" USERPROFILE="$work/home"
  XDG_CONFIG_HOME="$work/home/.config" CODEWHALE_HOME="$work/engine" CODEWHALE_CONFIG_PATH="$work/config.toml"
  DEEPSEEK_API_KEY="synthetic-egress-key" DEEPSEEK_BASE_URL="http://127.0.0.1:$port"
  CODEWHALE_BASE_URL="http://127.0.0.1:$port" DEEPSEEK_MODEL="egress-model" CODEWHALE_MODEL="egress-model"
  RUST_LOG=warn)
mkdir -p "$work/home/.config"
set +e
(cd "$work/workspace" && timeout 300 "${sealed[@]}" strace -f -q -e "trace=$TRACE_SET" -o "$work/run.trace" \
   "$bin" --workspace "$work/workspace" --no-project-config exec "Reply with the word you were given" \
   > "$work/stdout.txt" 2> "$work/stderr.txt")
exec_exit=$?
set -e
sanitize() { sed -e 's/synthetic-egress-key/[synthetic key]/g' "$1" | head -c 20000 || true; }
if [ "$exec_exit" -ne 0 ]; then
  echo "egress: codewhale exec exited $exec_exit; stderr (sanitized):"; sanitize "$work/stderr.txt"
  (cd "$work/workspace" && timeout 120 "${sealed[@]}" "$bin" --workspace "$work/workspace" --no-project-config doctor \
     > "$work/doctor.txt" 2>&1) || true
  echo "egress: codewhale doctor (sanitized, inside the isolated container):"; sanitize "$work/doctor.txt"
  echo "egress: the trace of the failed run, judged anyway:"
  check "$work/run.trace" || true
  fail "codewhale exec failed before a reply, so this is no egress proof"
fi
grep -q "loopback-7f3a91" "$work/stdout.txt" || { cat "$work/stdout.txt"; fail "the reply did not come from the loopback model"; }
check "$work/run.trace" || fail "the codewhale exec run did not pass the checker"
leaks="$(find "$work" \( -name telemetry -o -name dryrun.jsonl -o -name buffer.jsonl \) -print)"
[ -z "$leaks" ] || fail "telemetry files were written: $leaks"
echo "egress: OK (positive and negative controls as expected; codewhale exec reached only 127.0.0.1; no telemetry)"
