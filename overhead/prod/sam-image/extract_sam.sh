#!/usr/bin/env bash
# Put the Agent Mesh binary of a release into this directory as ./sam, taken from the release's app
# image archive (Solace Product Portal, Images/<arch>/, a `docker save` archive). That is the binary
# the deployable image runs. The CLI archive's binary is built without the Solace client and cannot
# connect to the broker this benchmark uses.
#
#   overhead/prod/sam-image/extract_sam.sh <path to the app image archive>
set -euo pipefail
archive="${1:?path to the release app image archive (.tar or .tar.gz)}"
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/image"
tar -xf "$archive" -C "$work/image"
found=""
for layer in "$work"/image/*.tar "$work"/image/blobs/sha256/*; do
  [ -f "$layer" ] || continue
  if tar -tf "$layer" 2>/dev/null | grep -qx 'usr/local/bin/sam'; then found="$layer"; fi
done
[ -n "$found" ] || { echo "no usr/local/bin/sam in the image layers of $archive" >&2; exit 1; }
tar -xf "$found" -C "$work" usr/local/bin/sam
cp "$work/usr/local/bin/sam" "$here/sam"
chmod +x "$here/sam"
version="$("$here/sam" --version 2>/dev/null || true)"
echo "${version:-sam}: /usr/local/bin/sam from $(basename "$archive")" > "$here/sam.sha"
cat "$here/sam.sha"
