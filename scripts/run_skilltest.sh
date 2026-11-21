#!/usr/bin/env bash
# Skill test: do two teams' house rules, loaded as skills into ONE agent, conflict, and does a skill the model
# never loads fail silently? 6 refund incidents x 4 wordings = 24 tasks (skilltest/gen.py; two of the wordings are
# two-turn sessions) x arms x models x repeats, graded by skilltest/grade.py. Offline design notes: skilltest/arms.py.
# Not a lockstep run: wall-clock is a secondary figure here.
#
#   MAX_SPEND=30 python scripts/with_llm_env.py <env> -- bash scripts/run_skilltest.sh 12000
#   DRY_RUN=1 MAX_SPEND=30 bash scripts/run_skilltest.sh 12000      # print the plan, start nothing, need no key
#
# One stack (tap + embedded SAM via arms/sam/up-fanout.sh + one skilltest.run) per (arm, model), all running at once.
# For stack index i (arms outer, models inner): tap port BASE+10*i+1, SAM gateway BASE+10*i+2.
# Env: ARMS ("one-skills one-skills-scoped one-skills-vague one-prompt peers"), MODELS ("claude-sonnet-5-5
# claude-haiku-5-5"), REPEATS (1), CASES (all | wording[+wording...][@incident[+incident...]], wordings explicit,
# implicit, seq-fin-first, seq-sup-first, incidents 1..6, e.g. explicit+seq-fin-first@1+2), OUT_NAME (skilltest),
# SAM_BUILD (sam-main1104),
# MAX_SPEND (required, USD, split evenly across the stacks: each runner's --max-spend), DRY_RUN=1,
# TURN_TIMEOUT (300), ORDER_SEED (20261117), DISCOVERY_WAIT (25 s after the stacks answer, for peers to find each
# other), SKILL_INIT_WAIT (35 s: with a skills arm the wait is at least this, the STR republishes skill descriptions
# every 30 s), STACK_READY_SECONDS (120), BENCH_STATE_ROOT, BENCH_PY, TAP_DUMP_BODIES (keep the first N request bodies
# per tap; skills stacks always keep at least MENU_BODIES (6) for the menu check, see below), MENU_RETRIES (4),
# MENU_WAIT (15 s).
# BENCH_LLM_UPSTREAM must be unset (the arms hit the provider concurrently; a proxy could cap them).
#
# How an arm's skills are selected: the config only names finance-memos and support-replies. Per stack the script
# creates $state/skills, copies data/skilltest/skills-unscoped (one-skills) or skills-scoped (one-skills-scoped) into
# it, and exports SAM_SKILLS_DIR=$state/skills; the other arms get it empty. A copy, because `sam run` writes its own
# built-in sam-* skills into SAM_SKILLS_DIR at start. SAM_FEATURE_SAM_TEMPLATES=false is exported for every stack so
# the one built-in skill that can be auto-attached to every agent stays off.
# Menu check (skills stacks, before the warm-up, done by the runner): one unmeasured probe request, then the request
# body the stack's tap saved must show a load_skill description that lists every skill WITH its description text;
# if not, wait MENU_WAIT s and probe again, up to MENU_RETRIES more times, then the runner exits 5 and the stack is
# reported failed and not run. The verified menu is written to results/$OUT_NAME/menu-<arm>__<model>.txt.
# Results: results/$OUT_NAME/<arm>__<model>.jsonl (+ .warmup/.infra-errors), tap-<arm>__<model>.jsonl, sam-/run- logs.
# Exit status: 0, 3 if any runner was stopped by the spend guard, else 1 when anything failed (a runner that exits 5
# had a menu that never listed its skills) or a stack was dropped.
set -euo pipefail

BASE="${1:?base port}"
ARMS="${ARMS:-one-skills one-skills-scoped one-skills-vague one-prompt peers}"
MODELS="${MODELS:-claude-sonnet-5-5 claude-haiku-5-5}"
REPEATS="${REPEATS:-1}"
CASES="${CASES:-all}"
OUT_NAME="${OUT_NAME:-skilltest}"
SAM_BUILD="${SAM_BUILD:-sam-main1104}"
DRY_RUN="${DRY_RUN:-0}"
TURN_TIMEOUT="${TURN_TIMEOUT:-300}"
ORDER_SEED="${ORDER_SEED:-20261117}"
DISCOVERY_WAIT="${DISCOVERY_WAIT:-25}"
SKILL_INIT_WAIT="${SKILL_INIT_WAIT:-35}"
MENU_BODIES="${MENU_BODIES:-6}"
MENU_RETRIES="${MENU_RETRIES:-4}"
MENU_WAIT="${MENU_WAIT:-15}"
STACK_READY_SECONDS="${STACK_READY_SECONDS:-120}"
UPSTREAM="https://api.anthropic.com"

case "$BASE" in
  "" | *[!0-9]*) echo "refusing to run: base port must be a number, got '$BASE'" >&2; exit 2 ;;
esac
if [ -n "${BENCH_LLM_UPSTREAM:-}" ]; then
  echo "refusing to run: BENCH_LLM_UPSTREAM is set; the arms call the provider concurrently and a proxy in front of it can cap that. Unset it and use a direct Anthropic key." >&2
  exit 2
fi
if [ -z "${MAX_SPEND:-}" ]; then
  echo "refusing to run: MAX_SPEND (USD) is required, e.g. MAX_SPEND=30" >&2
  exit 2
fi
case "$MAX_SPEND" in
  *[!0-9.]* | . | "" | *.*.*) echo "refusing to run: MAX_SPEND must be a number of USD, got '$MAX_SPEND'" >&2; exit 2 ;;
esac
for arm in $ARMS; do
  case "$arm" in
    one-skills | one-skills-scoped | one-skills-vague | one-prompt | peers) ;;
    *) echo "refusing to run: unknown arm '$arm' (one-skills one-skills-scoped one-skills-vague one-prompt peers)" >&2; exit 2 ;;
  esac
done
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

if ! "$py" -c 'import sys; from skilltest import run; run.load_tasks(sys.argv[1])' "$CASES" 2> /dev/null; then
  echo "refusing to run: bad CASES '$CASES' (all | wording[+wording...][@incident[+incident...]], wordings explicit implicit seq-fin-first seq-sup-first, incidents 1..6)" >&2
  exit 2
fi

stack_arm=()
stack_model=()
for arm in $ARMS; do
  for model in $MODELS; do
    stack_arm+=("$arm")
    stack_model+=("$model")
  done
done
n_stacks=${#stack_arm[@]}
if [ "$n_stacks" -eq 0 ]; then
  echo "refusing to run: no arm x model stacks" >&2
  exit 2
fi
per_stack_spend="$(awk -v t="$MAX_SPEND" -v n="$n_stacks" 'BEGIN { printf "%.4f", t / n }')"

arm_config() { echo "$root/arms/sam/config/agent-skill-$1.yaml"; }

arm_skills_variant() {
  case "$1" in
    one-skills) echo skills-unscoped ;;
    one-skills-scoped) echo skills-scoped ;;
    one-skills-vague) echo skills-vague ;;
    *) echo "" ;;
  esac
}

stack_key() { echo "${stack_arm[$1]}__${stack_model[$1]}"; }
tap_port() { echo $((BASE + 10 * $1 + 1)); }
sam_port() { echo $((BASE + 10 * $1 + 2)); }
state_dir() { echo "$state_root/skilltest-$OUT_NAME-${stack_arm[$1]}-${stack_model[$1]}-$epoch"; }

# Bodies the stack's tap keeps: skills stacks need enough for the menu probes; others only what TAP_DUMP_BODIES asks.
dump_bodies() {
  local n="${TAP_DUMP_BODIES:-0}"
  if [ -n "$(arm_skills_variant "${stack_arm[$1]}")" ] && [ "$MENU_BODIES" -gt "$n" ]; then
    n="$MENU_BODIES"
  fi
  echo "$n"
}

runner_command() {
  local i="$1" variant
  variant="$(arm_skills_variant "${stack_arm[$i]}")"
  printf '%s\n' "$py" -m skilltest.run --arm "${stack_arm[$i]}" --model "${stack_model[$i]}" \
    --base-url "http://127.0.0.1:$(sam_port "$i")" --platform-db "$(state_dir "$i")/home/data/platform.db" \
    --tap-log "$out/tap-$(stack_key "$i").jsonl" --max-spend "$per_stack_spend" --out "$out/$(stack_key "$i").jsonl" \
    --repeats "$REPEATS" --cases "$CASES" --turn-timeout "$TURN_TIMEOUT" --order-seed "$ORDER_SEED" --warmup
  if [ -n "$variant" ]; then
    printf '%s\n' --skills-dir "$root/data/skilltest/$variant" --bodies-dir "$out/tap-$(stack_key "$i").bodies" \
      --menu-out "$out/menu-$(stack_key "$i").txt" --menu-retries "$MENU_RETRIES" --menu-wait "$MENU_WAIT"
  fi
}

if [ "$DRY_RUN" = 1 ]; then
  missing=0
  i=0
  while [ "$i" -lt "$n_stacks" ]; do
    arm="${stack_arm[$i]}"
    config="$(arm_config "$arm")"
    variant="$(arm_skills_variant "$arm")"
    printf 'stack %s: arm=%s model=%s config=%s skills=%s tap=%s sam=%s state=%s out=%s spend-cap=$%s\n' \
      "$i" "$arm" "${stack_model[$i]}" "$config" "${variant:-none (empty SAM_SKILLS_DIR)}" "$(tap_port "$i")" "$(sam_port "$i")" \
      "$(state_dir "$i")" "$out/$(stack_key "$i").jsonl" "$per_stack_spend"
    [ -f "$config" ] || { echo "missing config for arm $arm: $config" >&2; missing=1; }
    if [ -n "$variant" ] && [ "$(ls "$root/data/skilltest/$variant"/*/SKILL.md 2> /dev/null | wc -l | tr -d ' ')" != 2 ]; then
      echo "missing skills for arm $arm: data/skilltest/$variant" >&2
      missing=1
    fi
    echo "  tap keeps $(dump_bodies "$i") request bodies"
    echo "  stack env: SAM_SKILLS_DIR=$(state_dir "$i")/skills SAM_FEATURE_SAM_TEMPLATES=false SAM_BIN=$root/bin/$SAM_BUILD BENCH_MODEL=${stack_model[$i]}"
    echo "  runner: $(runner_command "$i" | tr '\n' ' ')"
    i=$((i + 1))
  done
  [ -x "$root/bin/$SAM_BUILD" ] || { echo "missing binary: $root/bin/$SAM_BUILD" >&2; missing=1; }
  [ -f "$root/data/skilltest/tasks.jsonl" ] || { echo "missing tasks: run python -m skilltest.gen" >&2; missing=1; }
  echo "cases: $CASES ($("$py" -c 'import sys; from skilltest import run; print(len(run.load_tasks(sys.argv[1])))' "$CASES") tasks) x repeats $REPEATS per stack"
  echo "waits: stacks answer within ${STACK_READY_SECONDS}s, then ${DISCOVERY_WAIT}s (at least ${SKILL_INIT_WAIT}s with a skills arm)"
  exit "$missing"
fi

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
dropped=0

teardown() {
  local i pid
  for ((i = 0; i < ${#alive[@]}; i++)); do
    for pid in "${run_pids[$i]}" "${sam_pids[$i]}" "${tap_pids[$i]}"; do
      [ -n "$pid" ] && kill_tree "$pid"
    done
  done
  for ((i = 0; i < ${#alive[@]}; i++)); do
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

drop_stack() {
  local i="$1" reason="$2" pid
  echo "WARNING: stack $(stack_key "$i") dropped: $reason" >&2
  for pid in "${sam_pids[$i]}" "${tap_pids[$i]}"; do
    [ -n "$pid" ] && kill_tree "$pid"
  done
  sam_pids[$i]=""
  tap_pids[$i]=""
  alive[$i]=0
  dropped=1
}

mkdir -p "$out" "$state_root"
for ((i = 0; i < n_stacks; i++)); do
  tap_pids+=("")
  sam_pids+=("")
  run_pids+=("")
  alive+=(1)
done

for ((i = 0; i < n_stacks; i++)); do
  if [ ! -f "$(arm_config "${stack_arm[$i]}")" ]; then
    drop_stack "$i" "missing config $(arm_config "${stack_arm[$i]}")"
    continue
  fi
  tap_args=(--upstream "$UPSTREAM")
  [ "$(dump_bodies "$i")" -gt 0 ] && tap_args+=(--dump-bodies "$(dump_bodies "$i")")
  "$py" -m common.anthropic_tap --port "$(tap_port "$i")" "${tap_args[@]}" --log "$out/tap-$(stack_key "$i").jsonl" &
  tap_pids[$i]=$!
done

# A tap that cannot bind its port exits at once; SAM would then send its model calls to whatever already listens there.
sleep 1
for ((i = 0; i < n_stacks; i++)); do
  [ "${alive[$i]}" = 1 ] || continue
  kill -0 "${tap_pids[$i]}" 2>/dev/null ||
    { tap_pids[$i]=""; drop_stack "$i" "tap on port $(tap_port "$i") did not start"; }
done

any_skills_arm=0
for ((i = 0; i < n_stacks; i++)); do
  [ "${alive[$i]}" = 1 ] || continue
  arm="${stack_arm[$i]}"
  state="$(state_dir "$i")"
  variant="$(arm_skills_variant "$arm")"
  mkdir -p "$state/skills"
  if [ -n "$variant" ]; then
    cp -R "$root/data/skilltest/$variant/." "$state/skills/"
    any_skills_arm=1
  fi
  SAM_SKILLS_DIR="$state/skills" SAM_FEATURE_SAM_TEMPLATES=false \
    SAM_BIN="$root/bin/$SAM_BUILD" BENCH_STATE_DIR="$state" BENCH_MODEL="${stack_model[$i]}" \
    BENCH_AGENT_CONFIG="$(arm_config "$arm")" \
    BENCH_ANTHROPIC_BASE_URL="http://127.0.0.1:$(tap_port "$i")" BENCH_GATEWAY_LLM_BASE_URL="$UPSTREAM" \
    BENCH_SAM_PORT="$(sam_port "$i")" bash arms/sam/up-fanout.sh > "$out/sam-$(stack_key "$i").log" 2>&1 &
  sam_pids[$i]=$!
done

ready=()
for ((i = 0; i < n_stacks; i++)); do ready+=(0); done
waited=0
while [ "$waited" -lt "$STACK_READY_SECONDS" ]; do
  pending=0
  for ((i = 0; i < n_stacks; i++)); do
    [ "${alive[$i]}" = 1 ] && [ "${ready[$i]}" = 0 ] || continue
    if curl -sf -o /dev/null "http://127.0.0.1:$(sam_port "$i")/api/v1/version"; then
      ready[$i]=1
    elif ! kill -0 "${sam_pids[$i]}" 2>/dev/null; then
      sam_pids[$i]=""
      drop_stack "$i" "stack exited before answering on port $(sam_port "$i") (see $out/sam-$(stack_key "$i").log)"
    else
      pending=1
    fi
  done
  [ "$pending" = 0 ] && break
  sleep 1
  waited=$((waited + 1))
done
for ((i = 0; i < n_stacks; i++)); do
  [ "${alive[$i]}" = 1 ] && [ "${ready[$i]}" = 0 ] &&
    drop_stack "$i" "stack did not answer on port $(sam_port "$i") within ${STACK_READY_SECONDS}s (see $out/sam-$(stack_key "$i").log)"
done

live=0
for ((i = 0; i < n_stacks; i++)); do
  [ "${alive[$i]}" = 1 ] && live=$((live + 1))
done
rc=1
if [ "$live" -eq 0 ]; then
  echo "no live stacks; nothing to run" >&2
else
  wait_s="$DISCOVERY_WAIT"
  if [ "$any_skills_arm" = 1 ] && [ "$SKILL_INIT_WAIT" -gt "$wait_s" ]; then
    wait_s="$SKILL_INIT_WAIT"
  fi
  sleep "$wait_s"
  for ((i = 0; i < n_stacks; i++)); do
    [ "${alive[$i]}" = 1 ] || continue
    runner=()
    while IFS= read -r word; do runner+=("$word"); done < <(runner_command "$i")
    "${runner[@]}" > "$out/run-$(stack_key "$i").log" 2>&1 &
    run_pids[$i]=$!
  done
  rc=0
  guard=0
  for ((i = 0; i < n_stacks; i++)); do
    [ -n "${run_pids[$i]}" ] || continue
    runner_rc=0
    wait "${run_pids[$i]}" || runner_rc=$?
    run_pids[$i]=""
    echo "stack $(stack_key "$i"): runner exit $runner_rc"
    if [ "$runner_rc" -eq 5 ]; then
      echo "WARNING: stack $(stack_key "$i") FAILED: its load_skill menu never listed the skills with descriptions (see $out/menu-$(stack_key "$i").txt.not-ready); nothing was run on it" >&2
      dropped=1
    fi
    [ "$runner_rc" -eq 3 ] && guard=1
    [ "$runner_rc" -ne 0 ] && rc=1
  done
  [ "$guard" = 1 ] && rc=3
fi

teardown
if [ "$rc" -eq 3 ]; then
  echo "a runner was stopped by the spend guard (MAX_SPEND=$MAX_SPEND over $n_stacks stacks); results so far are in $out"
fi
echo "skilltest $OUT_NAME exit $rc, stacks dropped at startup: $dropped"
if [ "$rc" -eq 0 ] && [ "$dropped" -ne 0 ]; then
  exit 1
fi
exit "$rc"
