"""Task specs for the fan-out family, read from data/fanout/tasks.jsonl (python -m fanout.gen).

A task set is `<regimes>[:<k>][@<instances>]`: regimes is `all` or a `+`-joined list of lookup,
notes, deep, chain; k is `k4`, `k8` or a `+`-joined list; instances is `i1`..`i6` or a `+`-joined
list. Examples: `all` (42 tasks), `all@i1` (the pilot, one per cell), `notes:k4`, `lookup+notes:k8@i1+i2`.
"""

import json
import pathlib
import re

TASKS = pathlib.Path(__file__).resolve().parents[1] / "data" / "fanout" / "tasks.jsonl"
REGIMES = ("lookup", "notes", "deep", "chain")


def parse(task_set: str) -> tuple[set[str], set[str] | None, set[str] | None]:
    head, _, instances = task_set.partition("@")
    regimes, _, ks = head.partition(":")
    wanted = set(REGIMES) if regimes == "all" else set(regimes.split("+"))
    k_filter = set(ks.split("+")) if ks else None
    i_filter = set(instances.split("+")) if instances else None
    ok = (wanted <= set(REGIMES)
          and all(re.fullmatch(r"k\d+", k) for k in k_filter or ())
          and all(re.fullmatch(r"i\d+", i) for i in i_filter or ()))
    if not ok or (":" in head and not ks) or ("@" in task_set and not instances):
        raise ValueError(f"bad fan-out task set {task_set!r}: expected <all|{'+'.join(REGIMES)}>[:k4+k8][@i1+i2]")
    return wanted, k_filter, i_filter


def load(task_set: str) -> list[dict]:
    wanted, ks, instances = parse(task_set)
    tasks = [json.loads(l) for l in TASKS.read_text().splitlines() if l.strip()]
    tasks = [t for t in tasks if t["regime"] in wanted and (ks is None or f"k{t['k']}" in ks)
             and (instances is None or f"i{t['instance']}" in instances)]
    if not tasks:
        raise ValueError(f"fan-out task set {task_set!r} selects no tasks")
    for t in tasks:
        t["dataset"] = "fanout"
        t["files"] = []
    return tasks
