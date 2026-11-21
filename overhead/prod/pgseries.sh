#!/bin/sh
# Agent Mesh Postgres activity (non-idle client backends grouped by wait event and statement) every
# second for SECONDS seconds, appended to FILE as "<unix time>\t<rows>" blocks.
#   sh overhead/prod/pgseries.sh FILE SECONDS
file=$1; end=$(( $(date +%s) + $2 ))
sql="select datname, coalesce(wait_event_type,'cpu'), coalesce(wait_event,'-'), left(regexp_replace(query,'\\s+',' ','g'),70), count(*) from pg_stat_activity where backend_type='client backend' and state <> 'idle' and pid <> pg_backend_pid() group by 1,2,3,4 order by 5 desc"
while [ "$(date +%s)" -lt "$end" ]; do
  echo "== $(date +%s.%N | cut -c1-14)" >> "$file"
  docker exec ovh-pg-sam-1 psql -U sam -d platform -At -F '|' -c "$sql" >> "$file" 2>/dev/null
  sleep 1
done
