#!/usr/bin/env bash
# Multi-agent study: the same deliverable tasks through a single agent and an
# orchestrator that delegates to a data specialist, on both frameworks.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_multi.sh claude-sonnet-5-5
#
# Arms:
#   sam-lean     single SAM agent (arms/sam/config/agent-lean.yaml)
#   sam-mesh     SAM orchestrator + DataAgent peer (agent-mesh.yaml)
#   da-matched   single Deep Agents agent with the same data tools
#   da-delegate  Deep Agents orchestrator + data-analyst subagent
# Every arm sits behind its own tap; SAM usage comes from the ledger by trace id,
# which the orchestrator forwards to its peer, so both agents' calls are counted.
# Results: results/${OUT_NAME:-multi}/<model>/.
set -euo pipefail

MODEL="${1:?model id}"
REPEATS="${REPEATS:-1}"
CONCURRENCY="${CONCURRENCY:-4}"
DATASET="${DATASET:-deliverables}"
TASK_SET="${TASK_SET:-pilot}"
ARMS="${ARMS:-sam-lean sam-mesh da-matched da-delegate}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM" --dump-bodies 4)
[ -n "${BENCH_LLM_UPSTREAM:-}" ] && TAP_ARGS+=(--emulate-auto-cache)

root="$(cd "$(dirname "$0")/.." && pwd)"
py="$root/.venv/bin/python"
out="$root/results/${OUT_NAME:-multi}/$MODEL"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
sam_port="${SAM_PORT:-8860}"
mkdir -p "$out" "$state_root"
cd "$root"
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_http() {
  for _ in $(seq 1 120); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2; return 1
}

ONLY=()
[ -n "${ONLY_TASKS:-}" ] && ONLY=(--only $ONLY_TASKS)

tap_port="${TAP_BASE:-8870}"
for arm in $ARMS; do
  tap_port=$((tap_port + 1))
  "$py" -m common.anthropic_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  tap_pid=$!
  # A tap that cannot bind its port exits at once; SAM would then send its
  # model calls to whatever already listens there.
  sleep 1; kill -0 "$tap_pid" 2>/dev/null || { echo "tap on port $tap_port did not start" >&2; exit 1; }
  case "$arm" in
    sam-*)
      state="$state_root/multi-${OUT_NAME:-multi}-$arm-$MODEL-$(date +%s)"
      SAM_BIN="$root/bin/${SAM_BUILD:-sam-newmain}" BENCH_AGENT_CONFIG="$root/arms/sam/config/agent-${arm#sam-}.yaml" \
        BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
        BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
        BENCH_SAM_PORT="$sam_port" bash arms/sam/up.sh > "$out/sam-$arm.log" 2>&1 &
      sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      # Peers find each other by agent card, published every 10 s.
      [ "$arm" = "sam-mesh" ] && sleep 25
      "$py" -m arms.sam.run --arm "$arm" --dataset "$DATASET" --set "$TASK_SET" --model "$MODEL" \
        --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" \
        --repeats "$REPEATS" --concurrency "$CONCURRENCY" --warmup ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm.jsonl"
      kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true
      if grep -q 'toolset tools not registered' "$out/sam-$arm.log"; then
        echo "WARNING: $arm logged a tool set that failed to register; discard this arm's run" >&2
      fi
      ;;
    da-*)
      BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m arms.da.run --dataset "$DATASET" \
        --set "$TASK_SET" --model "$MODEL" --variant "${arm#da-}" --repeats "$REPEATS" \
        --concurrency "$CONCURRENCY" --warmup ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm.jsonl"
      ;;
  esac
  kill "$tap_pid"; wait "$tap_pid" 2>/dev/null || true
done
echo "multi done"
