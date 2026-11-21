"""Framework comparison against Agent Mesh: cost ratio and accuracy per family, model and arm.

  python -m analysis.fw_compare <spec.json> [--json out.json]

spec.json is a list of {"family", "model", "dataset"?, "sam": <records.jsonl>, "arms": [<records.jsonl>, ...]};
"dataset" keeps only that dataset's records (baseline files that mix families).
Every record counts (errors and cap hits stay in the denominator). An arm's cost per run is the
usage its records carry, plus, for the ADK and MAF arms, any calls the tap saw under the
attempt's ":sum" tag (a compaction summariser the framework does not report). The ratio is
mean arm cost / mean Agent Mesh cost per run, with a 95% bootstrap interval resampling the
runs of both sides independently (10,000 draws, fixed seed).
"""

import argparse
import json
import pathlib
import random
import statistics

from analysis.fw_tap_check import by_tag, tap_calls
from common import pricing, records

DRAWS = 10_000
SEED = 1110


def run_costs(path: pathlib.Path, dataset: str | None = None) -> tuple[list[float], list[bool], dict]:
    recs = [r for r in records.load(path) if dataset is None or r.get("dataset") == dataset]
    arm = recs[0]["arm"] if recs else path.stem
    tap = path.parent / f"tap-{arm}.jsonl"
    tags = by_tag(tap) if tap.exists() and arm.startswith(("adk-", "maf-")) else {}
    costs, passes = [], []
    summariser_usd = 0.0
    for r in recs:
        c = r["usage"]["costUsd"] or 0.0
        if tags:
            extra = pricing.summarize(r["model"], tap_calls(tags.get(r["extra"]["tapTag"] + ":sum", [])))
            c += extra["costUsd"] or 0.0
            summariser_usd += extra["costUsd"] or 0.0
        costs.append(c)
        passes.append(bool((r.get("grade") or {}).get("pass")))
    status = {s: sum(r["status"] == s for r in recs) for s in ("ok", "cap", "error")}
    return costs, passes, {"arm": arm, "runs": len(recs), "summariserUsd": round(summariser_usd, 4), **status}


def ratio_ci(arm: list[float], base: list[float]) -> tuple[float, float, float]:
    point = statistics.fmean(arm) / statistics.fmean(base)
    rng = random.Random(SEED)
    draws = sorted(statistics.fmean(rng.choices(arm, k=len(arm))) / statistics.fmean(rng.choices(base, k=len(base)))
                   for _ in range(DRAWS))
    return point, draws[int(0.025 * DRAWS)], draws[int(0.975 * DRAWS) - 1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--json")
    args = ap.parse_args()
    rows = []
    for group in json.loads(pathlib.Path(args.spec).read_text()):
        base, base_pass, base_meta = run_costs(pathlib.Path(group["sam"]), group.get("dataset"))
        rows.append({"family": group["family"], "model": group["model"], **base_meta,
                     "meanUsd": statistics.fmean(base), "accuracy": statistics.fmean(base_pass), "ratio": 1.0})
        for path in group["arms"]:
            costs, passes, meta = run_costs(pathlib.Path(path), group.get("dataset"))
            if not costs:
                rows.append({"family": group["family"], "model": group["model"], **meta, "empty": True})
                continue
            point, lo, hi = ratio_ci(costs, base)
            rows.append({"family": group["family"], "model": group["model"], **meta,
                         "meanUsd": statistics.fmean(costs), "accuracy": statistics.fmean(passes),
                         "ratio": point, "ratioLo": lo, "ratioHi": hi})
    print("| Family | Model | Arm | Runs | ok/cap/error | Mean $/run | Cost vs Agent Mesh (95% CI) | Accuracy |")
    print("|---|---|---|---:|---|---:|---|---:|")
    for r in rows:
        if r.get("empty"):
            print(f"| {r['family']} | {r['model']} | {r['arm']} | 0 | - | - | no valid runs | - |")
            continue
        ci = "1.00 (baseline)" if "ratioLo" not in r else f"{r['ratio']:.2f}x ({r['ratioLo']:.2f}-{r['ratioHi']:.2f})"
        print(f"| {r['family']} | {r['model']} | {r['arm']} | {r['runs']} | {r['ok']}/{r['cap']}/{r['error']} "
              f"| {r['meanUsd']:.3f} | {ci} | {r['accuracy']:.0%} |")
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
