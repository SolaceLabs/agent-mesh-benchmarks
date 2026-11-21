#!/usr/bin/env bash
# Long-session study: one 40-turn analyst conversation per task over orders.csv,
# with tables, files, scalars and questions that refer back to results from many
# turns earlier. Measures how each framework's context grows and what it costs.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_longsession.sh claude-sonnet-5-5
#
# SET=first6 runs only the first six turns (smoke). Arms: sam (agent.yaml),
# sam-<name> (agent-<name>.yaml, e.g. sam-api, sam-chain), da-stock, da-matched,
# da-chain. SAM_AGENT_CONFIG overrides the config for every SAM arm.
# Results: results/${OUT_NAME:-longsession}/<model>/.
set -euo pipefail

MODEL="${1:?model id}"
SET="${SET:-all}"
DATASET="${DATASET:-longsession}"
REPEATS="${REPEATS:-1}"
CONCURRENCY="${CONCURRENCY:-2}"
ARMS="${ARMS:-sam da-stock}"
SAM_BUILD="${SAM_BUILD:-sam-main1030}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM")
[ -n "${BENCH_LLM_UPSTREAM:-}" ] && TAP_ARGS+=(--emulate-auto-cache)
# TAP_DUMP_BODIES=N keeps the first N request bodies next to the tap log (transcript review).
[ -n "${TAP_DUMP_BODIES:-}" ] && TAP_ARGS+=(--dump-bodies "$TAP_DUMP_BODIES")

root="$(cd "$(dirname "$0")/.." && pwd)"
py="${BENCH_PY:-$root/.venv/bin/python}"  # BENCH_PY: another interpreter, e.g. .venv-da734 for deepagents 0.7.34
out="$root/results/${OUT_NAME:-$DATASET}/$MODEL"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
sam_port="${SAM_PORT:-8920}"
mkdir -p "$out" "$state_root"
cd "$root"
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_http() {
  for _ in $(seq 1 120); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2; return 1
}

# sam -> agent.yaml; sam-<name> -> agent-<name>.yaml (sam-api, sam-chain).
arm_config() {
  case "$1" in
    sam) echo agent.yaml ;;
    *) echo "agent-${1#sam-}.yaml" ;;
  esac
}

ONLY=()
[ -n "${ONLY_TASKS:-}" ] && ONLY=(--only $ONLY_TASKS)

tap_port="${TAP_BASE:-8930}"
for arm in $ARMS; do
  tap_port=$((tap_port + 1))
  "$py" -m common.anthropic_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  tap_pid=$!
  # A tap that cannot bind its port exits at once; SAM would then send its
  # model calls to whatever already listens there.
  sleep 1; kill -0 "$tap_pid" 2>/dev/null || { echo "tap on port $tap_port did not start" >&2; exit 1; }
  case "$arm" in
    sam*)
      # OUT_NAME in the path: two builds of the same arm started in the same
      # second would otherwise share one state dir, and the second stack would
      # reuse the first one's platform model settings, its LLM endpoint included.
      state="$state_root/long-${OUT_NAME:-$DATASET}-$arm-$MODEL-$(date +%s)"
      SAM_BIN="$root/bin/$SAM_BUILD" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
        BENCH_AGENT_CONFIG="${SAM_AGENT_CONFIG:-$root/arms/sam/config/$(arm_config "$arm")}" \
        BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
        BENCH_SAM_PORT="$sam_port" bash arms/sam/up.sh > "$out/sam-$arm.log" 2>&1 &
      sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      sleep 15
      "$py" -m arms.sam.run --arm "$arm" --dataset "$DATASET" --set "$SET" --model "$MODEL" \
        --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" \
        --repeats "$REPEATS" --concurrency "$CONCURRENCY" ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm-$SET.jsonl"
      kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true
      ;;
    da-*)
      BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m arms.da.run --dataset "$DATASET" \
        --set "$SET" --model "$MODEL" --variant "${arm#da-}" --repeats "$REPEATS" \
        --concurrency "$CONCURRENCY" ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm-$SET.jsonl"
      ;;
    adk-*|maf-*)
      # Google ADK / Microsoft Agent Framework, each from its own pinned venv (.venv-adk, .venv-maf).
      fw="${arm%%-*}"
      BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_DATASET="$DATASET" \
        "$root/.venv-$fw/bin/python" -m "arms.$fw.run" --dataset "$DATASET" \
        --set "$SET" --model "$MODEL" --variant "${arm#*-}" --repeats "$REPEATS" \
        --concurrency "$CONCURRENCY" ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm-$SET.jsonl"
      ;;
  esac
  kill "$tap_pid"; wait "$tap_pid" 2>/dev/null || true
done
echo "longsession done"
