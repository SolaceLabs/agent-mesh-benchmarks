---
name: hr
description: "HR: employees, managers, departments, offices, holidays and paid time off"
tools:
  - tool_type: mcp
    connection_params:
      type: stdio
      command: "${BENCH_MCP_PYTHON}"
      args: ["${BENCH_ROOT}/manytools/mcp_server.py", "hr"]
---

# hr

Use this skill for employees, managers, departments, offices, holidays and paid time off.

Tools: hr_search_employees, hr_get_employee, hr_find_employee_by_email, hr_get_manager, hr_list_direct_reports, hr_list_department, hr_get_pto_balance, hr_submit_pto_request, hr_get_office, hr_list_holidays.
