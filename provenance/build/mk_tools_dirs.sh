#!/usr/bin/env bash
# Two STR tool dirs for the prompt-trim A/B: every tool from ~/.sam/tools except
# python_executor, which comes from each arm's own build. Real directories
# (APFS clones, no extra space): the STR applies a tool's init only when its
# directory is not a symlink.
set -euo pipefail
base=/tmp/agent-mesh-benchmarks
for arm in main pr; do
  dir="$base/tools-$arm"
  rm -rf "$dir"
  mkdir -p "$dir"
  for t in "$HOME"/.sam/tools/*; do
    name=$(basename "$t")
    [ "$name" = python_executor ] && continue
    cp -cR "$t" "$dir/$name"
  done
  cp -cR "$base/pytools-$arm/python_executor" "$dir/python_executor"
  echo "$dir: $(ls "$dir" | wc -l) tools"
done
