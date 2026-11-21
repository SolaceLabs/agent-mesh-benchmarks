#!/usr/bin/env bash
# Ticket triage, one ticket per request: a SAM workflow with one decision node
# (Jev via OpenRouter) against a SAM agent and a Deep Agents agent that each
# classify the ticket from the same category descriptions.
#
#   python scripts/with_llm_env.py <litellm.env> -- bash scripts/run_triage.sh claude-sonnet-5-5 <openrouter.env>
#
# The OpenRouter key file is read only for sam-decision, and only that arm's SAM
# process sees it: it is the decision model's key, never an LLM's.
# Results: results/${OUT_NAME:-triage}/<model>/.
set -euo pipefail

MODEL="${1:?model id}"
OPENROUTER_ENV="${2:?openrouter env file}"
REPEATS="${REPEATS:-1}"
CONCURRENCY="${CONCURRENCY:-4}"
ARMS="${ARMS:-sam-decision sam-lean da-stock}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM")
[ -n "${BENCH_LLM_UPSTREAM:-}" ] && TAP_ARGS+=(--emulate-auto-cache)

root="$(cd "$(dirname "$0")/.." && pwd)"
py="$root/.venv/bin/python"
out="$root/results/${OUT_NAME:-triage}/$MODEL"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
sam_port=8900
mkdir -p "$out" "$state_root"
cd "$root"
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_http() {
  for _ in $(seq 1 120); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2; return 1
}

ONLY=()
[ -n "${ONLY_TASKS:-}" ] && ONLY=(--only $ONLY_TASKS)

tap_port=8910
for arm in $ARMS; do
  tap_port=$((tap_port + 1))
  "$py" -m common.anthropic_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  tap_pid=$!
  case "$arm" in
    sam-*)
      config="$root/arms/sam/config/agent-${arm#sam-}.yaml"; agent=BenchAgent; extra=()
      state="$state_root/triage-$arm-$MODEL-$(date +%s)"
      if [ "$arm" = "sam-decision" ] || [ "$arm" = "sam-decision-escalate" ]; then
        config="$root/arms/sam/config/workflow-triage.yaml"; agent=TicketTriage; extra=(--workflow-input)
        if [ "$arm" = "sam-decision-escalate" ]; then
          config="$root/arms/sam/config/workflow-triage-escalate.yaml"; agent=TicketTriageEscalate
        fi
        (set -a; . "$OPENROUTER_ENV"; set +a
         SAM_BIN="$root/bin/${SAM_BUILD:-sam-newmain}" BENCH_AGENT_CONFIG="$config" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
           BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
           BENCH_SAM_PORT="$sam_port" exec bash arms/sam/up.sh) > "$out/sam-$arm.log" 2>&1 &
      else
        SAM_BIN="$root/bin/${SAM_BUILD:-sam-newmain}" BENCH_AGENT_CONFIG="$config" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
          BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
          BENCH_SAM_PORT="$sam_port" bash arms/sam/up.sh > "$out/sam-$arm.log" 2>&1 &
      fi
      sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      sleep 15
      "$py" -m arms.sam.run --arm "$arm" --dataset triage --set all --model "$MODEL" --agent "$agent" \
        --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" \
        --repeats "$REPEATS" --concurrency "$CONCURRENCY" --warmup ${extra[@]+"${extra[@]}"} \
        ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm.jsonl"
      kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true
      ;;
    da-*)
      BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m arms.da.run --dataset triage \
        --set all --model "$MODEL" --variant "${arm#da-}" --repeats "$REPEATS" \
        --concurrency "$CONCURRENCY" --warmup ${ONLY[@]+"${ONLY[@]}"} --out "$out/$arm.jsonl"
      ;;
  esac
  kill "$tap_pid"; wait "$tap_pid" 2>/dev/null || true
done
echo "triage done"
