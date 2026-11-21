"""The SQL the workflow and pipeline arms run over events.csv: rules R1-R6 for one
window, and the window's complaints for the judgment rule R7. Written for SQLite
(SAM's query_data_with_sql) and DuckDB-compatible; numeric columns are cast
because a CSV loader may keep them as text. {start} and {end} are filled by the
workflow template or the pipeline."""

RULES_SQL = (
    "SELECT e.event_id, CASE "
    "WHEN e.type = 'payment_failed' AND CAST(e.amount AS REAL) >= 1000 THEN 'R1' "
    "WHEN e.type = 'payment_failed' THEN 'R5' "
    "WHEN e.type = 'shipment_delayed' THEN 'R2' "
    "WHEN e.type = 'refund_requested' THEN 'R3' "
    "WHEN e.type = 'complaint_filed' THEN 'R4' "
    "ELSE 'R6' END AS rule "
    "FROM events e WHERE e.ts >= '{start}' AND e.ts < '{end}' AND ("
    "(e.type = 'payment_failed' AND CAST(e.amount AS REAL) >= 1000) "
    "OR (e.type = 'shipment_delayed' AND CAST(e.delay_hours AS REAL) >= 48 AND e.customer_tier = 'priority') "
    "OR (e.type = 'refund_requested' AND CAST(e.amount AS REAL) >= 500) "
    "OR (e.type = 'complaint_filed' AND (SELECT COUNT(*) FROM events c WHERE c.type = 'complaint_filed' "
    "AND c.customer_id = e.customer_id AND c.ts > strftime('%Y-%m-%dT%H:%M:%SZ', e.ts, '-7 days') "
    "AND c.ts <= e.ts) >= 3) "
    "OR (e.type = 'payment_failed' AND EXISTS (SELECT 1 FROM events p WHERE p.type = 'payment_failed' "
    "AND p.order_id = e.order_id AND p.ts < e.ts)) "
    "OR (e.type = 'inventory_low' AND CAST(e.stock AS REAL) <= 5 AND (SELECT COUNT(*) FROM events o "
    "WHERE o.type = 'order_placed' AND o.sku = e.sku AND o.ts > strftime('%Y-%m-%dT%H:%M:%SZ', e.ts, '-24 hours') "
    "AND o.ts <= e.ts) >= 3)"
    ") ORDER BY e.ts, e.event_id"
)

COMPLAINTS_SQL = ("SELECT event_id, text FROM events WHERE type = 'complaint_filed' AND ts >= '{start}' "
                  "AND ts < '{end}' ORDER BY ts, event_id")
