"""stdio MCP server for one many-tools domain (or all of them).

  .venv/bin/python manytools/mcp_server.py crm       # one domain's tools
  .venv/bin/python manytools/mcp_server.py all       # all 80

Each tool advertises the exact name, description and JSON schema from
manytools.world.TOOLS (the same the Deep Agents arm binds) and answers through
world.call, so both arms get byte-identical results and error texts.
"""

import inspect
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mcp.server.mcpserver import MCPServer  # noqa: E402

from manytools import world as W  # noqa: E402


def handler(spec: W.ToolSpec):
    def run(**kwargs) -> str:
        return W.call(spec.name, {k: v for k, v in kwargs.items() if v is not None})

    params = [p.replace(default=None) if p.default is not inspect.Parameter.empty else p
              for p in inspect.signature(spec.fn).parameters.values()]
    run.__signature__ = inspect.Signature(params, return_annotation=str)
    run.__annotations__ = {**{k: v for k, v in spec.fn.__annotations__.items() if k != "return"}, "return": str}
    run.__name__ = spec.name
    return run


def build(domain: str) -> MCPServer:
    server = MCPServer(f"acme-{domain}")
    for spec in W.TOOLS:
        if domain in ("all", spec.domain):
            server.add_tool(handler(spec), name=spec.name, description=spec.description, structured_output=False)
            server._tool_manager.get_tool(spec.name).parameters = spec.schema
    return server


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "all").run("stdio")
