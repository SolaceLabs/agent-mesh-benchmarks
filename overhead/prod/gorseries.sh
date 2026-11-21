#!/bin/sh
# Goroutine dumps of the running Agent Mesh container every 2 s, for SECONDS seconds, into DIR.
#   sh overhead/prod/gorseries.sh DIR SECONDS
dir=$1; end=$(( $(date +%s) + $2 ))
mkdir -p "$dir"
while [ "$(date +%s)" -lt "$end" ]; do
  t=$(date +%s.%N | cut -c1-14)
  docker exec ovh-sam-1 curl -s -m 5 "http://localhost:6060/debug/pprof/goroutine?debug=1" > "$dir/gor-$t.txt" 2>/dev/null
  sleep 2
done
