#!/bin/bash
# Runs on the AWS instance after run_adkmaf.sh: AWS Strands Agents on the same server, same
# levels and repetitions, so all five frameworks come from one machine.
set -u
cd ~/bench/overhead/prod
until [ -f out/aws-pr-adkmaf.done ]; do sleep 30; done
docker compose -p ovh pull -q s3-strands
docker compose -p ovh build -q strands
cd ~/bench && python3 -m overhead.prod.run --frameworks strands \
  --levels 1,10,50,100,200,300,400,600 --reps 3 --duration 60 --tag=-aws-pr \
  > overhead/prod/out/run-aws-pr-strands.log 2>&1
touch overhead/prod/out/aws-pr-strands.done
