---
name: tickets
description: "Support tickets: search, create, assign, comment, status and SLA"
tools:
  - tool_type: mcp
    connection_params:
      type: stdio
      command: "${BENCH_MCP_PYTHON}"
      args: ["${BENCH_ROOT}/manytools/mcp_server.py", "tickets"]
---

# tickets

Use this skill for search, create, assign, comment, status and SLA.

Tools: tickets_search, tickets_get, tickets_list_for_customer, tickets_list_comments, tickets_create, tickets_assign, tickets_add_comment, tickets_update_status, tickets_get_sla, tickets_list_for_assignee.
