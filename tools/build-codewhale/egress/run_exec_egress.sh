#!/usr/bin/env bash
# The CLI-only egress check of 02#2 (02 §5.11, engine/GATES.md section 5), for a Linux CI job that already built
# target/debug/codewhale. Loopback only: a stdlib model stand-in on 127.0.0.1, a synthetic key, a temporary home
# and engine home, every telemetry variable unset (the environment is cleared), and `strace -f -e trace=connect`
# recording every connect() of the process tree. No firewall or host change.
#
# 1. Negative control: a real strace record of a UDP connect() to 192.0.2.1 (TEST-NET-1; a UDP connect sends no
#    packet) must FAIL the checker, so the checker is proved on real strace output.
# 2. The run: `codewhale exec` answered by the stand-in must PASS: every connect() loopback and the model reached.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
bin="$(realpath "${CODEWHALE_BIN:-target/debug/codewhale}")"
work="$(mktemp -d)"
trap 'kill "${model_pid:-0}" 2>/dev/null || true; rm -rf "$work"' EXIT
command -v strace >/dev/null || { echo "egress: strace is not installed"; exit 1; }

strace -f -qq -e trace=connect -o "$work/negative.trace" \
  python3 -I -c 'import socket; s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("192.0.2.1", 9))'
echo "POST /v1/chat/completions" > "$work/negative.log"
if python3 -I "$here/check_egress.py" --trace "$work/negative.trace" --model-port 9 --model-log "$work/negative.log"; then
  echo "egress: the negative control passed; the checker does not see real egress"; exit 1
fi
echo "egress: negative control refused as expected"

python3 -I "$here/loopback_model.py" --port-file "$work/port" --log "$work/model.log" &
model_pid=$!
for _ in $(seq 1 100); do [ -s "$work/port" ] && break; sleep 0.05; done
port="$(cat "$work/port")"
mkdir -p "$work/home" "$work/engine" "$work/workspace"
: > "$work/config.toml"
(cd "$work/workspace" && env -i PATH="$PATH" HOME="$work/home" USERPROFILE="$work/home" \
   CODEWHALE_HOME="$work/engine" CODEWHALE_CONFIG_PATH="$work/config.toml" \
   DEEPSEEK_API_KEY="synthetic-egress-key" DEEPSEEK_BASE_URL="http://127.0.0.1:$port/v1" \
   strace -f -qq -e trace=connect -o "$work/run.trace" "$bin" exec "Reply with egress-ok" \
   > "$work/stdout.txt" 2> "$work/stderr.txt") || { echo "egress: codewhale exec failed"; cat "$work/stderr.txt"; exit 1; }
grep -q "egress-ok" "$work/stdout.txt" || { echo "egress: the reply did not come from the stand-in"; cat "$work/stdout.txt"; exit 1; }
python3 -I "$here/check_egress.py" --trace "$work/run.trace" --model-port "$port" --model-log "$work/model.log"
test ! -e "$work/engine/telemetry" || { echo "egress: a telemetry folder was written"; exit 1; }
echo "egress: no telemetry folder in the engine home"
