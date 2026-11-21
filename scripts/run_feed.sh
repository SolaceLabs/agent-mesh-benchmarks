#!/usr/bin/env bash
# Event-feed study: an always-on monitor over one day of operations events, one
# heartbeat per hour (feed/gen.py). Each arm runs behind its own Anthropic tap and,
# for SAM, its own stack, so several invocations can run side by side with
# different SAM_PORT / TAP_BASE.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_feed.sh claude-sonnet-5-5
#
# Arms:
#   sam-main        SAM main, monitor agent, one session across the day
#   sam-main-fresh  SAM main, monitor agent, a new session every heartbeat
#   sam-tuned       sam-main with the MCP save/inline limits raised to 64 KB (agent-feed-tuned.yaml)
#   sam-wf          SAM main, FeedMonitor workflow (SQL tool nodes + gated judge agent node)
#   sam-wf-jev      SAM main, FeedMonitorJev: SQL tool nodes + a map of Jev decision nodes (OPENROUTER_ENV)
#   da-stock        Deep Agents 0.7.32, one thread across the day
#   da-stock-fresh  Deep Agents, a new thread every heartbeat
#   lg-pipeline     LangGraph pipeline: the workflow's SQL plus one direct judge call
# HEARTBEATS=6 runs only the first six heartbeats (pilot). SAM_BIN_OVERRIDE and
# SAM_CONFIG_OVERRIDE swap the build or the agent config of every SAM arm.
# Results: results/${OUT_NAME:-feed}/<model>/<arm>.jsonl.
set -euo pipefail

MODEL="${1:?model id}"
REPEATS="${REPEATS:-1}"
CONCURRENCY="${CONCURRENCY:-3}"
ARMS="${ARMS:-sam-main da-stock}"
N="${HEARTBEATS:-}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM" --dump-bodies "${TAP_DUMP_BODIES:-2}")
[ -n "${BENCH_LLM_UPSTREAM:-}" ] && TAP_ARGS+=(--emulate-auto-cache)

root="$(cd "$(dirname "$0")/.." && pwd)"
py="$root/.venv/bin/python"
out="$root/results/${OUT_NAME:-feed}/$MODEL"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
sam_port="${SAM_PORT:-8960}"
mkdir -p "$out" "$state_root"
cd "$root"
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT

wait_http() {
  for _ in $(seq 1 120); do curl -sf -o /dev/null "$1" && return 0; sleep 1; done
  echo "timed out waiting for $1" >&2; return 1
}

tap_port="${TAP_BASE:-8970}"
for arm in $ARMS; do
  tap_port=$((tap_port + 1))
  "$py" -m common.anthropic_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  tap_pid=$!
  # A tap that cannot bind its port exits at once; SAM would then send its
  # model calls to whatever already listens there.
  sleep 1; kill -0 "$tap_pid" 2>/dev/null || { echo "tap on port $tap_port did not start" >&2; exit 1; }
  set_name="session$N"
  case "$arm" in
    *-fresh) set_name="fresh$N" ;;
    sam-wf*) set_name="wf$N" ;;
  esac
  case "$arm" in
    sam-*)
      bin="$root/bin/sam-main1102"; tools_dir="$state_root/tools-tdpr"
      config="$root/arms/sam/config/agent-feed.yaml"; agent=BenchAgent; extra=()
      case "$arm" in
        sam-tuned) config="$root/arms/sam/config/agent-feed-tuned.yaml" ;;
        sam-wf) config="$root/arms/sam/config/workflow-feed.yaml"; agent=FeedMonitor; extra=(--workflow-input) ;;
        # The original build's map node rejected the SQL tool's typed rows; sam-mapfix
        # is that build with the fix, which later releases include.
        sam-wf-jev) bin="$root/bin/sam-mapfix"; config="$root/arms/sam/config/workflow-feed-jev.yaml"
          agent=FeedMonitorJev; extra=(--workflow-input) ;;
      esac
      # A red/green check runs one arm on another build.
      [ -n "${SAM_BIN_OVERRIDE:-}" ] && bin="$SAM_BIN_OVERRIDE"
      # A release run takes every arm's tools from the release's tool directory.
      [ -n "${SAM_TOOLS_OVERRIDE:-}" ] && tools_dir="$SAM_TOOLS_OVERRIDE"
      # A config A/B runs one arm with another agent config .
      [ -n "${SAM_CONFIG_OVERRIDE:-}" ] && config="$SAM_CONFIG_OVERRIDE"
      state="$state_root/feed-${OUT_NAME:-feed}-$arm-$MODEL-$(date +%s)"
      # The OpenRouter key is the decision model's, read only for the Jev arm and
      # only by its SAM process.
      (if [ "$arm" = "sam-wf-jev" ]; then set -a; . "${OPENROUTER_ENV:?OpenRouter env file for sam-wf-jev}"; set +a; fi
       SAM_BIN="$bin" SAM_TOOLS_DIR="$tools_dir" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
         BENCH_AGENT_CONFIG="$config" BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" \
         BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" BENCH_SAM_PORT="$sam_port" \
         exec bash arms/sam/up.sh) > "$out/sam-$arm.log" 2>&1 &
      sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      sleep 15
      "$py" -m arms.sam.run --arm "$arm" --dataset feed --set "$set_name" --model "$MODEL" --agent "$agent" \
        --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" \
        --repeats "$REPEATS" --concurrency "$CONCURRENCY" ${extra[@]+"${extra[@]}"} --out "$out/$arm.jsonl"
      kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true
      ;;
    da-*)
      BENCH_FEED=1 BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m arms.da.run --dataset feed \
        --set "$set_name" --model "$MODEL" --variant stock --repeats "$REPEATS" --concurrency "$CONCURRENCY" \
        --out "$out/$arm.jsonl"
      ;;
    lg-pipeline)
      BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m arms.pipeline.run --set "$set_name" \
        --model "$MODEL" --repeats "$REPEATS" --out "$out/$arm.jsonl"
      ;;
  esac
  kill "$tap_pid"; wait "$tap_pid" 2>/dev/null || true
done
echo "feed done"
