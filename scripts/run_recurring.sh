#!/usr/bin/env bash
# Recurring-report study: five weekly reports in one session, each delivered as a
# CSV file, through agents (natural-language requests) and through a SAM workflow
# (the same five weeks as structured input to arms/sam/config/workflow-weekly.yaml).
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_recurring.sh claude-sonnet-5-5
#
# Arms: sam-lean (single agent), sam-workflow (tool-node workflow), da-matched.
# Results: results/${OUT_NAME:-recurring}/<model>/.
set -euo pipefail

MODEL="${1:?model id}"
REPEATS="${REPEATS:-1}"
CONCURRENCY="${CONCURRENCY:-2}"
ARMS="${ARMS:-sam-workflow sam-lean da-matched}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM")
[ -n "${BENCH_LLM_UPSTREAM:-}" ] && TAP_ARGS+=(--emulate-auto-cache)

root="$(cd "$(dirname "$0")/.." && pwd)"
py="$root/.venv/bin/python"
out="$root/results/${OUT_NAME:-recurring}/$MODEL"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
sam_port="${SAM_PORT:-8880}"
mkdir -p "$out" "$state_root"
cd "$root"
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_http() {
  for _ in $(seq 1 120); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2; return 1
}

ONLY=()
[ -n "${ONLY_TASKS:-}" ] && ONLY=(--only $ONLY_TASKS)

tap_port="${TAP_BASE:-8890}"
for arm in $ARMS; do
  tap_port=$((tap_port + 1))
  "$py" -m common.anthropic_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  tap_pid=$!
  # A tap that cannot bind its port exits at once; SAM would then send its
  # model calls to whatever already listens there.
  sleep 1; kill -0 "$tap_pid" 2>/dev/null || { echo "tap on port $tap_port did not start" >&2; exit 1; }
  case "$arm" in
    sam-*)
      config="$root/arms/sam/config/agent-${arm#sam-}.yaml"; agent=BenchAgent; extra=(${ONLY[@]+"${ONLY[@]}"})
      # Each workflow serves its own task variant: the plain one the file-only
      # tasks, the notes one (tool node + agent node) the tasks that ask for a note.
      case "$arm" in
        sam-workflow) config="$root/arms/sam/config/workflow-weekly.yaml"; agent=WeeklyReport
          extra=(--workflow-input --only recur-orders-weekly-100 recur-orders-weekly-300) ;;
        sam-workflow-notes) config="$root/arms/sam/config/workflow-weekly-notes.yaml"; agent=WeeklyReportNotes
          extra=(--workflow-input --only recur-orders-weekly-notes-100 recur-orders-weekly-notes-300) ;;
      esac
      state="$state_root/recur-${OUT_NAME:-recurring}-$arm-$MODEL-$(date +%s)"
      SAM_BIN="$root/bin/${SAM_BUILD:-sam-newmain}" BENCH_AGENT_CONFIG="$config" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
        BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
        BENCH_SAM_PORT="$sam_port" bash arms/sam/up.sh > "$out/sam-$arm.log" 2>&1 &
      sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      sleep 15
      "$py" -m arms.sam.run --arm "$arm" --dataset recurring --set all --model "$MODEL" --agent "$agent" \
        --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" \
        --repeats "$REPEATS" --concurrency "$CONCURRENCY" --warmup ${extra[@]+"${extra[@]}"} --out "$out/$arm.jsonl"
      kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true
      ;;
    da-*)
      BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m arms.da.run --dataset recurring \
        --set all --model "$MODEL" --variant "${arm#da-}" --repeats "$REPEATS" \
        --concurrency "$CONCURRENCY" --warmup ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm.jsonl"
      ;;
  esac
  kill "$tap_pid"; wait "$tap_pid" 2>/dev/null || true
done
echo "recurring done"
