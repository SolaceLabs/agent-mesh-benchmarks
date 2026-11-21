#!/bin/bash
# Runs on the AWS instance after run_pr.sh: Google ADK and Microsoft Agent Framework on the
# same server as the Agent Mesh (pre-release build) and Deep Agents run, same levels and repetitions,
# so every framework in the blog comes from one machine.
set -u
cd ~/bench/overhead/prod
until [ -f out/aws-pr.done ]; do sleep 30; done
docker compose -p ovh pull -q pg-adk redis-maf
docker compose -p ovh build -q adk maf
cd ~/bench && python3 -m overhead.prod.run --frameworks adk,maf \
  --levels 1,10,50,100,200,300,400,600 --reps 3 --duration 60 --tag=-aws-pr \
  > overhead/prod/out/run-aws-pr-adkmaf.log 2>&1
touch overhead/prod/out/aws-pr-adkmaf.done
