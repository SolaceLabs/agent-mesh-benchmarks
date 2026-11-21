#!/usr/bin/env bash
# Overflow study: one 46-turn incident session whose history would reach ~940k
# tokens if kept whole, run against a 200k-token provider window (overflow/).
# Each arm runs behind overflow/window_tap.py, which returns the provider's
# "prompt is too long" error for any request over WINDOW tokens; Deep Agents also
# gets WINDOW as its model profile's max_input_tokens. Arms run in parallel,
# repeats of one arm one after another (so compaction events attribute by time).
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_overflow.sh claude-sonnet-5-5
#
# SET=all|firstN, REPEATS, ARMS (sam da-stock), WINDOW (200000), PORT_BASE (taps
# PORT_BASE+41.., SAM PORT_BASE+51..). Results: results/${OUT_NAME:-overflow}/<model>/.
set -euo pipefail

MODEL="${1:?model id}"
SET="${SET:-all}"
REPEATS="${REPEATS:-1}"
ARMS="${ARMS:-sam da-stock}"
WINDOW="${WINDOW:-200000}"
SAM_BUILD="${SAM_BUILD:-sam-main1104}"
PORT_BASE="${PORT_BASE:-11500}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM" --window "$WINDOW")
[ -n "${BENCH_LLM_UPSTREAM:-}" ] && TAP_ARGS+=(--emulate-auto-cache)
[ -n "${DUMP_BODIES:-}" ] && TAP_ARGS+=(--dump-bodies "$DUMP_BODIES")

# Deep Agents runs as installed: ripgrep is optional in deepagents 0.7.32 and without
# it grep falls back to a Python search of the target's whole parent folder. RG_DIR
# (a directory holding rg) puts ripgrep on the DA process's PATH, for the sensitivity check only.
da_path="$PATH"
if [ -n "${RG_DIR:-}" ]; then
  da_path="$RG_DIR:$PATH"
  PATH="$da_path" command -v rg > /dev/null || { echo "no rg in $RG_DIR" >&2; exit 1; }
fi
root="$(cd "$(dirname "$0")/.." && pwd)"
py="${BENCH_PY:-$root/.venv/bin/python}"  # BENCH_PY: another interpreter, e.g. .venv-da734 for deepagents 0.7.34
out="$root/results/${OUT_NAME:-overflow}/$MODEL"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
mkdir -p "$out" "$state_root"
cd "$root"
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_http() {
  for _ in $(seq 1 180); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2; return 1
}

run_arm() {
  local arm="$1" idx="$2"
  local tap_port=$((PORT_BASE + 41 + idx)) sam_port=$((PORT_BASE + 51 + idx))
  "$py" -m overflow.window_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  local tap_pid=$!
  sleep 1; kill -0 "$tap_pid" 2>/dev/null || { echo "tap on port $tap_port did not start" >&2; return 1; }
  case "$arm" in
    sam*)
      local state="$state_root/of-${OUT_NAME:-overflow}-$arm-$MODEL-$(date +%s)"
      SAM_BIN="$root/bin/$SAM_BUILD" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
        BENCH_AGENT_CONFIG="$root/arms/sam/config/agent-overflow.yaml" \
        BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
        BENCH_SAM_PORT="$sam_port" bash arms/sam/up.sh > "$out/sam-$arm.log" 2>&1 &
      local sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      sleep 15
      "$py" -m arms.sam.run --arm "$arm" --dataset overflow --set "$SET" --model "$MODEL" \
        --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" \
        --repeats "$REPEATS" --concurrency 1 --out "$out/$arm-$SET.jsonl" > "$out/run-$arm.log" 2>&1 || true
      kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true
      echo "$state" >> "$out/state-dirs.txt"
      ;;
    da-*)
      PATH="$da_path" BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m manytools.da_run --builder overflow.da \
        --dataset overflow --set "$SET" --model "$MODEL" --variant "${arm#da-}" --repeats "$REPEATS" \
        --concurrency 1 --out "$out/$arm-$SET.jsonl" > "$out/run-$arm.log" 2>&1 || true
      ;;
  esac
  kill "$tap_pid"; wait "$tap_pid" 2>/dev/null || true
  echo "$arm done"
}

i=0
pids=()
for arm in $ARMS; do
  run_arm "$arm" "$i" &
  pids+=($!)
  i=$((i + 1))
done
for p in "${pids[@]}"; do wait "$p" || true; done
echo "overflow done"
