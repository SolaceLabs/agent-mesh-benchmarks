#!/usr/bin/env bash
# Many-tools study: 25 independent tasks for one agent holding 80 tools in 8 domains
# (manytools/). Every arm runs in parallel behind its own tap; within an arm,
# attempts run one at a time so the analysis can attribute each tap call to its
# attempt by time window.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_manytools.sh claude-sonnet-5-5
#
# Arms: sam-all (80 tools as 8 stdio MCP servers), sam-skills (8 SAM skills whose
# tools: blocks start the MCP servers on load_skill), da-stock (80 native tools),
# da-skills (deepagents SkillsMiddleware include_tools), da-toolsearch (Anthropic
# server-side tool search via ProviderToolSearchMiddleware).
# SET=all|pilot|<types>, REPEATS, ARMS, PORT_BASE (taps PORT_BASE+1.., SAM PORT_BASE+21..).
# Results: results/${OUT_NAME:-manytools}/<model>/.
set -euo pipefail

MODEL="${1:?model id}"
SET="${SET:-all}"
REPEATS="${REPEATS:-1}"
ARMS="${ARMS:-sam-all sam-skills da-stock da-skills da-toolsearch}"
SAM_BUILD="${SAM_BUILD:-sam-main1104}"
PORT_BASE="${PORT_BASE:-11500}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
UPSTREAM="${BENCH_LLM_UPSTREAM:-https://api.anthropic.com}"
TAP_ARGS=(--upstream "$UPSTREAM")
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
py="$root/.venv/bin/python"
out="$root/results/${OUT_NAME:-manytools}/$MODEL"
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
  local tap_port=$((PORT_BASE + 1 + idx)) sam_port=$((PORT_BASE + 21 + idx))
  "$py" -m common.anthropic_tap --port "$tap_port" "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
  local tap_pid=$!
  sleep 1; kill -0 "$tap_pid" 2>/dev/null || { echo "tap on port $tap_port did not start" >&2; return 1; }
  case "$arm" in
    sam-*)
      local state="$state_root/mt-${OUT_NAME:-manytools}-$arm-$MODEL-$(date +%s)"
      local cfg=agent-manytools.yaml extra=()
      if [ "$arm" = sam-skills ]; then
        cfg=agent-manytools-skills.yaml
        extra=(SAM_SKILLS_DIR="$root/data/manytools/skills-sam" SAM_FEATURE_SKILL_MCP_STDIO=true)
      fi
      env ${extra[@]+"${extra[@]}"} SAM_BIN="$root/bin/$SAM_BUILD" BENCH_STATE_DIR="$state" BENCH_MODEL="$MODEL" \
        BENCH_AGENT_CONFIG="$root/arms/sam/config/$cfg" \
        BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
        BENCH_SAM_PORT="$sam_port" bash arms/sam/up.sh > "$out/sam-$arm.log" 2>&1 &
      local sam_pid=$!
      wait_http "http://127.0.0.1:$sam_port/api/v1/version"
      sleep 15
      "$py" -m arms.sam.run --arm "$arm" --dataset manytools --set "$SET" --model "$MODEL" \
        --base-url "http://127.0.0.1:$sam_port" --platform-db "$state/home/data/platform.db" \
        --repeats "$REPEATS" --concurrency 1 --out "$out/$arm-$SET.jsonl" > "$out/run-$arm.log" 2>&1 || true
      kill "$sam_pid"; wait "$sam_pid" 2>/dev/null || true
      echo "$state" >> "$out/state-dirs.txt"
      ;;
    da-*)
      PATH="$da_path" BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$tap_port" "$py" -m manytools.da_run --builder manytools.da \
        --dataset manytools --set "$SET" --model "$MODEL" --variant "${arm#da-}" --repeats "$REPEATS" \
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
echo "manytools done"
