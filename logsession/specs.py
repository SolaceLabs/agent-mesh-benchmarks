"""Task specs for the log-investigation family (both arms get identical turn text:
SAM reaches the log service over stdio MCP, Deep Agents through native tools)."""

import json
import pathlib

TASKS = pathlib.Path(__file__).resolve().parents[1] / "data" / "logsession" / "tasks.jsonl"


def load(task_set: str, arm_family: str) -> list[dict]:
    tasks = [json.loads(l) for l in TASKS.read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "logsession"
        t["files"] = []
        if task_set.startswith("first"):
            n = int(task_set[len("first"):])
            t["turns"], t["turnSpecs"] = t["turns"][:n], t["turnSpecs"][:n]
    return tasks
