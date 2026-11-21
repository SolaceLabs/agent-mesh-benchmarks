#!/usr/bin/env bash
# One session family for the framework arms (adk-*, maf-*, and sam/da for a
# same-day baseline), all arms at the same time, each behind its own tap, through
# scripts/run_longsession.sh.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_fw.sh logsession claude-sonnet-5-5 12000
#
# ARMS (default "adk-stock adk-tuned maf-stock maf-tuned"); each arm gets ports
# BASE + 10*i (+1 tap, +5 SAM). SET (default all), REPEATS (default 3),
# CONCURRENCY (default 3), OUT_NAME (default fw1110-<dataset>), SAM_BUILD.
# logsession: the log service as native tools (BENCH_TOOLS_MODULE) on every
# non-SAM arm; a SAM arm named "sam" runs agent-log.yaml (as sam-log).
set -euo pipefail

DATASET="${1:?longsession, logsession or uploadsession}"
MODEL="${2:?model id}"
BASE="${3:?base port}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
export DATASET REPEATS="${REPEATS:-3}" CONCURRENCY="${CONCURRENCY:-3}" SAM_BUILD="${SAM_BUILD:-sam-main1104}"
export OUT_NAME="${OUT_NAME:-fw1110-$DATASET}" BENCH_CLIENT_SURFACE="${BENCH_CLIENT_SURFACE:-ui}"
export BENCH_STATE_ROOT="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
[ "$DATASET" = logsession ] && export BENCH_TOOLS_MODULE=logsession.api
log="$root/results/$OUT_NAME"
mkdir -p "$log"
pids=()
i=0
for arm in ${ARMS:-adk-stock adk-tuned maf-stock maf-tuned}; do
  [ "$DATASET" = logsession ] && [ "$arm" = sam ] && arm=sam-log
  ARMS="$arm" SET="${SET:-all}" TAP_BASE=$((BASE + 10 * i)) SAM_PORT=$((BASE + 10 * i + 5)) \
    bash scripts/run_longsession.sh "$MODEL" > "$log/run-$MODEL-$arm.log" 2>&1 &
  pids+=($!)
  i=$((i + 1))
done
status=0
for p in "${pids[@]}"; do wait "$p" || status=1; done
echo "fw $DATASET $MODEL done (status $status)"
exit $status
