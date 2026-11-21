#!/usr/bin/env bash
# Fan-out study: one user request with k log investigations, done by a single
# agent, a single agent that can run sub_task copies of itself, and an
# orchestrator that delegates to an Investigator peer (several ways of passing
# results back). Every arm's stack is started first, then ONE lockstep driver
# (fanout.lockstep) sends the same task to all arms at the same moment, so the
# wall-clock times of the arms cover the same window.
#
#   MAX_SPEND=40 python scripts/with_llm_env.py <env> -- bash scripts/run_fanout.sh claude-sonnet-5-5 12000
#
# Arms (ARMS, space separated; default below), with the model and task set each uses:
#   single        agent-fanout-single.yaml       model $1, set all
#   single-haiku  agent-fanout-single.yaml       claude-haiku-5-5, set all
#   subtask       agent-fanout-subtask.yaml      model $1, set all
#   peers-text    agent-fanout-peers-text.yaml   model $1, set notes
#   peers-ref     agent-fanout-peers-ref.yaml    model $1, set all
#   peers-mixed   agent-fanout-peers-mixed.yaml  model $1, set all (Investigator on PEER_MODEL)
#   peers-pad     agent-fanout-peers-pad.yaml    model $1, set chain
# Ports, for arm index i in ARMS: tap BASE+10*i+1, SAM gateway BASE+10*i+2.
# Env: MAX_SPEND (required, USD, passed to the driver's spend guard), REPEATS (1),
# FILTER (empty; appended verbatim to every arm's set, e.g. @i1 or :k8@i1),
# OUT_NAME (fanout), SAM_BUILD (sam-main1104), BENCH_STATE_ROOT, PEER_MODEL
# (claude-haiku-5-5), WARMUP (1), ORDER_SEED (20261117), TURN_TIMEOUT (900),
# MAX_RERUNS (1), BENCH_PY, TAP_DUMP_BODIES, DRY_RUN=1 (print the mapping, the
# plan and the driver command; start nothing).
# BENCH_LLM_UPSTREAM must be unset: a proxy in front of the provider can cap
# parallel requests and would bias the fan-out arms.
# Results: results/$OUT_NAME/ (flat: arms differ in model). Exit status: the
# driver's (3 = stopped by the spend guard), or 1 if an arm was dropped at startup.
set -euo pipefail

MODEL="${1:?model id}"
BASE="${2:?base port}"
ARMS="${ARMS:-single single-haiku subtask peers-ref peers-mixed peers-text peers-pad}"
REPEATS="${REPEATS:-1}"
FILTER="${FILTER:-}"
OUT_NAME="${OUT_NAME:-fanout}"
SAM_BUILD="${SAM_BUILD:-sam-main1104}"
PEER_MODEL="${PEER_MODEL:-claude-haiku-5-5}"
WARMUP="${WARMUP:-1}"
ORDER_SEED="${ORDER_SEED:-20261117}"
TURN_TIMEOUT="${TURN_TIMEOUT:-900}"
MAX_RERUNS="${MAX_RERUNS:-1}"
DRY_RUN="${DRY_RUN:-0}"
HAIKU_MODEL="claude-haiku-5-5"
UPSTREAM="https://api.anthropic.com"
STACK_READY_SECONDS="${STACK_READY_SECONDS:-120}"
PEER_DISCOVERY_SECONDS="${PEER_DISCOVERY_SECONDS:-25}"

if [ -n "${BENCH_LLM_UPSTREAM:-}" ]; then
  echo "refusing to run: BENCH_LLM_UPSTREAM is set; a proxy in front of the provider can cap parallel requests and bias the fan-out arms. Unset it and use a direct Anthropic key." >&2
  exit 2
fi
if [ -z "${MAX_SPEND:-}" ]; then
  echo "refusing to run: MAX_SPEND (USD) is required, e.g. MAX_SPEND=40" >&2
  exit 2
fi
case "$MAX_SPEND" in
  *[!0-9.]* | . | "" | *.*.*) echo "refusing to run: MAX_SPEND must be a number of USD, got '$MAX_SPEND'" >&2; exit 2 ;;
esac
: "${ANTHROPIC_API_KEY:?Anthropic API key}"
export BENCH_CLIENT_SURFACE="${BENCH_CLIENT_SURFACE:-ui}"

TAP_ARGS=(--upstream "$UPSTREAM")
[ -n "${TAP_DUMP_BODIES:-}" ] && TAP_ARGS+=(--dump-bodies "$TAP_DUMP_BODIES")

root="$(cd "$(dirname "$0")/.." && pwd)"
py="${BENCH_PY:-$root/.venv/bin/python}"
out="$root/results/$OUT_NAME"
state_root="${BENCH_STATE_ROOT:-/tmp/agent-mesh-benchmarks}"
epoch="$(date +%s)"
cd "$root"

arm_config() {
  case "$1" in
    single | single-haiku) echo "$root/arms/sam/config/agent-fanout-single.yaml" ;;
    *) echo "$root/arms/sam/config/agent-fanout-$1.yaml" ;;
  esac
}

arm_model() {
  case "$1" in
    single-haiku) echo "$HAIKU_MODEL" ;;
    *) echo "$MODEL" ;;
  esac
}

arm_set() {
  local set
  case "$1" in
    peers-text) set=notes ;;
    peers-pad) set=chain ;;
    *) set=all ;;
  esac
  echo "$set$FILTER"
}

arm_state_dir() {
  echo "$state_root/fanout-$OUT_NAME-$1-$(arm_model "$1")-$epoch"
}

# Prints plan.json for the arms given as repeated groups of six arguments
# (arm model set baseUrl platformDb tapLog) after the output path ("-" = stdout).
PLAN_WRITER='
import json, sys
path, fields = sys.argv[1], sys.argv[2:]
keys = ["arm", "model", "set", "baseUrl", "platformDb", "tapLog"]
plan = [dict(zip(keys, fields[i:i + 6]), agent="BenchAgent") for i in range(0, len(fields), 6)]
text = json.dumps(plan, indent=2) + "\n"
if path == "-":
    sys.stdout.write(text)
else:
    with open(path, "w") as f:
        f.write(text)
'

driver_command() {
  local cmd=("$py" -m fanout.lockstep --plan "$out/plan.json" --out-dir "$out" --repeats "$REPEATS"
    --order-seed "$ORDER_SEED" --turn-timeout "$TURN_TIMEOUT" --max-reruns "$MAX_RERUNS" --max-spend "$MAX_SPEND")
  [ "$WARMUP" = 1 ] && cmd+=(--warmup)
  printf '%s\n' "${cmd[@]}"
}

plan_fields_for() {
  local arm="$1" sam_port="$2"
  printf '%s\n' "$arm" "$(arm_model "$arm")" "$(arm_set "$arm")" "http://127.0.0.1:$sam_port" \
    "$(arm_state_dir "$arm")/home/data/platform.db" "$out/tap-$arm.jsonl"
}

# Reads newline-separated words into the global array `lines`.
read_lines() {
  lines=()
  local line
  while IFS= read -r line; do lines+=("$line"); done
}

if [ "$DRY_RUN" = 1 ]; then
  i=0
  missing=0
  plan_args=()
  for arm in $ARMS; do
    config="$(arm_config "$arm")"
    sam_port=$((BASE + 10 * i + 2))
    printf '%s %s %s %s %s %s %s %s\n' "$arm" "$config" "$(arm_model "$arm")" "$(arm_set "$arm")" \
      $((BASE + 10 * i + 1)) "$sam_port" "$(arm_state_dir "$arm")" "$out/$arm.jsonl"
    [ -f "$config" ] || { echo "missing config for arm $arm: $config" >&2; missing=1; }
    read_lines < <(plan_fields_for "$arm" "$sam_port")
    plan_args+=("${lines[@]}")
    i=$((i + 1))
  done
  echo "plan.json would be written to $out/plan.json:"
  "$py" -c "$PLAN_WRITER" - "${plan_args[@]}"
  echo "driver command:"
  read_lines < <(driver_command)
  printf '%s ' "${lines[@]}"
  echo
  exit $missing
fi

wait_ready() {
  local url="$1"
  curl -sf -o /dev/null "$url"
}

# Kills the whole process tree under $1, children first.
kill_tree() {
  local pid="$1" child
  for child in $(pgrep -P "$pid" 2>/dev/null); do
    kill_tree "$child"
  done
  kill "$pid" 2>/dev/null || true
}

arm_names=()
tap_pids=()
sam_pids=()
alive=()
sam_ports=()
driver_pid=""

teardown() {
  local i pid
  for pid in "$driver_pid" ${sam_pids[@]+"${sam_pids[@]}"} ${tap_pids[@]+"${tap_pids[@]}"}; do
    [ -n "$pid" ] && kill_tree "$pid"
  done
  for pid in "$driver_pid" ${sam_pids[@]+"${sam_pids[@]}"} ${tap_pids[@]+"${tap_pids[@]}"}; do
    [ -n "$pid" ] && { wait "$pid" 2>/dev/null || true; }
  done
  driver_pid=""
  for ((i = 0; i < ${#sam_pids[@]}; i++)); do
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

drop_arm() {
  local i="$1" reason="$2"
  echo "WARNING: arm ${arm_names[$i]} dropped: $reason" >&2
  [ -n "${sam_pids[$i]}" ] && kill_tree "${sam_pids[$i]}"
  [ -n "${tap_pids[$i]}" ] && kill_tree "${tap_pids[$i]}"
  sam_pids[$i]=""
  tap_pids[$i]=""
  alive[$i]=0
  dropped=1
}

warn_on_log_patterns() {
  local arm="$1" log="$2"
  grep -q 'toolset tools not registered' "$log" 2>/dev/null &&
    echo "WARNING: arm $arm: sam log reports 'toolset tools not registered' ($log)"
  grep -q 'address already in use' "$log" 2>/dev/null &&
    echo "WARNING: arm $arm: sam log reports 'address already in use' ($log)"
  return 0
}

mkdir -p "$out" "$state_root"
dropped=0

i=0
for arm in $ARMS; do
  arm_names+=("$arm")
  tap_pids+=("")
  sam_pids+=("")
  alive+=(1)
  sam_ports+=($((BASE + 10 * i + 2)))
  config="$(arm_config "$arm")"
  if [ ! -f "$config" ]; then
    drop_arm "$i" "missing config $config"
  else
    "$py" -m common.anthropic_tap --port $((BASE + 10 * i + 1)) "${TAP_ARGS[@]}" --log "$out/tap-$arm.jsonl" &
    tap_pids[$i]=$!
  fi
  i=$((i + 1))
done

# A tap that cannot bind its port exits at once; SAM would then send its model
# calls to whatever already listens there.
sleep 1
for ((i = 0; i < ${#arm_names[@]}; i++)); do
  [ "${alive[$i]}" = 1 ] || continue
  kill -0 "${tap_pids[$i]}" 2>/dev/null ||
    { tap_pids[$i]=""; drop_arm "$i" "tap on port $((BASE + 10 * i + 1)) did not start"; }
done

for ((i = 0; i < ${#arm_names[@]}; i++)); do
  [ "${alive[$i]}" = 1 ] || continue
  arm="${arm_names[$i]}"
  SAM_BIN="$root/bin/$SAM_BUILD" BENCH_STATE_DIR="$(arm_state_dir "$arm")" BENCH_MODEL="$(arm_model "$arm")" \
    BENCH_PEER_MODEL="$PEER_MODEL" BENCH_AGENT_CONFIG="$(arm_config "$arm")" \
    BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$((BASE + 10 * i + 1))" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
    BENCH_SAM_PORT="${sam_ports[$i]}" bash arms/sam/up-fanout.sh > "$out/sam-$arm.log" 2>&1 &
  sam_pids[$i]=$!
done

ready=()
for ((i = 0; i < ${#arm_names[@]}; i++)); do ready+=(0); done
waited=0
while [ "$waited" -lt "$STACK_READY_SECONDS" ]; do
  pending=0
  for ((i = 0; i < ${#arm_names[@]}; i++)); do
    [ "${alive[$i]}" = 1 ] && [ "${ready[$i]}" = 0 ] || continue
    if wait_ready "http://127.0.0.1:${sam_ports[$i]}/api/v1/version"; then
      ready[$i]=1
    elif ! kill -0 "${sam_pids[$i]}" 2>/dev/null; then
      sam_pids[$i]=""
      drop_arm "$i" "stack exited before answering on port ${sam_ports[$i]} (see $out/sam-${arm_names[$i]}.log)"
    else
      pending=1
    fi
  done
  [ "$pending" = 0 ] && break
  sleep 1
  waited=$((waited + 1))
done
for ((i = 0; i < ${#arm_names[@]}; i++)); do
  [ "${alive[$i]}" = 1 ] && [ "${ready[$i]}" = 0 ] &&
    drop_arm "$i" "stack did not answer on port ${sam_ports[$i]} within ${STACK_READY_SECONDS}s (see $out/sam-${arm_names[$i]}.log)"
done

plan_args=()
for ((i = 0; i < ${#arm_names[@]}; i++)); do
  [ "${alive[$i]}" = 1 ] || continue
  read_lines < <(plan_fields_for "${arm_names[$i]}" "${sam_ports[$i]}")
  plan_args+=("${lines[@]}")
done

driver_rc=1
if [ "${#plan_args[@]}" -eq 0 ]; then
  echo "no live arms; nothing to run" >&2
else
  # Peers discover each other from agent cards published every 10 s.
  sleep "$PEER_DISCOVERY_SECONDS"
  "$py" -c "$PLAN_WRITER" "$out/plan.json" "${plan_args[@]}"
  read_lines < <(driver_command)
  driver_cmd=("${lines[@]}")
  rc_file="$(mktemp "${TMPDIR:-/tmp}/run_fanout_rc.XXXXXX")"
  # Backgrounded and waited on: bash defers a trapped signal while a foreground
  # pipeline runs, so a TERM would not stop the driver until it finished.
  { set +e; "${driver_cmd[@]}" 2>&1 | tee "$out/driver.log"; echo "${PIPESTATUS[0]}" > "$rc_file"; } &
  driver_pid=$!
  wait "$driver_pid" || true
  driver_pid=""
  driver_rc="$(cat "$rc_file" 2>/dev/null || true)"
  rm -f "$rc_file"
  case "$driver_rc" in
    "" | *[!0-9]*) driver_rc=1 ;;
  esac
fi

teardown

for ((i = 0; i < ${#arm_names[@]}; i++)); do
  warn_on_log_patterns "${arm_names[$i]}" "$out/sam-${arm_names[$i]}.log"
done

if [ "$driver_rc" -eq 3 ]; then
  echo "driver stopped by the spend guard (MAX_SPEND=$MAX_SPEND); results so far are in $out"
fi
echo "fanout $OUT_NAME driver exit $driver_rc, arms dropped at startup: $dropped"
if [ "$driver_rc" -eq 0 ] && [ "$dropped" -ne 0 ]; then
  exit 1
fi
exit "$driver_rc"
