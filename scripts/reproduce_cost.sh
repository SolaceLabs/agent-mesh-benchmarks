#!/usr/bin/env bash
# Re-run every published cost row of "Same Model, a Fraction of the Bill" for Agent Mesh (a release)
# and LangChain Deep Agents 0.7.34, straight to the Anthropic API, with the task sets, repetitions
# and arms of the published runs. Three lanes run side by side on separate ports; within a lane the
# families run one after another.
#
#   ANTHROPIC_ENV=... OPENROUTER_ENV=... bash scripts/reproduce_cost.sh [lane...]
#
# Lanes: runs (tables, DABstep), sessions (40-turn, uploads, logs, orders API, incident, two-level
# delegation), others (80 tools, monitor, teams of agents, ticket routing). Results go to
# results/repro-<family>/<model>/. OPENROUTER_ENV is the decision model's key, used only by the
# monitor's decision-node arm and the ticket-routing decision arms. Records are appended and
# resumable, so a lane re-run continues where it stopped.
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
. scripts/release_env.sh
: "${OPENROUTER_ENV:?OpenRouter key file for the decision-node arms}"
S=claude-sonnet-5-5
H=claude-haiku-5-5
export BENCH_CLIENT_SURFACE=ui
log() { echo "[$(date +%T)] $*"; }

lane_runs() {
  log "tables $S"
  ARMS="sam-2588 da-stock" DATASETS=deliverables OUT_NAME=repro-tables SAM_PORT=12000 TAP_BASE=12005 \
    bash scripts/run_arms.sh sample "$S" 3
  log "DABstep $S (Agent Mesh one pass, Deep Agents three, as published)"
  ARMS=sam-2588 DATASETS=dabstep OUT_NAME=repro-dabstep SAM_PORT=12000 TAP_BASE=12005 bash scripts/run_arms.sh sample "$S" 1
  ARMS=da-stock DATASETS=dabstep OUT_NAME=repro-dabstep SAM_PORT=12000 TAP_BASE=12005 bash scripts/run_arms.sh sample "$S" 3
  log "DABstep pilot $H"
  ARMS="sam-2588 da-stock" DATASETS=dabstep OUT_NAME=repro-dabstep-pilot SAM_PORT=12000 TAP_BASE=12005 \
    bash scripts/run_arms.sh pilot "$H" 3
}

lane_sessions() {
  for m in "$S" "$H"; do
    log "40-turn sessions $m"
    ARMS="sam da-stock" SET=all REPEATS=3 CONCURRENCY=2 OUT_NAME=repro-longsession SAM_PORT=12150 TAP_BASE=12155 \
      bash scripts/run_longsession.sh "$m"
    log "uploads $m"
    NO_RG=1 OUT_NAME=repro-uploadsession REPEATS=3 bash scripts/run_newfamilies.sh uploadsession "$m" 12100
    log "logs $m"
    NO_RG=1 OUT_NAME=repro-logsession REPEATS=3 bash scripts/run_newfamilies.sh logsession "$m" 12100
    log "incident $m"
    ARMS="sam da-stock" REPEATS=3 OUT_NAME=repro-overflow PORT_BASE=12200 bash scripts/run_overflow.sh "$m"
  done
  log "orders API $S and $H"
  # BENCH_API_TOOLS=1 gives Deep Agents the orders API as tools; Agent Mesh reaches it through MCP.
  BENCH_API_TOOLS=1 DATASET=apisession ARMS="sam-api da-stock" REPEATS=3 CONCURRENCY=3 OUT_NAME=repro-api SAM_PORT=12150 TAP_BASE=12155 \
    bash scripts/run_longsession.sh "$S"
  DATASET=apisession ARMS=sam-api REPEATS=3 CONCURRENCY=3 OUT_NAME=repro-api SAM_PORT=12150 TAP_BASE=12155 \
    bash scripts/run_longsession.sh "$H"
  log "two-level delegation $S"
  DATASET=hopsession ARMS="sam-chain da-chain" REPEATS=3 CONCURRENCY=3 OUT_NAME=repro-hop SAM_PORT=12150 TAP_BASE=12155 \
    bash scripts/run_longsession.sh "$S"
}

lane_others() {
  for m in "$S" "$H"; do
    log "80 tools $m"
    REPEATS=3 OUT_NAME=repro-manytools PORT_BASE=12300 bash scripts/run_manytools.sh "$m"
  done
  log "monitor $S"
  OPENROUTER_ENV="$OPENROUTER_ENV" SAM_BIN_OVERRIDE="$root/bin/$SAM_BUILD" REPEATS=3 CONCURRENCY=3 OUT_NAME=repro-feed \
    ARMS="sam-main sam-main-fresh sam-wf sam-wf-jev da-stock da-stock-fresh lg-pipeline" SAM_PORT=12400 TAP_BASE=12405 \
    bash scripts/run_feed.sh "$S"
  log "monitor $H"
  SAM_BIN_OVERRIDE="$root/bin/$SAM_BUILD" REPEATS=3 CONCURRENCY=3 OUT_NAME=repro-feed \
    ARMS="sam-main sam-main-fresh sam-wf da-stock da-stock-fresh lg-pipeline" SAM_PORT=12400 TAP_BASE=12405 \
    bash scripts/run_feed.sh "$H"
  log "teams of agents $S"
  REPEATS=3 OUT_NAME=repro-multi SAM_PORT=12500 TAP_BASE=12505 bash scripts/run_multi.sh "$S"
  log "ticket routing $S"
  ARMS="sam-decision sam-decision-escalate sam-lean da-stock" OUT_NAME=repro-triage bash scripts/run_triage.sh "$S" "$OPENROUTER_ENV"
}

lanes=("$@")
[ ${#lanes[@]} -eq 0 ] && lanes=(runs sessions others)
mkdir -p results
for lane in "${lanes[@]}"; do
  "lane_$lane" > "results/repro-lane-$lane.log" 2>&1 &
done
wait
log "all lanes finished"
