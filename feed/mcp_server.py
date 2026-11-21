"""stdio MCP server exposing the event store to SAM.

  .venv/bin/python feed/mcp_server.py
"""

import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mcp.server.mcpserver import MCPServer  # noqa: E402

from feed import api  # noqa: E402

server = MCPServer("event-store")
server.tool(structured_output=False)(api.list_events)

if __name__ == "__main__":
    server.run("stdio")
