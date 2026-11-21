#!/bin/bash
# Runs on the AWS instance: Agent Mesh as a pre-release build with the fix that shipped in 2.588.1 (6870032fd8, product
# defaults, no EVENT_WORKERS override) against Deep Agents streaming, interleaved, for the blog.
set -u
cd ~/bench/overhead/prod
cp ~/bins/sam-pr sam-image/sam
docker compose -p ovh pull -q solace pg-sam pg-da mock driver cgmon
docker compose -p ovh build -q sam da
unset EVENT_WORKERS
cd ~/bench && python3 -m overhead.prod.run --frameworks sam,da --da-stream \
  --levels 1,10,50,100,200,300,400,600 --reps 3 --duration 60 --tag=-aws-pr \
  > overhead/prod/out/run-aws-pr.log 2>&1
touch overhead/prod/out/aws-pr.done
