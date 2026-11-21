"""Break a captured request body into what fills the prompt prefix.

  python -m analysis.prompt_composition <request.json>

Reports system-prompt size by markdown section, and each tool definition's size,
in bytes (divide by ~4 for tokens). This is where a framework's fixed per-request
floor comes from.
"""

import json
import re
import sys


def main() -> None:
    req = json.load(open(sys.argv[1]))
    system = req.get("system") or ""
    text = system if isinstance(system, str) else "".join(b.get("text", "") for b in system)
    print(f"system prompt: {len(text)} bytes")
    sections = re.split(r"(?m)^(#{1,3} .+)$", text)
    rows = [("(preamble)", sections[0])] + list(zip(sections[1::2], sections[2::2]))
    for title, body in sorted(rows, key=lambda r: -len(r[1]))[:15]:
        print(f"  {len(body):>7}  {title.strip()[:80]}")
    tools = req.get("tools") or []
    sizes = sorted(((len(json.dumps(t)), t.get("name")) for t in tools), reverse=True)
    print(f"tools: {len(tools)}, {sum(s for s, _ in sizes)} bytes")
    for s, name in sizes:
        print(f"  {s:>7}  {name}")
    msgs = req.get("messages") or []
    print(f"messages: {len(msgs)}, {len(json.dumps(msgs))} bytes")


if __name__ == "__main__":
    main()
