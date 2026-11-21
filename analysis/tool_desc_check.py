"""For each dumped request body, how long one tool's description is and whether a
marker string is in the system prompt: a quick check that a tool's STR init
(description, instructions) had landed when the request went out.

  python -m analysis.tool_desc_check <bodies dir> [tool] [marker]
"""

import json
import pathlib
import sys


def main(bodies: str, tool: str = "execute_python_code", marker: str = "read an Excel workbook") -> None:
    for path in sorted(pathlib.Path(bodies).glob("request-*.json")):
        req = json.loads(path.read_text())
        defs = [t for t in req.get("tools") or [] if t.get("name") == tool]
        system = req.get("system")
        if isinstance(system, list):
            system = "".join(b.get("text") or "" for b in system if isinstance(b, dict))
        desc = len(defs[0].get("description") or "") if defs else None
        print(f"{path.name}: {tool} description {desc}, marker in system: {marker in (system or '')}")


if __name__ == "__main__":
    main(*sys.argv[1:])
