"""Task spec for the overflow family (datasets_registry dispatches here).

Sets: all (the whole session) or firstN (its first N turns, e.g. first25).
"""

import json

from overflow.gen import OUT


def load(task_set: str, arm_family: str) -> list[dict]:
    tasks = [json.loads(l) for l in (OUT / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "overflow"
        t["files"] = []
        if task_set.startswith("first"):
            n = int(task_set[len("first"):])
            t["turns"], t["turnSpecs"] = t["turns"][:n], t["turnSpecs"][:n]
    return tasks
