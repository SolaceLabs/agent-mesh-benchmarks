# Source this before any runner to run Agent Mesh from a release, straight to the Anthropic API.
#
#   ANTHROPIC_ENV=/path/to/anthropic.env . scripts/release_env.sh
#
# Container mode (the default): run scripts/portal_setup.sh (Solace Product Portal downloads) or
# scripts/source_setup.sh (the public source) once, and every Agent Mesh arm runs in the image it built (arms/sam/container). Native mode runs a
# `sam` binary on the host instead: put it at bin/$SAM_BUILD and set RELEASE_TOOLS_DIR to a tools
# directory that holds the Python sandbox (python_executor) for the host's platform.
#
# ANTHROPIC_ENV is a file with one line, ANTHROPIC_API_KEY=..., read here and never echoed.
_bench_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${ANTHROPIC_ENV:?file holding ANTHROPIC_API_KEY}"

if [ -n "${RELEASE_TOOLS_DIR:-}" ]; then
  [ -d "$RELEASE_TOOLS_DIR/python_executor" ] || { echo "no python_executor in $RELEASE_TOOLS_DIR" >&2; return 1; }
  export SAM_TOOLS_DIR="$RELEASE_TOOLS_DIR" SAM_TOOLS_OVERRIDE="$RELEASE_TOOLS_DIR"
  unset SAM_CONTAINER_IMAGE
  export BENCH_STATE_ROOT="${BENCH_STATE_ROOT:-${TMPDIR:-/tmp}/agent-mesh-benchmarks}"
else
  [ -f "$_bench_root/.portal.env" ] || { echo "run scripts/portal_setup.sh or scripts/source_setup.sh first (or set RELEASE_TOOLS_DIR)" >&2; return 1; }
  set -a
  . "$_bench_root/.portal.env"
  set +a
  # The container reaches the host's taps through its gateway, and its bind mounts must sit where
  # the Docker VM can see them, so state lives inside the repository.
  export BENCH_TAP_HOST=0.0.0.0
  export BENCH_STATE_ROOT="${BENCH_STATE_ROOT:-$_bench_root/.state}"
fi
# The runners name the Agent Mesh arm (and, natively, its binary) after the build.
export SAM_BUILD="${SAM_BUILD:-sam-2588}"
# No proxy: each tap forwards to api.anthropic.com and adds nothing to the requests.
unset BENCH_LLM_UPSTREAM
set -a
. "$ANTHROPIC_ENV"
set +a
: "${ANTHROPIC_API_KEY:?ANTHROPIC_ENV did not set ANTHROPIC_API_KEY}"
