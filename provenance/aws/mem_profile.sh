#!/bin/bash
# Memory attribution: Agent Mesh on main and on a pre-release build with the fix that shipped in 2.588.1, at 200 users (both
# below saturation) and 600 users (past it), one run each, with heap profiles, Go MemStats and
# the container's memory.stat taken mid-window.
set -u
cd ~/bench/overhead/prod
docker compose -p ovh pull -q solace pg-sam mock driver cgmon
for build in main pr; do
  cp ~/bins/sam-$build sam-image/sam
  docker compose -p ovh build -q sam
  docker compose -p ovh rm -sf sam >/dev/null 2>&1
  (cd ~/bench && python3 -m overhead.prod.run --frameworks sam --levels 200,600 --reps 1 \
     --duration 60 --profile --tag=-mem-$build) > out/run-mem-$build.log 2>&1
done
touch out/mem.done
