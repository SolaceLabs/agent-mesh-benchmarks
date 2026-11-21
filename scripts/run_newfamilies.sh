#!/usr/bin/env bash
# Log-investigation (logsession) and upload (uploadsession) families: run each arm
# of one dataset and model at the same time, each behind its own tap, through
# scripts/run_longsession.sh (so the two arms see the same proxy conditions).
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_newfamilies.sh logsession claude-sonnet-5-5 11400
#
# Arms: logsession -> sam-log (arms/sam/config/agent-log.yaml) + da-stock with the
# log service as native tools; uploadsession -> sam (stock agent.yaml) + da-stock
# (files placed in the workspace). PASTE=1 adds da-stock on the paste set.
# Ports: BASE+1 SAM tap, BASE+10 SAM gateway, BASE+21 DA tap, BASE+31 DA paste tap.
# REPEATS (default 3), SET (default all), OUT_NAME (default <dataset>), SAM_BUILD.
# RG_DIR: a directory holding an `rg` (ripgrep) executable, prepended to PATH for
# the Deep Agents arms. Without ripgrep, deepagents 0.7.32 falls back to a Python
# grep that, given a file path, searches that file's whole parent directory
# (backends/filesystem.py `_python_search`), so a grep on one evicted result or one
# uploaded file returns matches from every sibling file. NO_RG=1 runs without it.
set -euo pipefail

DATASET="${1:?logsession or uploadsession}"
MODEL="${2:?model id}"
BASE="${3:?base port (11400-11480)}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
export DATASET REPEATS="${REPEATS:-3}" CONCURRENCY="${CONCURRENCY:-3}" SAM_BUILD="${SAM_BUILD:-sam-main1104}"
export OUT_NAME="${OUT_NAME:-$DATASET}" BENCH_CLIENT_SURFACE="${BENCH_CLIENT_SURFACE:-ui}"
export BENCH_STATE_ROOT="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
case "$DATASET" in
  logsession) sam_arm=sam-log; export BENCH_TOOLS_MODULE=logsession.api ;;
  uploadsession) sam_arm=sam ;;
  *) echo "unknown dataset $DATASET" >&2; exit 1 ;;
esac
log="$root/results/$OUT_NAME"
mkdir -p "$log"
da_path="$PATH"
if [ "${NO_RG:-0}" != 1 ]; then
  : "${RG_DIR:?directory with an rg executable for the Deep Agents arm (or NO_RG=1)}"
  da_path="$RG_DIR:$PATH"
  PATH="$da_path" command -v rg > /dev/null || { echo "no rg in $RG_DIR" >&2; exit 1; }
fi
pids=()
# ONLY=sam | da | paste runs one arm (default: sam and da, plus paste with PASTE=1).
if [ -z "${ONLY:-}" ] || [ "${ONLY}" = sam ]; then
  ARMS="$sam_arm" SET="${SET:-all}" TAP_BASE="$BASE" SAM_PORT=$((BASE + 10)) \
    bash scripts/run_longsession.sh "$MODEL" > "$log/run-$MODEL-$sam_arm.log" 2>&1 &
  pids+=($!)
fi
if [ -z "${ONLY:-}" ] || [ "${ONLY}" = da ]; then
  PATH="$da_path" ARMS=da-stock SET="${SET:-all}" TAP_BASE=$((BASE + 20)) \
    bash scripts/run_longsession.sh "$MODEL" > "$log/run-$MODEL-da-stock.log" 2>&1 &
  pids+=($!)
fi
[ "${ONLY:-}" = paste ] && PASTE=1
if [ "${PASTE:-0}" = 1 ] && [ "$DATASET" = uploadsession ] && { [ -z "${ONLY:-}" ] || [ "$ONLY" = paste ]; }; then
  # Its own results folder: the tap log is named by arm and would clash with da-stock's.
  PATH="$da_path" OUT_NAME="$OUT_NAME-paste" ARMS=da-stock SET=paste TAP_BASE=$((BASE + 30)) \
    bash scripts/run_longsession.sh "$MODEL" > "$log/run-$MODEL-da-stock-paste.log" 2>&1 &
  pids+=($!)
fi
status=0
for p in "${pids[@]}"; do wait "$p" || status=1; done
echo "newfamilies $DATASET $MODEL done (status $status)"
exit $status
