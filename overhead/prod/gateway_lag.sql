-- Gateway processing lag: when the gateway appended an event (created_at, ms) minus the
-- agent's own timestamp inside the event (status.timestamp, set when the agent published it).
with ev as (
  select task_id, event_sequence, event_type, created_at,
         (event_data::jsonb #>> '{result,status,timestamp}') as agent_ts
  from sse_event_buffer
  where created_at > (select max(created_at) from sse_event_buffer) - 40000
), lag as (
  select event_sequence, event_type,
         created_at - (extract(epoch from agent_ts::timestamptz) * 1000) as lag_ms
  from ev where agent_ts is not null
)
select case when event_sequence = 1 then 'first' when event_type = 'final_response' then 'final' else 'other' end as kind,
       count(*),
       round(percentile_cont(0.5) within group (order by lag_ms)::numeric, 0) as p50_ms,
       round(percentile_cont(0.95) within group (order by lag_ms)::numeric, 0) as p95_ms
from lag group by 1 order by 1;
