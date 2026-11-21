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

[ -n "${SAM_CONTAINER_IMAGE:-}" ] || : "${SAM_BIN:?path to the sam binary under test}"
: "${BENCH_STATE_DIR:?isolated state directory}"
: "${BENCH_MODEL:?model id}"
: "${ANTHROPIC_API_KEY:?Anthropic API key}"

here="$(cd "$(dirname "$0")" && pwd)"
export BENCH_ROOT="${BENCH_ROOT:-$(cd "$here/../.." && pwd)}"
mkdir -p "$BENCH_STATE_DIR/data"
: > "$BENCH_STATE_DIR/.env"

export BENCH_ANTHROPIC_BASE_URL="${BENCH_ANTHROPIC_BASE_URL:-https://api.anthropic.com}"
export BENCH_GATEWAY_LLM_BASE_URL="${BENCH_GATEWAY_LLM_BASE_URL:-https://api.anthropic.com}"
# A gpt-* model reaches an OpenAI-compatible upstream (the LiteLLM proxy) through Agent Mesh's
# OpenAI provider, by the same tap; the agent and gateway name it with the provider prefix.
case "$BENCH_MODEL" in
  gpt-*)
    BENCH_MODEL="openai/$BENCH_MODEL"
    BENCH_ANTHROPIC_BASE_URL="${BENCH_ANTHROPIC_BASE_URL%/}/v1"
    BENCH_GATEWAY_LLM_BASE_URL="${BENCH_GATEWAY_LLM_BASE_URL%/}/v1" ;;
  gemini-*)
    BENCH_MODEL="gemini/$BENCH_MODEL"
    BENCH_ANTHROPIC_BASE_URL="${BENCH_ANTHROPIC_BASE_URL%/}/v1beta"
    BENCH_GATEWAY_LLM_BASE_URL="${BENCH_GATEWAY_LLM_BASE_URL%/}/v1beta" ;;
esac
export BENCH_STATE_DIR BENCH_MODEL ANTHROPIC_API_KEY
export SAM_DATA_DIR="$BENCH_STATE_DIR/data"
export SAM_TOOLS_DIR="${SAM_TOOLS_DIR:-$HOME/.sam/tools}"
export SAM_FEATURE_TOKEN_GOVERNANCE=true
export BENCH_SAM_PORT="${BENCH_SAM_PORT:-8800}"
export LLM_SERVICE_ENDPOINT="$BENCH_ANTHROPIC_BASE_URL"
export LLM_SERVICE_API_KEY="$ANTHROPIC_API_KEY"
export LLM_SERVICE_GENERAL_MODEL_NAME="$BENCH_MODEL"
export LLM_SERVICE_PLANNING_MODEL_NAME="$BENCH_MODEL"
export BENCH_MCP_PYTHON="${BENCH_MCP_PYTHON:-$BENCH_ROOT/.venv/bin/python}"

mkdir -p "$BENCH_STATE_DIR/home"
cd "$BENCH_STATE_DIR"
run_args=(run "${BENCH_AGENT_CONFIG:-$here/config/agent.yaml}" "$here/config/webui.yaml" --embedded
  --sam-home "$BENCH_STATE_DIR/home" --listen ":$BENCH_SAM_PORT")
[ -z "${SAM_CONTAINER_IMAGE:-}" ] && exec "$SAM_BIN" "${run_args[@]}"

# Container mode (arms/sam/container): the same command in an image built from the release's STR
# image, which holds the tools and the Python sandbox, and its Linux `sam`. The repository and the
# state directory are mounted at the same paths, so every path in the configs and records holds,
# and the host's taps are reached through the container gateway. Variables pass by name, so no
# key is written on a command line.
to_host() { printf '%s' "$1" | sed -E 's#//(127\.0\.0\.1|localhost)([:/])#//host.docker.internal\2#'; }
export BENCH_ANTHROPIC_BASE_URL="$(to_host "$BENCH_ANTHROPIC_BASE_URL")"
export BENCH_GATEWAY_LLM_BASE_URL="$(to_host "$BENCH_GATEWAY_LLM_BASE_URL")"
export LLM_SERVICE_ENDPOINT="$BENCH_ANTHROPIC_BASE_URL"
export SAM_TOOLS_DIR=/opt/sam/builtin-tools BENCH_MCP_PYTHON=/opt/bench-venv/bin/python
# HOME changes only inside the container: the host's docker CLI finds its context through HOME.
env_args=(-e "HOME=$BENCH_STATE_DIR/home")
for name in $(compgen -e); do
  case "$name" in SAM_*|BENCH_*|LLM_SERVICE_*|ANTHROPIC_*|OPENROUTER_*) env_args+=(-e "$name") ;; esac
done
# Inside the container Agent Mesh must listen on every interface for the port mapping to reach it
# (with an empty host it binds loopback); the mapping itself publishes only on the host's loopback.
run_args[${#run_args[@]}-1]="0.0.0.0:$BENCH_SAM_PORT"
exec docker run --rm --init --name "bench-sam-$BENCH_SAM_PORT" --user "$(id -u):$(id -g)" \
  --add-host host.docker.internal:host-gateway -p "127.0.0.1:$BENCH_SAM_PORT:$BENCH_SAM_PORT" \
  -v "$BENCH_ROOT:$BENCH_ROOT" -v "$BENCH_STATE_DIR:$BENCH_STATE_DIR" -w "$BENCH_STATE_DIR" \
  "${env_args[@]}" "$SAM_CONTAINER_IMAGE" sam "${run_args[@]}"
