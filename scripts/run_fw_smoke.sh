#!/usr/bin/env bash
# Real-API smoke for the framework arms: one task per family, K=1, every arm in
# parallel behind its own tap. Results: results/fw1110-smoke/<model>/<family>/.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_fw_smoke.sh claude-sonnet-5-5 12500
set -euo pipefail
MODEL="${1:?model id}"
BASE="${2:?base port}"
ARMS="${ARMS:-adk-stock adk-tuned maf-stock maf-tuned}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
out="$root/results/${OUT_NAME:-fw1110-smoke}/$MODEL"
mkdir -p "$out"
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

FAMILIES=(
  "deliverables pilot deliv-orders-file-100"
  "dabstep pilot dabstep-2573"
  "longsession first6 long-orders-std-40"
  "logsession all log-oncall-18"
  "uploadsession all upload-ops-15"
)

run_arm() {
  local arm="$1" port="$2" fw="${1%%-*}" variant="${1#*-}"
  "$root/.venv/bin/python" -m common.anthropic_tap --port "$port" --upstream https://api.anthropic.com \
    --log "$out/tap-$arm.jsonl" --dump-bodies 4 > "$out/tap-$arm.out" 2>&1 &
  local tap=$!
  sleep 1; kill -0 "$tap" || { echo "tap $port failed" >&2; return 1; }
  for f in "${FAMILIES[@]}"; do
    set -- $f
    local ds="$1" set="$2" task="$3" mod=""
    [ "$variant" = matched ] && [ "$ds" != deliverables ] && continue
    [ -n "${SKIP_FAMILIES:-}" ] && [[ " $SKIP_FAMILIES " == *" $ds "* ]] && continue
    [ "$ds" = logsession ] && mod=logsession.api
    BENCH_TOOLS_MODULE="$mod" BENCH_DATASET="$ds" BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$port" \
      "$root/.venv-$fw/bin/python" -m "arms.$fw.run" --dataset "$ds" --set "$set" --model "$MODEL" \
      --variant "$variant" --repeats 1 --concurrency 1 --only "$task" --out "$out/$arm.jsonl" \
      >> "$out/run-$arm.log" 2>&1 || echo "$arm $ds failed" >> "$out/run-$arm.log"
  done
  kill "$tap"; wait "$tap" 2>/dev/null || true
}

pids=(); i=0
for arm in $ARMS; do
  run_arm "$arm" $((BASE + i)) & pids+=($!); i=$((i + 1))
done
for p in "${pids[@]}"; do wait "$p"; done
echo "smoke done: $out"
