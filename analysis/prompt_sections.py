"""Break a saved request body into its system-prompt sections and tool definitions,
with sizes, to see where a fixed prompt's tokens go.

  python -m analysis.prompt_sections results/evals/claude-sonnet-5-5/tap-sam-lean.bodies/request-001.json
"""

import json
import re
import sys


def system_text(req: dict) -> str:
    system = req.get("system")
    if isinstance(system, list):
        return "".join(b.get("text") or "" for b in system if isinstance(b, dict))
    return system or ""


def main(path: str) -> None:
    req = json.loads(open(path).read())
    text = system_text(req)
    heads = [(m.start(), m.group(0).strip()) for m in re.finditer(r"(?m)^#{1,3} .+$", text)]
    print(f"system: {len(text):,} chars")
    for (start, head), nxt in zip(heads, heads[1:] + [(len(text), "")]):
        print(f"  {nxt[0] - start:7,}  {head[:90]}")
    tools = req.get("tools") or []
    total = sum(len(json.dumps(t)) for t in tools)
    print(f"tools: {len(tools)}, {total:,} chars")
    for t in sorted(tools, key=lambda t: -len(json.dumps(t))):
        print(f"  {len(json.dumps(t)):7,}  {t.get('name')}  (description {len(t.get('description') or ''):,})")


if __name__ == "__main__":
    main(sys.argv[1])
