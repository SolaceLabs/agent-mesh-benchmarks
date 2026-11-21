#!/usr/bin/env bash
# Run on your machine while run_all.sh runs on the server: copies overhead/prod/out back every
# INTERVAL seconds, so results survive the server's power-off, and once run_all.sh has written its
# done marker makes a last copy and tears the server down.
#
#   STATE_DIR=~/bench-aws TAG=-aws-2588 overhead/prod/aws/watch.sh <local destination dir>
set -uo pipefail
: "${STATE_DIR:?directory provision.sh wrote}"
: "${TAG:?result tag the server run uses}"
dest="${1:?local directory for the copied results}"
interval="${INTERVAL:-600}"
here="$(cd "$(dirname "$0")" && pwd)"
ip="$(cat "$STATE_DIR/ip")"
ssh_opts=(-i "$STATE_DIR/key.pem" -o UserKnownHostsFile="$STATE_DIR/known_hosts" -o StrictHostKeyChecking=accept-new
  -o ConnectTimeout=15 -o ServerAliveInterval=30)
mkdir -p "$dest"
pull() { rsync -az -e "ssh ${ssh_opts[*]}" "ubuntu@$ip:bench/overhead/prod/out/" "$dest/"; }
while true; do
  pull && echo "[$(date +%T)] copied: $(cat "$dest"/*"$TAG"*.duration.jsonl 2>/dev/null | wc -l | tr -d ' ') rows"
  if [ -f "$dest/run$TAG.done" ]; then
    pull
    echo "[$(date +%T)] run finished; tearing the server down"
    STATE_DIR="$STATE_DIR" "$here/teardown.sh"
    exit 0
  fi
  sleep "$interval"
done
