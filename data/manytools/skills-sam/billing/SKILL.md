---
name: billing
description: "Billing: invoices, payments, balances, subscriptions, credits and tax rates"
tools:
  - tool_type: mcp
    connection_params:
      type: stdio
      command: "${BENCH_MCP_PYTHON}"
      args: ["${BENCH_ROOT}/manytools/mcp_server.py", "billing"]
---

# billing

Use this skill for invoices, payments, balances, subscriptions, credits and tax rates.

Tools: billing_list_invoices, billing_get_invoice, billing_get_invoice_for_order, billing_list_payments, billing_get_account_balance, billing_get_subscription, billing_issue_credit, billing_send_invoice_reminder, billing_list_overdue_invoices, billing_get_tax_rate.
