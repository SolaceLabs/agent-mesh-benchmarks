"""stdio MCP server exposing the orders API to SAM.

  .venv/bin/python -m apisession.mcp_server
"""

import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mcp.server.mcpserver import MCPServer  # noqa: E402

from apisession import api  # noqa: E402

server = MCPServer("orders-api")
server.tool(structured_output=False)(api.list_orders)
server.tool(structured_output=False)(api.customer_orders)

if __name__ == "__main__":
    server.run("stdio")
