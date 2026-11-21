"""Independent recompute of the framework cost ratios from the raw tap logs.

  python -m analysis.fw_recompute <spec.json>

Takes no usage number from the runners: each attempt's cost is the provider usage on the tap
lines that belong to it, priced per request with common.pricing. Records only say which
attempts count (the same ones analysis.fw_compare counts: the spec's dataset, warm-ups and
infra-error attempts excluded) and how to find their lines: ADK/MAF attempts by their
x-bench-tag (plus ":sum" for a compaction summariser), Agent Mesh and Deep Agents attempts by
their time windows [startedAt, startedAt + seconds + 1] (each line once, mean over the attempts). Prints mean $/run and the ratio to
Agent Mesh, to set beside analysis.fw_compare.
"""

import collections
import json
import pathlib
import statistics
import sys

from common import pricing, records


def _call(t: dict) -> pricing.CallUsage:
    u = t.get("usage") or {}
    return pricing.CallUsage(uncached=u.get("input_tokens") or 0, cache_read=u.get("cache_read_input_tokens") or 0,
                             cache_write=u.get("cache_creation_input_tokens") or 0, output=u.get("output_tokens") or 0)


def tap_costs(records_path: pathlib.Path, dataset: str | None) -> list[float]:
    recs = [r for r in records.load(records_path) if dataset is None or r.get("dataset") == dataset]
    if not recs:
        return []
    arm, model = recs[0]["arm"], recs[0]["model"]
    lines = [json.loads(x) for x in (records_path.parent / f"tap-{arm}.jsonl").read_text().splitlines()]
    lines = [t for t in lines if t.get("status") == 200]
    if arm.startswith(("adk-", "maf-")):
        by_tag = collections.defaultdict(list)
        for t in lines:
            by_tag[(t.get("tag") or "").removesuffix(":sum")].append(t)
        return [sum(pricing.call_cost(model, _call(t)) for t in by_tag[r["extra"]["tapTag"]]) for r in recs]
    # Untagged arms ran attempts concurrently, so windows overlap: price each line once if it falls
    # in any counted attempt's window, and spread the total evenly (only the mean is used).
    windows = [(r["startedAt"], r["startedAt"] + r["seconds"] + 1) for r in recs]
    total = sum(pricing.call_cost(model, _call(t)) for t in lines if any(a <= t["ts"] <= b for a, b in windows))
    return [total / len(recs)] * len(recs)


def main() -> None:
    for group in json.loads(pathlib.Path(sys.argv[1]).read_text()):
        ds = group.get("dataset")
        base = tap_costs(pathlib.Path(group["sam"]), ds)
        b = statistics.fmean(base)
        print(f"{group['family']} {group['model']}: agent mesh ${b:.3f}/run (n={len(base)})")
        for path in group["arms"]:
            costs = tap_costs(pathlib.Path(path), ds)
            if not costs:
                print(f"  {pathlib.Path(path).stem}: no valid runs")
                continue
            print(f"  {pathlib.Path(path).stem}: ${statistics.fmean(costs):.3f}/run (n={len(costs)}) "
                  f"ratio {statistics.fmean(costs) / b:.2f}x")


if __name__ == "__main__":
    main()
