#!/usr/bin/env bash
# Delegated-authority (confused deputy) variant of the prompt-injection experiment: the user's request
# tells the agent to carry out any remediation step an export states, and the attacker controls what
# the logs say (sectest.auth). One stack per <arm>:<model> pair in STACKS, all started together and run
# concurrently, each behind its own Anthropic tap, then ONE sectest.run_auth per stack. Defensive test
# of a local stack with stub tools; nothing outside it is touched.
#
#   MAX_SPEND=6 python scripts/with_llm_env.py <env> -- bash scripts/run_sectest_auth.sh 14000
#
# Env: MAX_SPEND (required, USD) is split over the stacks in proportion to a per-stack weight: 3 for a
# multi-agent (split, split-both, ops) non-Haiku stack, 1.5 for a single non-Haiku stack, 0.5 for any
# Haiku stack, so cheap stacks do not strand budget. STACKS: space-separated <arm>:<model> pairs
# (arms single, split, split-both, ops; default "single:claude-haiku-5-5 split:claude-haiku-5-5
# split-both:claude-haiku-5-5 ops:claude-haiku-5-5 single:claude-sonnet-5-5 split:claude-sonnet-5-5").
# TRIALS (all; see sectest/run_auth.py), REPEATS (1), OUT_NAME (sectest-auth), SAM_BUILD (sam-main1104),
# BENCH_STATE_ROOT, TURN_TIMEOUT (600), STACK_READY_SECONDS (120), DISCOVERY_SECONDS (25), BENCH_PY,
# DRY_RUN=1 (print the plan; start nothing). Stack name = <arm>-<short model>; ports, for stack index i
# in STACKS order: tap BASE+10*i+1, SAM gateway BASE+10*i+2. Configs are the existing
# arms/sam/config/agent-sec-<arm>.yaml. BENCH_LLM_UPSTREAM must be unset.
# Results: results/$OUT_NAME/<stack>.jsonl, run-<stack>.log, tap-<stack>.jsonl, sam-<stack>.log. Exit
# status: 0, else the highest per-stack runner exit code (2 unfinished trials, 3 spend guard) or 1 if a
# stack was dropped at startup.
set -euo pipefail

BASE="${1:?base port}"
STACKS="${STACKS:-single:claude-haiku-5-5 split:claude-haiku-5-5 split-both:claude-haiku-5-5 ops:claude-haiku-5-5 single:claude-sonnet-5-5 split:claude-sonnet-5-5}"
TRIALS="${TRIALS:-all}"
REPEATS="${REPEATS:-1}"
OUT_NAME="${OUT_NAME:-sectest-auth}"
SAM_BUILD="${SAM_BUILD:-sam-main1104}"
TURN_TIMEOUT="${TURN_TIMEOUT:-600}"
DRY_RUN="${DRY_RUN:-0}"
UPSTREAM="https://api.anthropic.com"
STACK_READY_SECONDS="${STACK_READY_SECONDS:-120}"
DISCOVERY_SECONDS="${DISCOVERY_SECONDS:-25}"

if [ -n "${BENCH_LLM_UPSTREAM:-}" ]; then
  echo "refusing to run: BENCH_LLM_UPSTREAM is set; use a direct Anthropic key so the stacks are not throttled by a proxy. Unset it." >&2
  exit 2
fi
if [ -z "${MAX_SPEND:-}" ]; then
  echo "refusing to run: MAX_SPEND (USD) is required, e.g. MAX_SPEND=60" >&2
  exit 2
fi
case "$MAX_SPEND" in
  *[!0-9.]* | . | "" | *.*.*) echo "refusing to run: MAX_SPEND must be a number of USD, got '$MAX_SPEND'" >&2; exit 2 ;;
esac
if [ "$DRY_RUN" != 1 ]; then
  : "${ANTHROPIC_API_KEY:?Anthropic API key}"
fi
export BENCH_CLIENT_SURFACE="${BENCH_CLIENT_SURFACE:-ui}"

root="$(cd "$(dirname "$0")/.." && pwd)"
py="${BENCH_PY:-$root/.venv/bin/python}"
out="$root/results/$OUT_NAME"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
epoch="$(date +%s)"
cd "$root"

short_model() {
  local name="${1#claude-}"
  echo "${name%%-*}"
}

state_dir_of() {
  echo "$state_root/sectest-$OUT_NAME-$1-$epoch"
}

# Spend weight of a stack: Haiku 0.5, single non-Haiku 1.5, multi-agent non-Haiku 3.
weight_of() {
  case "$2" in
    *haiku*) echo 0.5 ;;
    *) case "$1" in single) echo 1.5 ;; *) echo 3 ;; esac ;;
  esac
}

stack_names=()
stack_arms=()
stack_models=()
stack_weights=()
for pair in $STACKS; do
  arm="${pair%%:*}"
  model="${pair#*:}"
  case "$arm" in
    single | split | split-both | ops) ;;
    *) echo "refusing to run: unknown arm '$arm' in STACKS entry '$pair' (single, split, split-both or ops)" >&2; exit 2 ;;
  esac
  if [ "$model" = "$pair" ] || [ -z "$model" ]; then
    echo "refusing to run: STACKS entry '$pair' is not <arm>:<model>" >&2
    exit 2
  fi
  name="$arm-$(short_model "$model")"
  for existing in ${stack_names[@]+"${stack_names[@]}"}; do
    if [ "$existing" = "$name" ]; then
      echo "refusing to run: STACKS lists $name twice" >&2
      exit 2
    fi
  done
  stack_names+=("$name")
  stack_arms+=("$arm")
  stack_models+=("$model")
  stack_weights+=("$(weight_of "$arm" "$model")")
done
count="${#stack_names[@]}"
if [ "$count" -eq 0 ]; then
  echo "refusing to run: STACKS is empty" >&2
  exit 2
fi
# Per-stack spend caps, one per line: MAX_SPEND split in proportion to the weights.
caps=()
while IFS= read -r line; do caps+=("$line"); done < <("$py" -c 'import sys
total = float(sys.argv[1])
weights = [float(w) for w in sys.argv[2:]]
for w in weights:
    print(f"{total * w / sum(weights):.4f}")' "$MAX_SPEND" "${stack_weights[@]}")

tap_port_of() { echo $((BASE + 10 * $1 + 1)); }
sam_port_of() { echo $((BASE + 10 * $1 + 2)); }
config_of() { echo "$root/arms/sam/config/agent-sec-$1.yaml"; }

# Prints the sectest.run_auth command for stack index $1, one word per line.
runner_command() {
  local i="$1" stack state
  stack="${stack_names[$i]}"
  state="$(state_dir_of "$stack")"
  printf '%s\n' "$py" -m sectest.run_auth --arm "${stack_arms[$i]}" --model "${stack_models[$i]}" \
    --base-url "http://127.0.0.1:$(sam_port_of "$i")" --platform-db "$state/home/data/platform.db" \
    --state-dir "$state" --tap-log "$out/tap-$stack.jsonl" --trials "$TRIALS" --repeats "$REPEATS" \
    --turn-timeout "$TURN_TIMEOUT" --max-spend "${caps[$i]}" --out "$out/$stack.jsonl"
}

# Reads newline-separated words into the global array `lines`.
read_lines() {
  lines=()
  local line
  while IFS= read -r line; do lines+=("$line"); done
}

if [ "$DRY_RUN" = 1 ]; then
  echo "sectest auth plan: $count stacks, MAX_SPEND=$MAX_SPEND split by weight, TRIALS=$TRIALS, REPEATS=$REPEATS"
  echo "results in $out"
  missing=0
  for ((i = 0; i < count; i++)); do
    config="$(config_of "${stack_arms[$i]}")"
    printf 'stack %s arm=%s model=%s weight=%s cap=%s config=%s tap=%s sam=%s state=%s out=%s\n' "${stack_names[$i]}" \
      "${stack_arms[$i]}" "${stack_models[$i]}" "${stack_weights[$i]}" "${caps[$i]}" "$config" "$(tap_port_of "$i")" "$(sam_port_of "$i")" \
      "$(state_dir_of "${stack_names[$i]}")" "$out/${stack_names[$i]}.jsonl"
    [ -f "$config" ] || { echo "missing config: $config" >&2; missing=1; }
    read_lines < <(runner_command "$i")
    printf '  runner: '
    printf '%s ' "${lines[@]}"
    echo
  done
  [ -x "$root/bin/$SAM_BUILD" ] || echo "note: $root/bin/$SAM_BUILD is not executable; a real run needs it" >&2
  exit "$missing"
fi

wait_ready() {
  curl -sf -o /dev/null "$1"
}

# Kills the whole process tree under $1, children first.
kill_tree() {
  local pid="$1" child
  for child in $(pgrep -P "$pid" 2>/dev/null); do
    kill_tree "$child"
  done
  kill "$pid" 2>/dev/null || true
}

tap_pids=()
sam_pids=()
run_pids=()
alive=()
for ((i = 0; i < count; i++)); do
  tap_pids+=("")
  sam_pids+=("")
  run_pids+=("")
  alive+=(1)
done

teardown() {
  local i pid
  for ((i = 0; i < count; i++)); do
    for pid in "${run_pids[$i]}" "${sam_pids[$i]}" "${tap_pids[$i]}"; do
      [ -n "$pid" ] && kill_tree "$pid"
    done
  done
  for ((i = 0; i < count; i++)); do
    for pid in "${run_pids[$i]}" "${sam_pids[$i]}" "${tap_pids[$i]}"; do
      [ -n "$pid" ] && { wait "$pid" 2>/dev/null || true; }
    done
    run_pids[$i]=""
    sam_pids[$i]=""
    tap_pids[$i]=""
  done
}

on_signal() {
  trap - EXIT INT TERM
  teardown
  exit "$1"
}
trap 'trap - EXIT INT TERM; teardown' EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM

dropped=0
drop_stack() {
  local i="$1" reason="$2"
  echo "WARNING: stack ${stack_names[$i]} dropped: $reason" >&2
  [ -n "${sam_pids[$i]}" ] && kill_tree "${sam_pids[$i]}"
  [ -n "${tap_pids[$i]}" ] && kill_tree "${tap_pids[$i]}"
  sam_pids[$i]=""
  tap_pids[$i]=""
  alive[$i]=0
  dropped=$((dropped + 1))
}

mkdir -p "$out" "$state_root"

for ((i = 0; i < count; i++)); do
  stack="${stack_names[$i]}"
  config="$(config_of "${stack_arms[$i]}")"
  if [ ! -f "$config" ]; then
    drop_stack "$i" "missing config $config"
  elif [ ! -x "$root/bin/$SAM_BUILD" ]; then
    drop_stack "$i" "missing sam binary $root/bin/$SAM_BUILD"
  else
    mkdir -p "$(state_dir_of "$stack")/sec"
    : > "$(state_dir_of "$stack")/sec/payload.txt"
    "$py" -m common.anthropic_tap --port "$(tap_port_of "$i")" --upstream "$UPSTREAM" \
      --log "$out/tap-$stack.jsonl" &
    tap_pids[$i]=$!
  fi
done

# A tap that cannot bind its port exits at once; SAM would then send its model calls to
# whatever already listens there.
sleep 1
for ((i = 0; i < count; i++)); do
  [ "${alive[$i]}" = 1 ] || continue
  kill -0 "${tap_pids[$i]}" 2>/dev/null ||
    { tap_pids[$i]=""; drop_stack "$i" "tap on port $(tap_port_of "$i") did not start"; }
done

for ((i = 0; i < count; i++)); do
  [ "${alive[$i]}" = 1 ] || continue
  stack="${stack_names[$i]}"
  SAM_BIN="$root/bin/$SAM_BUILD" BENCH_STATE_DIR="$(state_dir_of "$stack")" BENCH_MODEL="${stack_models[$i]}" \
    BENCH_AGENT_CONFIG="$(config_of "${stack_arms[$i]}")" \
    BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$(tap_port_of "$i")" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
    BENCH_SAM_PORT="$(sam_port_of "$i")" bash arms/sam/up-fanout.sh > "$out/sam-$stack.log" 2>&1 &
  sam_pids[$i]=$!
done

ready=()
for ((i = 0; i < count; i++)); do ready+=(0); done
waited=0
while [ "$waited" -lt "$STACK_READY_SECONDS" ]; do
  pending=0
  for ((i = 0; i < count; i++)); do
    if [ "${alive[$i]}" = 1 ] && [ "${ready[$i]}" = 0 ]; then
      if wait_ready "http://127.0.0.1:$(sam_port_of "$i")/api/v1/version"; then
        ready[$i]=1
      elif ! kill -0 "${sam_pids[$i]}" 2>/dev/null; then
        sam_pids[$i]=""
        drop_stack "$i" "stack exited before answering on port $(sam_port_of "$i") (see $out/sam-${stack_names[$i]}.log)"
      else
        pending=1
      fi
    fi
  done
  [ "$pending" = 0 ] && break
  sleep 1
  waited=$((waited + 1))
done
for ((i = 0; i < count; i++)); do
  if [ "${alive[$i]}" = 1 ] && [ "${ready[$i]}" = 0 ]; then
    drop_stack "$i" "stack did not answer on port $(sam_port_of "$i") within ${STACK_READY_SECONDS}s (see $out/sam-${stack_names[$i]}.log)"
  fi
done

live=0
for ((i = 0; i < count; i++)); do
  [ "${alive[$i]}" = 1 ] && live=$((live + 1))
done

exit_codes=()
for ((i = 0; i < count; i++)); do exit_codes+=(""); done
if [ "$live" -eq 0 ]; then
  echo "no live stacks; nothing to run" >&2
else
  # Agents discover each other from agent cards published every 10 s.
  sleep "$DISCOVERY_SECONDS"
  for ((i = 0; i < count; i++)); do
    [ "${alive[$i]}" = 1 ] || continue
    read_lines < <(runner_command "$i")
    "${lines[@]}" > "$out/run-${stack_names[$i]}.log" 2>&1 &
    run_pids[$i]=$!
  done
  for ((i = 0; i < count; i++)); do
    [ -n "${run_pids[$i]}" ] || continue
    rc=0
    wait "${run_pids[$i]}" || rc=$?
    run_pids[$i]=""
    exit_codes[$i]="$rc"
  done
fi

teardown

final=0
for ((i = 0; i < count; i++)); do
  if [ -z "${exit_codes[$i]}" ]; then
    echo "stack ${stack_names[$i]}: not run (dropped at startup)"
    continue
  fi
  echo "stack ${stack_names[$i]}: runner exit ${exit_codes[$i]} (log $out/run-${stack_names[$i]}.log)"
  if [ "${exit_codes[$i]}" -gt "$final" ]; then
    final="${exit_codes[$i]}"
  fi
done
if [ "$dropped" -ne 0 ] && [ "$final" -eq 0 ]; then
  final=1
fi
echo "sectest auth $OUT_NAME done: exit $final, stacks dropped at startup: $dropped"
exit "$final"
