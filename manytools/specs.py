"""Task specs for the many-tools family (datasets_registry dispatches here).

Sets: all (25 tasks), pilot (the first 8), or a comma list of task-type names.
"""

import json

from manytools.gen import OUT


def load(task_set: str, arm_family: str) -> list[dict]:
    tasks = [json.loads(l) for l in (OUT / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "manytools"
        t["files"] = []
    if task_set == "pilot":
        return tasks[:8]
    if task_set != "all":
        wanted = set(task_set.split(","))
        return [t for t in tasks if t["type"] in wanted]
    return tasks
