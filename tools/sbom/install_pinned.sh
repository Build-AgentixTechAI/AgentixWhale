#!/usr/bin/env bash
# Download one pinned supply-chain tool (02#24), check its sha256 and put its binary on the PATH.
# CI only (.github/workflows/buildx-supply-chain.yml). The values come from the environment, which the workflow
# sets from its pins; tests/test_workflow.py keeps those equal to tools/sbom/pins.toml.
#   TOOL     binary name, e.g. cargo-deny
#   VERSION  pinned version; `cargo <subcommand> --version` must print it (cargo must be installed)
#   ASSET    release asset file name
#   SHA256   the asset's sha256
#   URL      the asset's download URL
# A failed download, a digest mismatch, a missing binary or a wrong version exits nonzero.
set -euo pipefail

for name in TOOL VERSION ASSET SHA256 URL; do
  if [ -z "${!name:-}" ]; then
    echo "install_pinned: $name is not set" >&2
    exit 2
  fi
done

work="$(mktemp -d)"
bin_dir="${RUNNER_TEMP:-$work}/supply-chain-bin"
mkdir -p "$bin_dir" "$work/unpack"

curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 \
  --output "$work/$ASSET" "$URL"
(cd "$work" && echo "$SHA256  $ASSET" | sha256sum --check --strict -)

case "$ASSET" in
  *.tar.gz | *.tgz) tar -xzf "$work/$ASSET" -C "$work/unpack" ;;
  *.tar.xz) tar -xJf "$work/$ASSET" -C "$work/unpack" ;;
  *) echo "install_pinned: unknown archive type $ASSET" >&2; exit 2 ;;
esac

# The layout inside each archive differs; exactly one file named like the binary must be in it.
mapfile -t matches < <(find "$work/unpack" -type f -name "$TOOL")
if [ "${#matches[@]}" -ne 1 ]; then
  echo "install_pinned: ${#matches[@]} files named $TOOL in $ASSET, need exactly 1" >&2
  exit 1
fi
found="${matches[0]}"
install -m 0755 "$found" "$bin_dir/$TOOL"

# Asked through cargo, as the scans call it (`cargo deny`, `cargo audit`, `cargo cyclonedx`).
version_output="$(PATH="$bin_dir:$PATH" cargo "${TOOL#cargo-}" --version)"
case "$version_output" in
  *"$VERSION"*) ;;
  *) echo "install_pinned: $TOOL --version printed '$version_output', pinned $VERSION" >&2; exit 1 ;;
esac

if [ -n "${GITHUB_PATH:-}" ]; then
  echo "$bin_dir" >> "$GITHUB_PATH"
fi
echo "install_pinned: $TOOL $VERSION ($SHA256) installed in $bin_dir"
