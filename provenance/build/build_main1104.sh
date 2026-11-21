#!/usr/bin/env bash
# Builds the Agent Mesh main-branch commit of November 4 (f54855f6ea) that the original cost runs used.
set -euo pipefail
wt="${SAM_REPO:?path to a solace-agent-mesh-go source checkout}"
bench="$(cd "$(dirname "$0")/../.." && pwd)"
tmp="${TMPDIR:-/tmp}"
build() {
  local name="$1" ref="$2" src="$tmp/$1-src"
  rm -rf "$src"
  mkdir -p "$src"
  git -C "$wt" archive "$ref" | tar -x -C "$src"
  (cd "$src" && go build -o "$bench/bin/$name" ./cmd/sam)
  git -C "$wt" rev-parse "$ref" > "$bench/bin/$name.sha"
  rm -rf "$src"
  echo "built $name $(cat "$bench/bin/$name.sha")"
}
build sam-main1104 f54855f6ea

