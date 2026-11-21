#!/usr/bin/env bash
# The over-delegation check: rp-none-1 (a general question the orchestrator
# should answer itself) REPEATS times on each build, in parallel.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_route_none.sh claude-haiku-5-5 9800
set -euo pipefail
MODEL="${1:?model id}"
port="${2:?first port}"
root="$(cd "$(dirname "$0")/.." && pwd)"
for build in main pr; do
  ARMS=sam SAM_BUILD="sam-pd$build" SAM_AGENT_CONFIG="$root/arms/sam/config/agent-router.yaml" \
    SAM_TOOLS_DIR=/tmp/agent-mesh-benchmarks/tools-tdpr DATASET=routeprobe SET=pilot \
    REPEATS="${REPEATS:-10}" CONCURRENCY=1 OUT_NAME="pd-none-$build" ONLY_TASKS="${ONLY:-rp-none-1}" \
    SAM_PORT="$port" TAP_BASE="$((port + 5))" \
    bash "$root/scripts/run_longsession.sh" "$MODEL" > "$root/results/pd-none-$build-$MODEL.log" 2>&1 &
  port=$((port + 10))
done
wait
echo "over-delegation check done for $MODEL"
