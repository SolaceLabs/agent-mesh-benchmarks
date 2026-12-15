#!/bin/bash
# Runs on the benchmark server: Deep Agents built from two package sets, alternated on one machine,
# all levels, three repetitions each. "old" is what the published runs' era installed
# (locks/requirements-da-2026-11-10.txt), "new" what release 2.588.1's run installed
# (locks/requirements-da.txt). Only the requirements file differs, so the difference between the two
# is the dependencies'.
#
#   TAG=-aws-da-packages bash overhead/prod/aws/run_da_packages.sh
set -u
tag="${TAG:?result tag, e.g. -aws-da-packages}"
levels="${LEVELS:-1,10,50,100,200,300,400,600}"
cd ~/bench/overhead/prod
docker compose -p ovh pull -q pg-da mock driver cgmon
for v in old new; do
  ctx=$(mktemp -d)
  mkdir -p "$ctx/locks"
  cp Dockerfile.da da_server.py "$ctx/"
  if [ "$v" = old ]; then cp locks/requirements-da-2026-11-10.txt "$ctx/locks/requirements-da.txt"; else cp locks/requirements-da.txt "$ctx/locks/requirements-da.txt"; fi
  docker build -q -t "ovh-da-$v" -f "$ctx/Dockerfile.da" "$ctx" >/dev/null
done
cd ~/bench
for rep in 1 2 3; do
  for v in old new; do
    docker tag "ovh-da-$v" ovh-da
    docker compose -f overhead/prod/compose.yaml -p ovh rm -sf da >/dev/null 2>&1
    python3 -m overhead.prod.run --frameworks da --da-stream --levels "$levels" --reps 1 --duration 60 \
      --tag="$tag-$v" >> "overhead/prod/out/run$tag.log" 2>&1
  done
done
touch "overhead/prod/out/run$tag.done"
