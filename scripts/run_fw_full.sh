#!/usr/bin/env bash
# The 2026-11-10 framework comparison (ADK, MAF vs Agent Mesh sam-main1110), the reduced plan:
#   Sonnet 5.5: tables K=3 (stock, tuned, matched); DABstep 100 Hard K=1; long and log sessions with
#               the stock arms at K=1 and the tuned arms at K=3; uploads K=3.
#   Haiku 5.5:  long, log and upload sessions K=1 per framework arm; DABstep pilot K=3.
#   Agent Mesh is not re-run: the comparison reuses the sam-main1104 records (the Sonnet session
#   families did run sam-main1110 on 2026-11-10 before this was decided; kept as a side check).
# Sonnet groups run in parallel, then the Haiku groups. PHASES (default "sonnet haiku") picks phases.
#
#   python scripts/with_llm_env.py <env> -- bash scripts/run_fw_full.sh
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
mkdir -p results/fw1110
export SAM_BUILD=sam-main1110 BENCH_CLIENT_SURFACE=ui
logs=results/fw1110
S=claude-sonnet-5-5
H=claude-haiku-5-5

phase() {
  local model="$1" pids=()
  if [ "$model" = "$S" ]; then
    OUT_NAME=fw1110-tables TAP_BASE=13000 SAM_PORT=13050 DATASETS=deliverables \
      ARMS="adk-stock adk-tuned adk-matched maf-stock maf-tuned maf-matched" \
      bash scripts/run_arms.sh sample "$S" 3 > "$logs/tables-$S.log" 2>&1 & pids+=($!)
    OUT_NAME=fw1110-dabstep TAP_BASE=13100 SAM_PORT=13150 DATASETS=dabstep \
      ARMS="adk-stock adk-tuned maf-stock maf-tuned" \
      bash scripts/run_arms.sh sample "$S" 1 > "$logs/dabstep-$S.log" 2>&1 & pids+=($!)
    stock_k=1; tuned_k=3; base=13200
  else
    OUT_NAME=fw1110-dabstep-pilot TAP_BASE=14000 SAM_PORT=14050 DATASETS=dabstep \
      ARMS="adk-stock adk-tuned maf-stock maf-tuned" \
      bash scripts/run_arms.sh pilot "$H" 3 > "$logs/dabstep-pilot-$H.log" 2>&1 & pids+=($!)
    stock_k=1; tuned_k=1; base=14100
  fi
  for ds in longsession logsession uploadsession; do
    if [ "$ds" = uploadsession ] && [ "$model" = "$S" ]; then
      REPEATS=3 ARMS="adk-stock adk-tuned maf-stock maf-tuned" bash scripts/run_fw.sh "$ds" "$model" "$base" \
        > "$logs/$ds-$model-fw.log" 2>&1 & pids+=($!)
    else
      REPEATS=$stock_k ARMS="adk-stock maf-stock" bash scripts/run_fw.sh "$ds" "$model" "$base" \
        > "$logs/$ds-$model-stock.log" 2>&1 & pids+=($!)
      REPEATS=$tuned_k ARMS="adk-tuned maf-tuned" bash scripts/run_fw.sh "$ds" "$model" $((base + 30)) \
        > "$logs/$ds-$model-tuned.log" 2>&1 & pids+=($!)
    fi
    base=$((base + 100))
  done
  local status=0
  for p in "${pids[@]}"; do wait "$p" || status=1; done
  echo "phase $model done (status $status)"
}

for p in ${PHASES:-sonnet haiku}; do
  case "$p" in sonnet) phase "$S" ;; haiku) phase "$H" ;; esac
done
echo "fw1110 full run done"
