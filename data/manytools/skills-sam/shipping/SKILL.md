---
name: shipping
description: "Shipping: shipments, parcel tracking, carriers, rates, returns and deliveries"
tools:
  - tool_type: mcp
    connection_params:
      type: stdio
      command: "${BENCH_MCP_PYTHON}"
      args: ["${BENCH_ROOT}/manytools/mcp_server.py", "shipping"]
---

# shipping

Use this skill for shipments, parcel tracking, carriers, rates, returns and deliveries.

Tools: shipping_get_shipment, shipping_find_shipments_for_order, shipping_list_shipments, shipping_track, shipping_get_carrier, shipping_quote_rate, shipping_create_return_label, shipping_reschedule_delivery, shipping_list_delayed_shipments, shipping_get_delivery_proof.
