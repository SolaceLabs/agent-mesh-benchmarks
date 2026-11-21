"""stdio MCP server exposing the log service (logsession/api.py) to SAM.

  .venv/bin/python logsession/mcp_server.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mcp.server.mcpserver import MCPServer  # noqa: E402

from logsession import api  # noqa: E402

server = MCPServer("log-service")
for fn in api.TOOLS:
    server.tool(structured_output=False)(fn)

if __name__ == "__main__":
    server.run("stdio")
