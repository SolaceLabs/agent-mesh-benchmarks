"""The event-store API every agent arm queries: SAM through the stdio MCP server
(mcp_server.py), Deep Agents through a native tool wrapping the same function, so
both get byte-identical results. An hour of events is ~15-30 KB of JSON.
"""

import functools
import json
import pathlib

EVENTS = pathlib.Path(__file__).resolve().parents[1] / "data" / "feed" / "events.jsonl"


@functools.cache
def _events() -> tuple[dict, ...]:
    return tuple(json.loads(line) for line in EVENTS.read_text().splitlines() if line.strip())


def list_events(start: str, end: str, type: str = "", customer_id: str = "", order_id: str = "",
                sku: str = "") -> str:
    """Events from the operations event store with start <= ts < end (UTC, ISO 8601, e.g.
    2026-10-12T07:00:00Z), oldest first, optionally only one event type (order_placed,
    payment_succeeded, payment_failed, shipment_delayed, shipment_delivered,
    refund_requested, complaint_filed, inventory_low), customer_id, order_id or sku.
    Returns every matching event as JSON."""
    rows = [e for e in _events() if start <= e["ts"] < end
            and (not type or e["type"] == type) and (not customer_id or e.get("customer_id") == customer_id)
            and (not order_id or e.get("order_id") == order_id) and (not sku or e.get("sku") == sku)]
    query = {k: v for k, v in {"start": start, "end": end, "type": type, "customer_id": customer_id,
                                "order_id": order_id, "sku": sku}.items() if v}
    return json.dumps({"query": query, "count": len(rows), "events": rows})
