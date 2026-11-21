#!/usr/bin/env bash
# Start one SAM stack for the benchmark, embedded (dev broker, agent, gateway, STR
# in one process), with an isolated state dir so runs never share sessions,
# artifacts, model bindings or a ledger.
#
#   SAM_BIN=/path/to/sam BENCH_STATE_DIR=/tmp/bench-sam-fixed-sonnet BENCH_MODEL=claude-sonnet-5-5 \
#   BENCH_ANTHROPIC_BASE_URL=http://127.0.0.1:8712 ANTHROPIC_API_KEY=... arms/sam/up.sh
#
# Isolation, each piece load-bearing:
#  - the working directory is the state dir: `sam run` loads the nearest .env with
#    override semantics, so running from a checkout would let its .env replace the
#    model and key set here;
#  - --sam-home is inside the state dir: the default home keeps model aliases
#    ("general", "planning") that the platform applies over the agent YAML, so a
#    shared home routes the agent to whatever model and key it saved first;
#  - LLM_SERVICE_* name the same model, base URL and key as the agent YAML, so the
#    aliases a fresh home seeds from them agree with it.
set -euo pipefail

: "${SAM_BIN:?path to the sam binary under test}"
: "${BENCH_STATE_DIR:?isolated state directory}"
: "${BENCH_MODEL:?model id}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"

here="$(cd "$(dirname "$0")" && pwd)"
export BENCH_ROOT="${BENCH_ROOT:-$(cd "$here/../.." && pwd)}"
mkdir -p "$BENCH_STATE_DIR/data"
: > "$BENCH_STATE_DIR/.env"

export BENCH_STATE_DIR BENCH_MODEL ANTHROPIC_API_KEY
export BENCH_ANTHROPIC_BASE_URL="${BENCH_ANTHROPIC_BASE_URL:-https://api.anthropic.com}"
export BENCH_GATEWAY_LLM_BASE_URL="${BENCH_GATEWAY_LLM_BASE_URL:-https://api.anthropic.com}"
export SAM_DATA_DIR="$BENCH_STATE_DIR/data"
export SAM_TOOLS_DIR="${SAM_TOOLS_DIR:-$HOME/.sam/tools}"
export SAM_FEATURE_TOKEN_GOVERNANCE=true
export BENCH_SAM_PORT="${BENCH_SAM_PORT:-8800}"
export LLM_SERVICE_ENDPOINT="$BENCH_ANTHROPIC_BASE_URL"
export LLM_SERVICE_API_KEY="$ANTHROPIC_API_KEY"
export LLM_SERVICE_GENERAL_MODEL_NAME="$BENCH_MODEL"
export LLM_SERVICE_PLANNING_MODEL_NAME="$BENCH_MODEL"

mkdir -p "$BENCH_STATE_DIR/home"
cd "$BENCH_STATE_DIR"
exec "$SAM_BIN" run "${BENCH_AGENT_CONFIG:-$here/config/agent.yaml}" "$here/config/webui.yaml" --embedded \
  --sam-home "$BENCH_STATE_DIR/home" --listen ":$BENCH_SAM_PORT" --health-addr disabled
