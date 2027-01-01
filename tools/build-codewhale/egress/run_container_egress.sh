#!/usr/bin/env bash
# Host side of the 02#2 container egress check (engine/GATES.md section 5), for a Linux CI job that built the
# locked codewhale CLI. It builds an image from a scoped context that holds only the binary, the three egress
# scripts and the Dockerfile (no repository, git data, home or credential), checks that every runtime library of
# the binary resolves inside the image, then runs the check with the preflight's flags. No host setting changes.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
bin="$(realpath "${CODEWHALE_BIN:-target/debug/codewhale}")"
fail() { echo "egress: $*"; exit 1; }
command -v docker >/dev/null 2>&1 || fail "docker is not available on this runner"
[ -x "$bin" ] || fail "the codewhale binary $bin is not executable"
ctx="$(mktemp -d "${RUNNER_TEMP:-/tmp}/egress-ctx.XXXXXX")"
trap 'rm -rf -- "$ctx"' EXIT
cp "$bin" "$ctx/codewhale"
cp "$here/check_egress.py" "$here/loopback_model.py" "$here/container_egress.sh" "$ctx/"
sed -e '/^USER /,$d' "$here/Dockerfile" > "$ctx/Dockerfile"
cat >> "$ctx/Dockerfile" <<'DOCKER'
RUN apt-get update \
 && apt-get install -y --no-install-recommends libdbus-1-3 ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --chmod=0555 codewhale container_egress.sh check_egress.py loopback_model.py /opt/egress/
USER 10001:10001
WORKDIR /home/egress
DOCKER
image="buildx-egress-check:local"
docker build --pull -q -t "$image" "$ctx" >/dev/null || fail "the egress image could not be built"
hardened=(--rm --network none --read-only --tmpfs /tmp:rw,size=512m --tmpfs /home/egress:rw,size=16m
  --cap-drop ALL --security-opt no-new-privileges --user 10001:10001)
set +e
libs="$(docker run "${hardened[@]}" "$image" ldd /opt/egress/codewhale 2>&1)"
ldd_exit=$?
set -e
echo "$libs"
if [ "$ldd_exit" -ne 0 ]; then
  [[ "$libs" == *"not a dynamic executable"* ]] || fail "ldd could not check the binary (exit $ldd_exit)"
elif [[ "$libs" == *"not found"* ]]; then
  fail "runtime libraries missing in the image"
fi
host_ns="$(readlink /proc/self/ns/net)" || fail "cannot read the runner's network namespace"
docker run "${hardened[@]}" --env EGRESS_HOST_NS="$host_ns" "$image" timeout 900 bash /opt/egress/container_egress.sh
