"""Grade the routing probes from the tap trace, per arm and per probe.

  python -m analysis.routeprobe <arm.jsonl> <tap-arm.jsonl> [<arm2.jsonl> <tap-arm2.jsonl> ...]

Probes run one attempt at a time (concurrency 1), so an attempt's LLM calls,
the orchestrator's and its peers', are the tap records in its window.
"""

import json
import pathlib
import sys
from collections import defaultdict

from analysis.behaviour import calls_for
from datasets_registry import load_specs
from routeprobe.grade import grade, grade_route


def main() -> None:
    specs = {s["taskId"]: s for s in load_specs("routeprobe", "pilot", "sam")}
    args = sys.argv[1:]
    for rec_path, tap_path in zip(args[::2], args[1::2]):
        records = [json.loads(l) for l in pathlib.Path(rec_path).read_text().splitlines() if l.strip()]
        taps = [json.loads(l) for l in pathlib.Path(tap_path).read_text().splitlines() if l.strip()]
        records.sort(key=lambda r: r["startedAt"])
        starts = [r["startedAt"] for r in records[1:]] + [None]
        by_task = defaultdict(list)
        cost = 0.0
        prompts = []
        for rec, next_start in zip(records, starts):
            if rec.get("dataset") != "routeprobe" or rec.get("status") != "ok":
                continue
            spec = specs[rec["taskId"]]
            rec = dict(rec, grade=grade(spec, rec["turns"], {}))
            by_task[rec["taskId"]].append(grade_route(spec, rec, calls_for(rec, taps, next_start)))
            cost += (rec.get("usage") or {}).get("costUsd") or 0
            prompts.append((rec.get("usage") or {}).get("medianPrompt") or 0)
        print(f"== {rec_path}")
        total = n = 0
        for task, rs in sorted(by_task.items()):
            passed = sum(r["pass"] for r in rs)
            total, n = total + passed, n + len(rs)
            wrong = sorted({p for r in rs for p in r["wrongPeers"]})
            missed = sorted({p for r in rs for p in r["missedPeers"]})
            print(f"  {task:12} {passed}/{len(rs)}  answer {sum(r['answer'] for r in rs)}/{len(rs)}"
                  f"  routed {sum(r['routed'] for r in rs)}/{len(rs)}"
                  + (f"  wrong {wrong}" if wrong else "") + (f"  missed {missed}" if missed else ""))
        prompts.sort()
        print(f"  {'total':12} {total}/{n}  cost ${cost:.4f}  median prompt {prompts[len(prompts) // 2] if prompts else 0:,}")


if __name__ == "__main__":
    main()
