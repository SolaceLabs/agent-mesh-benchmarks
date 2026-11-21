#!/usr/bin/env bash
# Run every arm over one task set, one arm at a time, each behind its own
# Anthropic tap and (for SAM) its own isolated stack, then compare.
#
#   ANTHROPIC_API_KEY=... scripts/run_arms.sh pilot claude-sonnet-5-5 1
#   ANTHROPIC_API_KEY=... ARMS="sam-fixed da-stock" scripts/run_arms.sh sample claude-haiku-5-5 3
#
# Arguments: task set (pilot | sample; deliverables uses "all" for sample),
# model, repeats. Records are appended and resumable, so re-running continues
# where a reaped run stopped.
set -euo pipefail

SET="${1:?pilot or sample}"
MODEL="${2:?model id}"
REPEATS="${3:-1}"
ARMS="${ARMS:-sam-main sam-newmain da-stock da-matched}"
DATASETS="${DATASETS:-deliverables dabstep}"
CONCURRENCY="${CONCURRENCY:-4}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
# Behind a proxy (scripts/with_llm_env.py sets BENCH_LLM_UPSTREAM), each tap
# forwards there and re-applies the top-level cache_control the proxy drops, so
# both frameworks cache the way they would against the API directly.
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM")
[ -n "${BENCH_LLM_UPSTREAM:-}" ] && TAP_ARGS+=(--emulate-auto-cache)
# TAP_DUMP_BODIES=N keeps the first N request bodies next to the tap log (transcript review).
[ -n "${TAP_DUMP_BODIES:-}" ] && TAP_ARGS+=(--dump-bodies "$TAP_DUMP_BODIES")

root="$(cd "$(dirname "$0")/.." && pwd)"
py="${BENCH_PY:-$root/.venv/bin/python}"  # BENCH_PY: another interpreter, e.g. .venv-da734 for deepagents 0.7.34
# OUT_NAME, SAM_PORT and TAP_BASE let several invocations run side by side.
out="$root/results/${OUT_NAME:-$SET}/$MODEL"
sam_port="${SAM_PORT:-8800}"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
mkdir -p "$out" "$state_root"
cd "$root"

deliverable_set() { [ "$SET" = "pilot" ] && echo pilot || echo all; }

wait_http() {
  for _ in $(seq 1 120); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2; return 1
}

tap_port="${TAP_BASE:-8711}"
for arm in $ARMS; do
  tap_port=$((tap_port + 1))
  "$py" -m common.anthropic_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  tap_pid=$!
  # A tap that cannot bind its port exits at once; SAM would then send its
  # model calls to whatever already listens there.
  sleep 1; kill -0 "$tap_pid" 2>/dev/null || { echo "tap on port $tap_port did not start" >&2; exit 1; }
  sam_pid=""
  case "$arm" in
    sam-*)
      state="$state_root/${OUT_NAME:+$OUT_NAME-}$arm-$MODEL-$(date +%s)"
      SAM_BIN="$root/bin/$arm" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
        BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" BENCH_SAM_PORT="$sam_port" \
        bash arms/sam/up.sh > "$out/sam-$arm.log" 2>&1 &
      sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      ;;
  esac
  for ds in $DATASETS; do
    task_set="$SET"; [ "$ds" = "deliverables" ] && task_set="$(deliverable_set)"
    case "$arm" in
      sam-*) "$py" -m arms.sam.run --arm "$arm" --dataset "$ds" --set "$task_set" --model "$MODEL" \
               --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" --repeats "$REPEATS" --concurrency "$CONCURRENCY" --warmup \
               --out "$out/$arm.jsonl" ;;
      da-*) BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m arms.da.run --dataset "$ds" \
               --set "$task_set" --model "$MODEL" --variant "${arm#da-}" --repeats "$REPEATS" \
               --concurrency "$CONCURRENCY" --warmup --out "$out/$arm.jsonl" ;;
      adk-*|maf-*) BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_DATASET="$ds" \
               "$root/.venv-${arm%%-*}/bin/python" -m "arms.${arm%%-*}.run" --dataset "$ds" \
               --set "$task_set" --model "$MODEL" --variant "${arm#*-}" --repeats "$REPEATS" \
               --concurrency "$CONCURRENCY" --warmup --out "$out/$arm.jsonl" ;;
    esac
  done
  [ -n "$sam_pid" ] && { kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true; }
  kill "$tap_pid"; wait "$tap_pid" 2>/dev/null || true
  # A SAM log line saying a tool set failed to register means the arm ran with a
  # partial tool surface; those runs are discarded, never averaged in.
  if [ -f "$out/sam-$arm.log" ] && grep -q 'toolset tools not registered' "$out/sam-$arm.log"; then
    echo "WARNING: $arm logged a tool set that failed to register; discard this arm's run" >&2
  fi
done

records=()
for f in "$out"/sam-*.jsonl "$out"/da-*.jsonl "$out"/adk-*.jsonl "$out"/maf-*.jsonl; do
  case "$f" in *.warmup.jsonl) ;; *) [ -f "$f" ] && records+=("$f") ;; esac
done
"$py" -m analysis.compare "${records[@]}" --json "$out/compare.json" > /dev/null
echo "comparison written to $out/compare.json"
