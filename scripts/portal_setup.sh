#!/usr/bin/env bash
# One-time setup of Agent Mesh for this benchmark from Solace Product Portal downloads only.
#
#   bash scripts/portal_setup.sh --cli <CLI/...-cli-linux-<arch>.tar.gz> --str-image <Images/<arch>/...str...> \
#        [--app-image <Images/<arch>/...app...>]
#
# Use the files for the architecture Docker runs (arm64 on Apple silicon, amd64 on most others).
#   --cli        the Linux `sam` CLI archive; its binary runs Agent Mesh in the cost study's container.
#   --str-image  the Secure Tool Runtime image archive; the container is built from it because it
#                carries the tools and the Python sandbox behind execute_python_code.
#   --app-image  the Agent Mesh image archive; its `sam` is the one the runtime study runs on a
#                Solace broker (only needed for the runtime study).
# Writes .portal.env, which scripts/release_env.sh reads.
#
# The STR image comes from an archive, not a registry, so it has no digest to pin in a FROM line.
# scripts/portal-archives.sha256 pins the archives of the published runs instead; for any other
# archive, compare the printed checksum with `file_checksum` in the release's bom.yaml.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cli="" str_image="" app_image=""
while [ $# -gt 0 ]; do
  case "$1" in
    --cli) cli="$2"; shift 2 ;;
    --str-image) str_image="$2"; shift 2 ;;
    --app-image) app_image="$2"; shift 2 ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -f "$cli" ] || { echo "--cli: the Linux CLI archive from CLI/" >&2; exit 2; }
[ -f "$str_image" ] || { echo "--str-image: the STR image archive from Images/<arch>/" >&2; exit 2; }

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
check_archive() {
  local name got want
  name="$(basename "$1")"
  got="$(sha256 "$1")"
  want="$(awk -v n="$name" '$2 == n {print $1}' "$root/scripts/portal-archives.sha256")"
  if [ -z "$want" ]; then
    echo "$name: sha256 $got, not an archive of the published runs; check it against the release's bom.yaml" >&2
  elif [ "$got" != "$want" ]; then
    echo "$name: sha256 $got, expected $want" >&2; exit 1
  fi
}
check_archive "$cli"
check_archive "$str_image"
[ -z "$app_image" ] || check_archive "$app_image"

ctx="$root/arms/sam/container"
tar -xzf "$cli" -C "$ctx" sam
str_ref="$(docker load -i "$str_image" | sed -n 's/^Loaded image: //p' | tail -1)"
[ -n "$str_ref" ] || { echo "docker load did not report an image for $str_image" >&2; exit 1; }
# The binary is a Linux one, so it reports its version from inside the image it will run in.
version="$(docker run --rm -v "$ctx/sam:/tmp/sam:ro" --entrypoint /tmp/sam "$str_ref" --version | awk '{print $NF}')"
image="agent-mesh-bench-sam:$version"
docker build -q -t "$image" --build-arg STR_IMAGE="$str_ref" "$ctx" >/dev/null
echo "built $image from $str_ref and the sam $version CLI"

if [ -n "$app_image" ]; then
  bash "$root/overhead/prod/sam-image/extract_sam.sh" "$app_image"
fi

cat > "$root/.portal.env" <<EOF
SAM_CONTAINER_IMAGE=$image
SAM_RELEASE_VERSION=$version
SAM_STR_IMAGE=$str_ref
EOF
echo "wrote .portal.env"
