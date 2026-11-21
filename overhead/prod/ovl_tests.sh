#!/bin/sh
# Targeted overload tests on the AWS host (overload study, 2026-11-10): more gateway event
# workers, a same-session control, and task logging off. Run from the bench root.
set -x
P=overhead/prod
mkdir -p $P/out/ovl
sh $P/gorseries.sh $P/out/ovl/gor-tests 1500 &
sh $P/pgseries.sh $P/out/ovl/pg-tests.txt 1500 &
EVENT_WORKERS=32 python3 -m overhead.prod.run --frameworks sam --levels 300,400,600 --reps 1 --duration 60 --tag=-ovl-ew32 --profile
python3 -m overhead.prod.run --frameworks sam --levels 400 --reps 1 --duration 60 --tag=-ovl-ctl --profile
TASK_LOGGING=false python3 -m overhead.prod.run --frameworks sam --levels 400 --reps 1 --duration 60 --tag=-ovl-nolog --profile
echo ALLDONE
