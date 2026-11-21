"""Print every failed attempt's expectation and reply, to tell a real miss from a grader artifact.

  python -m manytools.failures <arm.jsonl> [...]
"""

import json
import pathlib
import sys

from datasets_registry import load_specs
from manytools.grade import grade


def main() -> None:
    specs = {s["taskId"]: s for s in load_specs("manytools", "all", "sam")}
    for path in sys.argv[1:]:
        for line in pathlib.Path(path).read_text().splitlines():
            r = json.loads(line)
            s = specs[r["taskId"]]
            if not grade(s, r["turns"], {})["pass"]:
                reply = (r["turns"][-1]["text"] if r["turns"] else "").replace("\n", " | ")
                print(f"== {r['arm']} {r['taskId']} r{r['repeat']} want {s['expectStrings']} {s['expectNumbers']}")
                print("   ", reply[:320])


if __name__ == "__main__":
    main()
