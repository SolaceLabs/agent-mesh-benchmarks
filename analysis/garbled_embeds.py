"""Count SAM replies where a garbled embed opener reached the user: one stray
character between the opener and a builtin embed type («žstatus_update:…»).

  python -m analysis.garbled_embeds results/multi/claude-sonnet-5-5/sam-mesh.jsonl ...
"""

import json
import pathlib
import re
import sys

BUILTINS = "status_update|math|datetime|uuid|artifact_meta|artifact_content|artifact_return|result"
GARBLED = re.compile(rf"«(?:«{{0,2}})[^\s«»:]({BUILTINS})\b")


def scan(paths: list[str]) -> dict:
    replies, hits, examples = 0, 0, []
    for p in paths:
        for line in pathlib.Path(p).read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            for t in r.get("turns") or []:
                replies += 1
                m = GARBLED.search(t.get("text") or "")
                if m:
                    hits += 1
                    examples.append(f"{r['taskId']} r{r.get('repeat')}: {m.group(0)}")
    return {"replies": replies, "garbled": hits, "rate": round(hits / replies, 4) if replies else None,
            "examples": examples[:10]}


if __name__ == "__main__":
    print(json.dumps(scan(sys.argv[1:]), indent=1))
