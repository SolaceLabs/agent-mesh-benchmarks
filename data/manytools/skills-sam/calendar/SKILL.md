---
name: calendar
description: "Calendar: meetings, free time, meeting rooms and attendees"
tools:
  - tool_type: mcp
    connection_params:
      type: stdio
      command: "${BENCH_MCP_PYTHON}"
      args: ["${BENCH_ROOT}/manytools/mcp_server.py", "calendar"]
---

# calendar

Use this skill for meetings, free time, meeting rooms and attendees.

Tools: calendar_list_events, calendar_get_event, calendar_find_free_slots, calendar_create_event, calendar_list_rooms, calendar_get_room, calendar_cancel_event, calendar_list_attendees, calendar_search_events.
