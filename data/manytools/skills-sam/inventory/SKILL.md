---
name: inventory
description: "Inventory: products, stock levels, warehouses, suppliers and purchase orders"
tools:
  - tool_type: mcp
    connection_params:
      type: stdio
      command: "${BENCH_MCP_PYTHON}"
      args: ["${BENCH_ROOT}/manytools/mcp_server.py", "inventory"]
---

# inventory

Use this skill for products, stock levels, warehouses, suppliers and purchase orders.

Tools: inventory_get_product, inventory_search_products, inventory_get_stock, inventory_list_warehouses, inventory_get_warehouse, inventory_list_low_stock, inventory_get_supplier, inventory_list_products_by_supplier, inventory_reserve_stock, inventory_create_purchase_order.
