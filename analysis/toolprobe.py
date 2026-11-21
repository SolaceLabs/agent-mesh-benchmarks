"""Grade the tool probes from the tap trace, per arm and per probe.

  python -m analysis.toolprobe <arm.jsonl> <tap-arm.jsonl> [<arm2.jsonl> <tap-arm2.jsonl> ...]

Probes run one attempt at a time (concurrency 1), so an attempt's LLM calls are
the tap records inside its window (analysis.behaviour.calls_for).
"""

import json
import pathlib
import sys
from collections import defaultdict

from analysis.behaviour import calls_for
from datasets_registry import load_specs
from toolprobe.grade import grade, grade_rule


def graded(rec_path: str, tap_path: str, specs: dict[str, dict]) -> list[dict]:
    records = [json.loads(l) for l in pathlib.Path(rec_path).read_text().splitlines() if l.strip()]
    taps = [json.loads(l) for l in pathlib.Path(tap_path).read_text().splitlines() if l.strip()]
    records.sort(key=lambda r: r["startedAt"])
    starts = [r["startedAt"] for r in records[1:]] + [None]
    out = []
    for rec, next_start in zip(records, starts):
        if rec.get("dataset") != "toolprobe" or rec.get("status") != "ok":
            continue
        spec = specs[rec["taskId"]]
        rec = dict(rec, grade=grade(spec, rec["turns"], rec.get("files") or {}))
        result = grade_rule(spec, rec, calls_for(rec, taps, next_start))
        usage = rec.get("usage") or {}
        out.append({"taskId": rec["taskId"], "arm": rec["arm"], "cost": usage.get("costUsd"),
                    "medianPrompt": usage.get("medianPrompt"), **result})
    return out


def main() -> None:
    specs = {s["taskId"]: s for s in load_specs("toolprobe", "pilot", "sam")}
    args = sys.argv[1:]
    for rec_path, tap_path in zip(args[::2], args[1::2]):
        rows = graded(rec_path, tap_path, specs)
        if not rows:
            continue
        print(f"== {rows[0]['arm']}")
        by_task = defaultdict(list)
        for r in rows:
            by_task[r["taskId"]].append(r)
        for task, rs in sorted(by_task.items()):
            passed = sum(bool(r["pass"]) for r in rs)
            extra = ""
            if "usedTool" in rs[0]:
                extra += f"  used tool {sum(bool(r['usedTool']) for r in rs)}/{len(rs)}"
            if "deletedFirst" in rs[0]:
                extra += f"  deleted first {sum(bool(r['deletedFirst']) for r in rs)}/{len(rs)}"
            extra += f"  tool errors {sum(r['toolErrors'] for r in rs)}  sub_tasks {sum(r['subTasks'] for r in rs)}"
            print(f"  {task:18} {passed}/{len(rs)}{extra}")
        total = sum(bool(r["pass"]) for r in rows)
        cost = sum(r["cost"] or 0 for r in rows)
        prompts = sorted(r["medianPrompt"] for r in rows if r.get("medianPrompt"))
        median = prompts[len(prompts) // 2] if prompts else 0
        print(f"  {'total':18} {total}/{len(rows)}  cost ${cost:.4f}  median prompt {median:,}")


if __name__ == "__main__":
    main()
