"""stdio MCP server exposing the service-logs API to SAM, and the same two tools
as native Deep Agents tools (native_tools), from one spec so name, description
and input schema are identical on both sides.

  .venv/bin/python overflow/mcp_server.py
"""

import inspect
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from overflow import api  # noqa: E402

LOGS_DESCRIPTION = ("Every log entry one service wrote in one hour, oldest first, as JSON. Each entry has ts, level, "
                    "host, request_id, route, status, latency_ms and msg.")
SPECS = [
    (api.get_service_logs, LOGS_DESCRIPTION,
     {"type": "object", "properties": {
         "service": {"type": "string", "description": "Service name.", "enum": api.SERVICES},
         "hour": {"type": "string", "description": "The hour as YYYY-MM-DDTHH (UTC), e.g. 2026-11-03T14."}},
      "required": ["service", "hour"]}),
    (api.list_services, "The services whose logs get_service_logs can return.", {"type": "object", "properties": {}}),
]


def native_tools():
    from langchain_core.tools import StructuredTool

    return [StructuredTool.from_function(func=fn, name=fn.__name__, description=desc, args_schema=schema,
                                         infer_schema=False) for fn, desc, schema in SPECS]


def build():
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("service-logs")
    for fn, desc, schema in SPECS:
        server.add_tool(fn, name=fn.__name__, description=desc, structured_output=False)
        server._tool_manager.get_tool(fn.__name__).parameters = schema
        assert inspect.signature(fn).parameters.keys() == schema["properties"].keys()
    return server


if __name__ == "__main__":
    build().run("stdio")
