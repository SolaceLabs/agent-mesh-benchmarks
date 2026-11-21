"""Compare arms from raw attempt records.

  python -m analysis.compare results/pilot/*.jsonl [--baseline sam-newmain] [--json out.json]

Every number is derived from the records alone, so an independent re-run of
this script over the same files must reproduce the published tables. Errors and
cap hits stay in the denominators (an attempt that never answered failed).
"""

import argparse
import collections
import json
import math
import pathlib
import random
import statistics

from common import records


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return float("nan")
    i = (len(xs) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def arm_summary(recs: list[dict]) -> dict:
    by_task = collections.defaultdict(list)
    for r in recs:
        by_task[r["taskId"]].append(bool(r["grade"].get("pass")))
    cost = [r["usage"]["costUsd"] for r in recs]
    passes = sum(bool(r["grade"].get("pass")) for r in recs)
    return {
        "attempts": len(recs),
        "tasks": len(by_task),
        "passAt1": round(passes / len(recs), 4) if recs else None,
        "passAllK": round(sum(all(v) for v in by_task.values()) / len(by_task), 4) if by_task else None,
        "costMedian": round(statistics.median(cost), 5) if cost else None,
        "costMean": round(statistics.mean(cost), 5) if cost else None,
        "costPerSolved": round(sum(cost) / passes, 5) if passes else None,
        "costTotal": round(sum(cost), 4),
        "uncachedInput": sum(r["usage"]["uncachedInput"] for r in recs),
        "cacheRead": sum(r["usage"]["cacheRead"] for r in recs),
        "cacheWrite": sum(r["usage"]["cacheWrite"] for r in recs),
        "output": sum(r["usage"]["output"] for r in recs),
        "outputMedian": statistics.median(r["usage"]["output"] for r in recs) if recs else None,
        "llmCallsMedian": statistics.median(r["usage"]["llmCalls"] for r in recs) if recs else None,
        "toolCallsMedian": statistics.median(r["toolCalls"] for r in recs) if recs else None,
        "peakPromptMedian": statistics.median(r["usage"]["peakPrompt"] for r in recs) if recs else None,
        "peakPromptMax": max((r["usage"]["peakPrompt"] for r in recs), default=0),
        "secondsMedian": round(statistics.median(r["seconds"] for r in recs), 1) if recs else None,
        "secondsP90": round(pct([r["seconds"] for r in recs], 0.9), 1) if recs else None,
        "errors": sum(r["status"] == "error" for r in recs),
        "caps": sum(r["status"] == "cap" for r in recs),
        "observedModels": sorted({m for r in recs for m in (r.get("observedModel") or [])}),
    }


def sign_test(a: dict[str, float], b: dict[str, float]) -> dict:
    """Two-sided exact sign test on per-task pass rates of two arms."""
    common = sorted(set(a) & set(b))
    wins = sum(a[t] > b[t] for t in common)
    losses = sum(a[t] < b[t] for t in common)
    n = wins + losses
    tail = sum(math.comb(n, i) for i in range(0, min(wins, losses) + 1)) / 2 ** n if n else 1.0
    return {"tasks": len(common), "aBetter": wins, "bBetter": losses, "ties": len(common) - n,
            "p": round(min(1.0, 2 * tail), 4)}


def bootstrap_cost_ratio(a: dict[str, float], b: dict[str, float], iters: int = 5000) -> dict:
    """Ratio of mean per-task cost, a over b, with a 95% bootstrap CI over tasks."""
    common = sorted(set(a) & set(b))
    if not common:
        return {}
    rng = random.Random(0)
    ratios = []
    for _ in range(iters):
        s = [rng.choice(common) for _ in common]
        ratios.append(sum(a[t] for t in s) / max(1e-12, sum(b[t] for t in s)))
    point = sum(a[t] for t in common) / max(1e-12, sum(b[t] for t in common))
    return {"ratio": round(point, 3), "ci95": [round(pct(ratios, 0.025), 3), round(pct(ratios, 0.975), 3)]}


def per_task(recs: list[dict], field) -> dict[str, float]:
    acc = collections.defaultdict(list)
    for r in recs:
        acc[r["taskId"]].append(field(r))
    return {t: statistics.mean(v) for t, v in acc.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--baseline", default="sam-newmain")
    ap.add_argument("--json")
    args = ap.parse_args()

    recs = [r for f in args.files for r in records.load(pathlib.Path(f))]
    groups = collections.defaultdict(list)
    for r in recs:
        groups[(r["dataset"], r["model"], r["arm"])].append(r)

    report = {"arms": {}, "headToHead": {}, "deliverablesBySize": {}}
    for (dataset, model, arm), rs in sorted(groups.items()):
        report["arms"][f"{dataset}|{model}|{arm}"] = arm_summary(rs)

    for (dataset, model, arm), rs in sorted(groups.items()):
        base = groups.get((dataset, model, args.baseline))
        if not base or arm == args.baseline:
            continue
        key = f"{dataset}|{model}|{args.baseline} vs {arm}"
        report["headToHead"][key] = {
            "accuracy": sign_test(per_task(base, lambda r: float(bool(r["grade"].get("pass")))),
                                  per_task(rs, lambda r: float(bool(r["grade"].get("pass"))))),
            "costRatio": bootstrap_cost_ratio(per_task(base, lambda r: r["usage"]["costUsd"]),
                                              per_task(rs, lambda r: r["usage"]["costUsd"])),
            "outputTokenRatio": bootstrap_cost_ratio(per_task(base, lambda r: r["usage"]["output"]),
                                                     per_task(rs, lambda r: r["usage"]["output"])),
        }

    for (dataset, model, arm), rs in sorted(groups.items()):
        if dataset != "deliverables":
            continue
        cells = collections.defaultdict(list)
        for r in rs:
            _, _, mode, k = r["taskId"].split("-", 3)
            cells[f"{mode}-{k}"].append(r)
        report["deliverablesBySize"][f"{model}|{arm}"] = {
            cell: {"pass": round(statistics.mean(bool(x["grade"].get("pass")) for x in xs), 3),
                   "rowF1": round(statistics.mean(x["grade"].get("rowF1", 0) for x in xs), 3),
                   "outputMedian": statistics.median(x["usage"]["output"] for x in xs),
                   "costMedian": round(statistics.median(x["usage"]["costUsd"] for x in xs), 5),
                   "secondsMedian": round(statistics.median(x["seconds"] for x in xs), 1)}
            for cell, xs in sorted(cells.items())}

    text = json.dumps(report, indent=1)
    if args.json:
        pathlib.Path(args.json).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
