#!/usr/bin/env bash
# One-time setup of Agent Mesh for this benchmark from its public source, with no portal login.
#
#   bash scripts/source_setup.sh [--ref v2.617.0]
#
# Clones https://github.com/SolaceProducts/solace-agent-mesh at --ref into .source/, then builds
#   - the Secure Tool Runtime image, from the source's own Dockerfile;
#   - the Linux `sam` binary (arms/sam/container/Dockerfile.source), for the cost study's container
#     and for the runtime study (overhead/prod/sam-image/sam);
#   - the container every Agent Mesh arm of the cost study runs in.
# Writes .portal.env, which scripts/release_env.sh reads, as scripts/portal_setup.sh does.
#
# The published runs used release 2.588.1, whose source is not public. v2.617.0 is the first public
# tag with source, so it is the closest one. Use scripts/portal_setup.sh to run 2.588.1 itself.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
repo="https://github.com/SolaceProducts/solace-agent-mesh.git"
ref="v2.617.0"
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) ref="${2:?--ref: a tag of the public source, v2.617.0 or later}"; shift 2 ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done

src="$root/.source/$ref"
[ -d "$src/.git" ] || git clone --quiet --depth 1 --branch "$ref" "$repo" "$src"
[ -f "$src/internal/container/Dockerfile.str" ] || {
  echo "$ref has no Agent Mesh source; use v2.617.0 or a later tag" >&2; exit 1; }
commit="$(git -C "$src" rev-parse HEAD)"
version="${ref#v}"
echo "building Agent Mesh $version from $commit"

export DOCKER_BUILDKIT=1
ctx="$root/arms/sam/container"
str_ref="agent-mesh-bench-str:$version"
docker build -t "$str_ref" --build-arg STR_VERSION="$version" -f "$src/internal/container/Dockerfile.str" "$src"
docker build --output "type=local,dest=$ctx" --build-arg VERSION="$version" -f "$ctx/Dockerfile.source" "$src"

image="agent-mesh-bench-sam:$version-source"
docker build -t "$image" --build-arg STR_IMAGE="$str_ref" "$ctx"
cp "$ctx/sam" "$root/overhead/prod/sam-image/sam"
echo "$version: /sam built from $repo $ref ($commit)" > "$root/overhead/prod/sam-image/sam.sha"

cat > "$root/.portal.env" <<ENV
SAM_CONTAINER_IMAGE=$image
SAM_RELEASE_VERSION=$version
SAM_STR_IMAGE=$str_ref
ENV
echo "wrote .portal.env"
