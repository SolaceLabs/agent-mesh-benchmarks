#!/bin/sh
# Overload study follow-ups: 16 event workers, and 32 workers with task logging off.
set -x
EVENT_WORKERS=16 python3 -m overhead.prod.run --frameworks sam --levels 400 --reps 1 --duration 60 --tag=-ovl-ew16
EVENT_WORKERS=32 TASK_LOGGING=false python3 -m overhead.prod.run --frameworks sam --levels 400,600 --reps 1 --duration 60 --tag=-ovl-ew32-nolog
echo ALLDONE
