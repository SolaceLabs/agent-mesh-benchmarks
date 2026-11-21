"""One JSON line per attempt, the same shape for both arms.

Required fields: arm, model, dataset, taskId, repeat, status ("ok" | "error" |
"timeout" | "cap"), answer, responseText, seconds, usage (pricing.summarize),
toolCalls, toolCallsByName, observedModel. Arm-specific detail goes under "extra".
A runner is resumable: it skips (taskId, repeat) pairs already present.
"""

import json
import pathlib
import threading

_LOCK = threading.Lock()


def done_keys(path: pathlib.Path) -> set[tuple[str, int]]:
    if not path.exists():
        return set()
    keys = set()
    for line in path.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            keys.add((str(r["taskId"]), int(r["repeat"])))
    return keys


def append(path: pathlib.Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, path.open("a") as f:
        f.write(json.dumps(record, default=str) + "\n")


def load(path: pathlib.Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
