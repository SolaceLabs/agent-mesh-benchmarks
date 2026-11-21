#!/bin/sh
# Overload study: does the event log's "events buffered" mark hit an existing task-logger row?
# After each level, count gateway tasks rows and how many carry events_buffered = 1.
P=overhead/prod
for lvl in 200 400; do
  python3 -m overhead.prod.run --frameworks sam --levels $lvl --reps 1 --duration 60 --tag=-ovl-marks
  echo "marks $lvl: $(docker exec ovh-pg-sam-1 psql -U sam -d gateway -At -F ' ' -c 'select count(*), coalesce(sum(events_buffered),0) from tasks')"
done
echo ALLDONE
