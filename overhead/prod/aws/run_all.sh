#!/bin/bash
# Runs on the benchmark server: all five frameworks one after another on the same machine, same
# levels and repetitions, a fresh database and application container for every run. Agent Mesh is
# the release binary in overhead/prod/sam-image/sam (see sam.sha); Deep Agents streams like the rest.
#
#   TAG=-aws-2588 bash overhead/prod/aws/run_all.sh
set -u
tag="${TAG:?result tag, e.g. -aws-2588}"
levels="${LEVELS:-1,10,50,100,200,300,400,600}"
cd ~/bench/overhead/prod
docker compose -p ovh pull -q solace pg-sam pg-da pg-adk redis-maf s3-strands mock driver cgmon
docker compose -p ovh build -q sam da adk maf strands
cd ~/bench
run() {
  python3 -m overhead.prod.run --frameworks "$1" ${2:+$2} --levels "$levels" --reps 3 --duration 60 --tag="$tag" \
    > "overhead/prod/out/run$tag-$1.log" 2>&1
}
run sam,da --da-stream
run adk,maf
run strands
touch "overhead/prod/out/run$tag.done"
