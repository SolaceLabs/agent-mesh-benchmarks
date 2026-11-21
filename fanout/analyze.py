"""Analyse a fan-out lockstep run directory (written by `python -m fanout.lockstep`).

  python -m fanout.analyze DIR [--json OUT.json] [--md OUT.md] [--baseline single]

The unit of analysis is the task instance. Comparisons are paired: for a cell (regime, k) and an
arm, each task's record is paired with the baseline arm's record for the same taskId and repeat;
repeats of one task are averaged on the log scale first, so the bootstrap resamples instances, not
repeats. `rerun: true` records stay in accuracy and cost statistics and are left out of every
wall-clock statistic. The bootstrap is 10,000 resamples with a fixed seed, percentile method, on the
log ratios. Works on a partial directory: missing arms, cells and files are reported, not fatal.
Reads only; the directory is never written to.
"""

import argparse
import collections
import json
import math
import pathlib
import random
import re
import statistics
import sys

from common import pricing

REGIMES = ("lookup", "notes", "deep", "chain")
ARM_ORDER = ("single", "single-haiku", "subtask", "peers-ref", "peers-mixed", "peers-text", "peers-pad")
DEFAULT_BASELINE = "single"
RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261117
CONFIDENCE = 0.95
MIN_PAIRS_FOR_INTERVAL = 4
LOOP_PROMPT_TOLERANCE = 1.15
NON_ANSWER_SUFFIXES = (".warmup.jsonl", ".infra-errors.jsonl")
TASKS_PATH = pathlib.Path(__file__).resolve().parents[1] / "data" / "fanout" / "tasks.jsonl"
SMALL_N = "n too small"
NOT_DISTINGUISHABLE = "not distinguishable"
LOWER, HIGHER = "lower", "higher"


def read_jsonl(path: pathlib.Path) -> list[dict]:
    """Records of a jsonl file; a torn or invalid line is skipped (the run may still be writing)."""
    rows = []
    try:
        text = path.read_text()
    except OSError:
        return rows
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def read_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def arm_of(record: dict, path: pathlib.Path) -> str:
    return record.get("arm") or path.name.split(".")[0]


def load_run(run_dir: pathlib.Path) -> dict:
    """Group a run directory's records: ok attempts, warm-ups and infra errors, per arm."""
    run = {"ok": collections.defaultdict(list), "warmup": collections.defaultdict(list),
           "infra": collections.defaultdict(list), "files": [], "plan": read_json(run_dir / "plan.json"),
           "dropped": read_json(run_dir / "dropped-arms.json") or {}}
    for path in sorted(run_dir.glob("*.jsonl")):
        if path.name.startswith("tap-"):
            continue
        kind = "warmup" if path.name.endswith(".warmup.jsonl") else "infra" if path.name.endswith(".infra-errors.jsonl") else "ok"
        stem = path.name
        for suffix in (*NON_ANSWER_SUFFIXES, ".jsonl"):
            stem = stem.removesuffix(suffix) if stem.endswith(suffix) else stem
        run["files"].append(path.name)
        for record in read_jsonl(path):
            run[kind][record.get("arm") or stem].append(record)
    return run


def arm_sort_key(arm: str) -> tuple[int, str]:
    return (ARM_ORDER.index(arm), arm) if arm in ARM_ORDER else (len(ARM_ORDER), arm)


def cell_sort_key(cell: tuple[str, int]) -> tuple[int, int]:
    regime, k = cell
    return (REGIMES.index(regime) if regime in REGIMES else len(REGIMES), k)


def cell_of(record: dict) -> tuple[str, int]:
    return (record.get("regime") or "?", int(record.get("k") or 0))


def cell_name(cell: tuple[str, int]) -> str:
    return f"{cell[0]} k{cell[1]}"


def instance_of(record: dict) -> int | None:
    if record.get("instance") is not None:
        return int(record["instance"])
    m = re.search(r"-i(\d+)$", str(record.get("taskId", "")))
    return int(m.group(1)) if m else None


def timed(record: dict) -> bool:
    return not record.get("rerun") and record.get("turnSeconds") is not None


def get_path(record: dict, *keys, default=None):
    cur = record
    for key in keys:
        if not isinstance(cur, dict) or cur.get(key) is None:
            return default
        cur = cur[key]
    return cur


def cost_of(record: dict) -> float | None:
    value = get_path(record, "usage", "costUsd")
    return None if value is None else float(value)


def seconds_of(record: dict) -> float | None:
    return None if not timed(record) else float(record["turnSeconds"])


def model_family(name: str | None) -> str:
    low = (name or "unknown").lower()
    for family in ("haiku", "sonnet", "opus"):
        if family in low:
            return family
    return name or "unknown"


def peer_calls_of(record: dict) -> int:
    pattern = record.get("patternCalls")
    if isinstance(pattern, dict) and pattern.get("peer") is not None:
        return int(pattern["peer"])
    return sum(n for name, n in (record.get("toolCallsByName") or {}).items() if name.startswith("peer_"))


def sub_task_calls_of(record: dict) -> int:
    pattern = record.get("patternCalls")
    if isinstance(pattern, dict) and pattern.get("subTask") is not None:
        return int(pattern["subTask"])
    return int((record.get("toolCallsByName") or {}).get("sub_task", 0))


def group_cells(records_by_arm: dict[str, list[dict]]) -> dict[tuple[str, int], dict[str, list[dict]]]:
    cells: dict = collections.defaultdict(lambda: collections.defaultdict(list))
    for arm, records in records_by_arm.items():
        for record in records:
            cells[cell_of(record)][arm].append(record)
    return cells


def summ(values: list[float]) -> dict | None:
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {"n": len(values), "median": statistics.median(values), "min": min(values), "max": max(values)}


def median_of(values: list[float]) -> dict | None:
    values = [v for v in values if v is not None]
    return {"n": len(values), "median": statistics.median(values)} if values else None


def percentile(sorted_values: list[float], q: float) -> float:
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def bootstrap_interval(logs: list[float]) -> tuple[float, float]:
    """95% percentile bootstrap interval of the mean of `logs`, deterministic for equal input."""
    rng = random.Random(BOOTSTRAP_SEED)
    n = len(logs)
    means = sorted(sum(rng.choices(logs, k=n)) / n for _ in range(RESAMPLES))
    tail = (1 - CONFIDENCE) / 2
    return percentile(means, tail), percentile(means, 1 - tail)


def ratio_summary(per_instance: dict[object, list[float]]) -> dict:
    """Geometric mean and bootstrap interval of arm/baseline ratios.

    `per_instance` maps an instance key to its ratios (one per repeat); repeats are averaged on the log scale."""
    keys = sorted(per_instance, key=str)
    ratios = [math.exp(sum(math.log(r) for r in per_instance[k]) / len(per_instance[k])) for k in keys]
    n = len(ratios)
    if n == 0:
        return {"n": 0, "verdict": "no pairs"}
    logs = [math.log(r) for r in ratios]
    out = {"n": n, "gm": math.exp(sum(logs) / n), "min": min(ratios), "max": max(ratios),
           "ratios": ratios, "instances": [str(k) for k in keys], "below1": sum(r < 1 for r in ratios)}
    if n < MIN_PAIRS_FOR_INTERVAL:
        out.update(ci=None, verdict=SMALL_N)
        return out
    lo, hi = bootstrap_interval(logs)
    out["ci"] = [math.exp(lo), math.exp(hi)]
    out["verdict"] = LOWER if out["ci"][1] < 1 else HIGHER if out["ci"][0] > 1 else NOT_DISTINGUISHABLE
    return out


def paired(arm_records: list[dict], base_records: list[dict], metric, ratio_key=lambda r: (r["taskId"], r["repeat"]),
           instance_key=lambda r: r["taskId"]) -> dict:
    """Ratio summary of metric(arm record) / metric(baseline record) over matching (taskId, repeat) pairs."""
    base = {ratio_key(r): r for r in base_records if "taskId" in r and "repeat" in r}
    per_instance: dict = collections.defaultdict(list)
    for record in arm_records:
        if "taskId" not in record or "repeat" not in record:
            continue
        other = base.get(ratio_key(record))
        if other is None:
            continue
        a, b = metric(record), metric(other)
        if a is None or b is None or a <= 0 or b <= 0:
            continue
        per_instance[instance_key(record)].append(a / b)
    return ratio_summary(per_instance)


def load_tasks() -> dict[str, dict]:
    return {t["taskId"]: t for t in read_jsonl(TASKS_PATH) if "taskId" in t}


def expected_taskids(run: dict) -> dict[str, list[str]] | None:
    """Task ids each arm was planned to run, from plan.json and data/fanout/tasks.jsonl."""
    if not run["plan"]:
        return None
    try:
        from fanout import specs
        return {cfg["arm"]: [t["taskId"] for t in specs.load(cfg["set"])] for cfg in run["plan"]}
    except Exception:  # noqa: BLE001 - a plan we cannot expand just disables the missing-cell check
        return None


def tap_blind(record: dict) -> bool:
    tap = record.get("tap")
    return isinstance(tap, dict) and tap.get("calls") == 0


def non200_of(record: dict) -> dict:
    tap = record.get("tap")
    return (tap.get("non200") or {}) if isinstance(tap, dict) else {}


def spend_of(records: list[dict]) -> dict:
    costs = [cost_of(r) for r in records]
    return {"n": len(records), "usd": sum(c for c in costs if c is not None), "unpricedRecords": sum(c is None for c in costs)}


def health_section(run: dict) -> dict:
    arms = sorted({*run["ok"], *run["warmup"], *run["infra"], *run["dropped"],
                   *(cfg["arm"] for cfg in run["plan"] or [])}, key=arm_sort_key)
    expected = expected_taskids(run)
    out = {"planPresent": bool(run["plan"]), "files": run["files"], "arms": {}, "dropped": run["dropped"], "notes": []}
    if expected is None:
        out["notes"].append("no usable plan.json: missing cells cannot be judged, only cells with records are listed")
    total = {"n": 0, "usd": 0.0, "unpricedRecords": 0}
    for arm in arms:
        ok, infra, warm = run["ok"].get(arm, []), run["infra"].get(arm, []), run["warmup"].get(arm, [])
        spend = {kind: spend_of(recs) for kind, recs in (("ok", ok), ("warmup", warm), ("infra", infra))}
        spend["total"] = {key: sum(spend[kind][key] for kind in ("ok", "warmup", "infra")) for key in ("n", "usd", "unpricedRecords")}
        for key in total:
            total[key] += spend["total"][key]
        row = {"ok": len(ok), "infraErrors": len(infra), "infraStatus": dict(collections.Counter(r.get("status") for r in infra)),
               "reruns": sum(bool(r.get("rerun")) for r in ok), "warmups": len(warm), "dropped": run["dropped"].get(arm),
               "non200Records": [{"taskId": r.get("taskId"), "repeat": r.get("repeat"), "non200": non200_of(r)} for r in ok if non200_of(r)],
               "infraNon200": sum(bool(non200_of(r)) for r in infra),
               "tapZeroCalls": [{"taskId": r.get("taskId"), "repeat": r.get("repeat")} for r in ok if tap_blind(r)],
               "noTapData": sum(not isinstance(r.get("tap"), dict) for r in ok), "spend": spend}
        repeats = max([r.get("repeat", 0) for r in ok] + [0]) + 1
        row["assumedRepeats"] = repeats
        have = collections.Counter((r.get("taskId"), r.get("repeat")) for r in ok)
        if expected is not None and arm in expected:
            missing = [(t, rep) for t in expected[arm] for rep in range(repeats) if (t, rep) not in have]
            row["expectedAttempts"] = len(expected[arm]) * repeats
            row["missingAttempts"] = [{"taskId": t, "repeat": rep} for t, rep in missing]
            by_cell = collections.Counter(re.sub(r"-i\d+$", "", t) for t, _ in missing)
            row["missingByCell"] = dict(by_cell)
        else:
            row["expectedAttempts"], row["missingAttempts"], row["missingByCell"] = None, None, None
        row["cellsWithRecords"] = sorted(cell_name(c) for c in {cell_of(r) for r in ok})
        out["arms"][arm] = row
    out["spend"] = total
    return out


def cell_stats(records: list[dict]) -> dict:
    graded = [r for r in records if isinstance(r.get("grade"), dict)]
    items_passed = sum(r["grade"].get("itemsPassed") or 0 for r in graded)
    items = sum(r["grade"].get("items") or 0 for r in graded)
    notes = [r for r in graded if r["grade"].get("notesPassed") is not None]
    overlap = [get_path(r, "tap", "providerSecondsMaxOverlapEstimate") for r in records if timed(r) and not tap_blind(r)]
    shares = [1 - r["tap"]["providerSecondsMaxOverlapEstimate"] / r["turnSeconds"] for r in records
              if timed(r) and isinstance(r.get("tap"), dict) and not tap_blind(r)
              and r["tap"].get("providerSecondsMaxOverlapEstimate") is not None and r["turnSeconds"] > 0]
    return {
        "attempts": len(records), "instances": len({r.get("taskId") for r in records}),
        "rerunsExcludedFromTiming": sum(bool(r.get("rerun")) for r in records),
        "accuracy": {"n": len(graded), "itemsPassed": items_passed, "items": items,
                     "tasksPassed": sum(bool(r["grade"].get("pass")) for r in graded), "tasks": len(graded),
                     "notesPassed": sum(r["grade"]["notesPassed"] for r in notes) if notes else None,
                     "notes": sum(r["grade"].get("items") or 0 for r in notes) if notes else None,
                     "noteWords": summ([w for r in notes for w in r["grade"].get("noteWords") or []])},
        "costUsd": summ([cost_of(r) for r in records]),
        "turnSeconds": summ([float(r["turnSeconds"]) for r in records if timed(r)]),
        "llmCalls": median_of([get_path(r, "usage", "llmCalls") for r in records]),
        "output": median_of([get_path(r, "usage", "output") for r in records]),
        "peakPrompt": median_of([get_path(r, "usage", "peakPrompt") for r in records]),
        "providerOverlapSeconds": median_of(overlap),
        "nonProviderShare": median_of(shares),
    }


def cell_table_section(cells: dict) -> dict:
    return {cell_name(cell): {arm: cell_stats(recs) for arm, recs in sorted(arms.items(), key=lambda kv: arm_sort_key(kv[0]))}
            for cell, arms in sorted(cells.items(), key=lambda kv: cell_sort_key(kv[0]))}


def paired_section(cells: dict, baseline: str) -> dict:
    out: dict = {"baseline": baseline, "cells": {}, "baselineMissingCells": []}
    for cell, arms in sorted(cells.items(), key=lambda kv: cell_sort_key(kv[0])):
        if baseline not in arms:
            out["baselineMissingCells"].append(cell_name(cell))
            continue
        base = arms[baseline]
        out["cells"][cell_name(cell)] = {
            arm: {"cost": paired(recs, base, cost_of),
                  "time": paired(recs, base, seconds_of),
                  "timeRecordsExcluded": sum(bool(r.get("rerun")) for r in recs + base)}
            for arm, recs in sorted(arms.items(), key=lambda kv: arm_sort_key(kv[0])) if arm != baseline}
    return out


def scaling_section(ok: dict[str, list[dict]]) -> dict:
    """Per regime and arm: paired ratio (time and cost) for every adjacent pair of k values, plus time and cost by k.

    Pairs are instance i at the higher k against instance i at the lower k (and the same repeat)."""
    out: dict = {"rows": {}, "byK": {}, "skipped": []}
    for arm, records in sorted(ok.items(), key=lambda kv: arm_sort_key(kv[0])):
        for regime in REGIMES:
            in_regime = [r for r in records if cell_of(r)[0] == regime]
            ks = sorted({cell_of(r)[1] for r in in_regime})
            if not ks:
                continue
            for k in ks:
                recs = [r for r in in_regime if cell_of(r)[1] == k]
                out["byK"][f"{arm}|{regime}|k{k}"] = {
                    "arm": arm, "regime": regime, "k": k, "n": len(recs),
                    "time": summ([float(r["turnSeconds"]) for r in recs if timed(r)]), "cost": summ([cost_of(r) for r in recs])}
            for lo_k, hi_k in zip(ks, ks[1:]):
                low_recs = [r for r in in_regime if cell_of(r)[1] == lo_k]
                high_recs = [r for r in in_regime if cell_of(r)[1] == hi_k]
                if any(instance_of(r) is None for r in low_recs + high_recs):
                    out["skipped"].append(f"{arm} {regime}: records carry no instance number")
                    continue
                low = {(instance_of(r), r["repeat"]): r for r in low_recs}
                high = {(instance_of(r), r["repeat"]): r for r in high_recs}
                row = {}
                for name, metric in (("time", seconds_of), ("cost", cost_of)):
                    per_instance: dict = collections.defaultdict(list)
                    for key, rec_hi in high.items():
                        rec_lo = low.get(key)
                        if rec_lo is None:
                            continue
                        a, b = metric(rec_hi), metric(rec_lo)
                        if a is not None and b is not None and a > 0 and b > 0:
                            per_instance[key[0]].append(a / b)
                    row[name] = ratio_summary(per_instance)
                pair = f"k{hi_k}/k{lo_k}"
                out["rows"][f"{arm}|{regime}|{pair}"] = {"arm": arm, "regime": regime, "pair": pair, "kLow": lo_k, "kHigh": hi_k, **row}
    return out


ARM_PAIRS = (("peers-text", "peers-ref"), ("peers-pad", "peers-ref"), ("peers-mixed", "peers-ref"),
             ("peers-mixed", "single-haiku"), ("peers-ref", "single-haiku"))


def arm_vs_arm_section(cells: dict) -> dict:
    """Paired arm / arm ratios (cost, wall-clock) for the fixed list of arm pairs, in every cell where both arms have records."""
    out: dict = {"pairs": [f"{a} vs {b}" for a, b in ARM_PAIRS], "cells": {}}
    for cell, arms in sorted(cells.items(), key=lambda kv: cell_sort_key(kv[0])):
        for a, b in ARM_PAIRS:
            if a in arms and b in arms:
                out["cells"].setdefault(cell_name(cell), {})[f"{a} vs {b}"] = {
                    "cost": paired(arms[a], arms[b], cost_of), "time": paired(arms[a], arms[b], seconds_of),
                    "timeRecordsExcluded": sum(bool(r.get("rerun")) for r in arms[a] + arms[b])}
    return out


def linear_fit(points: list[tuple[float, float]]) -> dict | None:
    """Least-squares line y = intercept + slope * x through the points (x = k, y = a per-k median)."""
    n = len(points)
    if n < 2:
        return None
    mean_x, mean_y = sum(x for x, _ in points) / n, sum(y for _, y in points) / n
    sxx = sum((x - mean_x) ** 2 for x, _ in points)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / sxx
    return {"points": n, "ks": [x for x, _ in points], "values": [y for _, y in points], "intercept": mean_y - slope * mean_x,
            "slope": slope, "twoPointLine": n == 2}


def line_crossing(first: dict | None, second: dict | None) -> dict | None:
    """The x where two fitted lines meet, and whether it lies inside the range of k both were fitted on."""
    if not first or not second:
        return None
    if abs(first["slope"] - second["slope"]) < 1e-12:
        return {"k": None, "reason": "parallel lines"}
    k = (second["intercept"] - first["intercept"]) / (first["slope"] - second["slope"])
    lo, hi = max(min(first["ks"]), min(second["ks"])), min(max(first["ks"]), max(second["ks"]))
    return {"k": k, "insideObservedRange": lo <= k <= hi, "observedRange": [lo, hi]}


def per_k_medians(records: list[dict], regime: str, metric) -> list[tuple[float, float]]:
    points = []
    for k in sorted({cell_of(r)[1] for r in records if cell_of(r)[0] == regime}):
        values = [metric(r) for r in records if cell_of(r) == (regime, k)]
        values = [v for v in values if v is not None]
        if values:
            points.append((float(k), statistics.median(values)))
    return points


def prompt_tier_threshold() -> int:
    return pricing.HAIKU_TIER_THRESHOLD


def base_tier_cost(call: dict) -> float | None:
    """What a Haiku call would cost at the base rates, whatever its prompt size."""
    key = next((k for k in pricing.PRICES if "haiku" in k), None)
    if key is None:
        return None
    rates = pricing.PRICES[key][0]
    return ((call.get("uncached") or 0) * rates.input + (call.get("cacheWrite") or 0) * rates.cache_write_5m
            + (call.get("cacheRead") or 0) * rates.cache_read + (call.get("output") or 0) * rates.output) / 1e6


def haiku_prompt_rows(ok: dict[str, list[dict]]) -> dict:
    threshold = prompt_tier_threshold()
    rows: dict = {}
    for arm in ("single-haiku", "peers-mixed"):
        records = ok.get(arm, [])
        for cell in sorted({cell_of(r) for r in records}, key=cell_sort_key):
            recs = [r for r in records if cell_of(r) == cell]
            peaks = [get_path(r, "usage", "peakPrompt") for r in recs]
            peaks = [p for p in peaks if p is not None]
            haiku_calls = [c for r in recs for c in r.get("calls") or [] if model_family(c.get("model")) == "haiku"]
            long_calls = [c for c in haiku_calls if (c.get("prompt") or 0) > threshold]
            billed = sum(c.get("costUsd") or 0.0 for c in long_calls)
            base = sum(base_tier_cost(c) or 0.0 for c in long_calls)
            rows[f"{arm}|{cell_name(cell)}"] = {
                "arm": arm, "regime": cell[0], "k": cell[1], "n": len(recs),
                "peakPromptMedian": statistics.median(peaks) if peaks else None, "peakPromptMax": max(peaks) if peaks else None,
                "maxCallPrompt": max((c.get("prompt") or 0 for r in recs for c in r.get("calls") or []), default=None),
                "haikuCalls": len(haiku_calls), "callsOverThreshold": len(long_calls),
                "attemptsWithLongCall": sum(any(model_family(c.get("model")) == "haiku" and (c.get("prompt") or 0) > threshold
                                                for c in r.get("calls") or []) for r in recs),
                "longCallsBilledUsd": billed, "longCallsAtBaseTierUsd": base,
                "longCallsExtraUsd": billed - base, "longCallsPriceMultiple": billed / base if base else None}
    return rows


def threshold_k(fit: dict | None, target: float) -> dict | None:
    if not fit or fit["slope"] <= 0:
        return None
    k = (target - fit["intercept"]) / fit["slope"]
    return {"k": k, "target": target, "insideObservedRange": min(fit["ks"]) <= k <= max(fit["ks"])}


def haiku_peak_fits(ok: dict[str, list[dict]]) -> dict:
    threshold = prompt_tier_threshold()
    out: dict = {}
    for arm in ("single-haiku", "peers-mixed"):
        records = ok.get(arm, [])
        peak = lambda r: get_path(r, "usage", "peakPrompt")  # noqa: E731
        fits = {}
        for regime in REGIMES:
            fit = linear_fit(per_k_medians(records, regime, peak))
            if fit:
                fits[regime] = {**fit, "reaches": threshold_k(fit, threshold)}
        pooled = []
        for k in sorted({cell_of(r)[1] for r in records}):
            values = [peak(r) for r in records if cell_of(r)[1] == k and peak(r) is not None]
            if values:
                pooled.append((float(k), statistics.median(values)))
        pooled_fit = linear_fit(pooled)
        out[arm] = {"byRegime": fits, "allRegimes": ({**pooled_fit, "reaches": threshold_k(pooled_fit, threshold)} if pooled_fit else None)}
    return out


def loop_rows(ok: dict[str, list[dict]]) -> list[dict]:
    """Per arm and agent: fixed prompt per loop (median first-call prompt, all cells) and loops per attempt by k."""
    rows = []
    for arm, records in sorted(ok.items(), key=lambda kv: arm_sort_key(kv[0])):
        per_attempt = [(cell_of(r), loops_by_agent(r)) for r in records]
        for agent in sorted({a for _, pa in per_attempt for a in pa}):
            firsts = [x for _, pa in per_attempt if agent in pa for x in pa[agent]["firstPrompts"]]
            by_k = {}
            for k in sorted({c[1] for c, _ in per_attempt}):
                loops = [pa[agent]["loops"] if agent in pa else 0 for c, pa in per_attempt if c[1] == k]
                by_k[str(k)] = {"attempts": len(loops), "loopsMedian": statistics.median(loops), "loopsMax": max(loops)}
            rows.append({"arm": arm, "agent": agent, "firstCallPromptMedian": median_of(firsts),
                         "firstCallPromptMin": min(firsts) if firsts else None, "firstCallPromptMax": max(firsts) if firsts else None,
                         "loopsByK": by_k})
    return rows


def thresholds_section(ok: dict[str, list[dict]]) -> dict:
    """Derived, mechanical thresholds: line fits and crossings, notes output rate, Haiku prompt growth, loop anatomy."""
    out: dict = {"derived": True, "fits": {}, "notesSingle": {}, "haikuPrompt": {}, "haikuPeakFits": {}, "loops": []}
    for regime in REGIMES:
        for metric_name, metric in (("time", seconds_of), ("cost", cost_of)):
            fits = {arm: linear_fit(per_k_medians(ok.get(arm, []), regime, metric)) for arm in ("single", "peers-ref")}
            if all(fits.values()):
                out["fits"].setdefault(regime, {})[metric_name] = {**fits, "crossing": line_crossing(fits["single"], fits["peers-ref"])}
    single = ok.get("single", [])
    notes = [r for r in single if cell_of(r)[0] == "notes"]
    for k in sorted({cell_of(r)[1] for r in notes}):
        recs = [r for r in notes if cell_of(r)[1] == k]
        rates = [get_path(r, "usage", "output") / r["turnSeconds"] for r in recs
                 if timed(r) and r["turnSeconds"] > 0 and get_path(r, "usage", "output") is not None]
        out["notesSingle"][f"k{k}"] = {"k": k, "n": len(recs), "outputMedian": median_of([get_path(r, "usage", "output") for r in recs]),
                                       "timeMedian": median_of([float(r["turnSeconds"]) for r in recs if timed(r)]),
                                       "outputPerSecondMedian": median_of(rates)}
    output_fit = linear_fit(per_k_medians(single, "notes", lambda r: get_path(r, "usage", "output")))
    crossing = (out["fits"].get("notes", {}).get("time") or {}).get("crossing")
    out["notesOutputFit"] = output_fit
    out["notesOutputAtTimeCrossing"] = (output_fit["intercept"] + output_fit["slope"] * crossing["k"]
                                        if output_fit and crossing and crossing.get("k") is not None else None)
    out["haikuPrompt"] = haiku_prompt_rows(ok)
    out["haikuPeakFits"] = haiku_peak_fits(ok)
    out["loops"] = loop_rows(ok)
    return out


FIGURE_TIME_ARMS = ("peers-ref", "peers-mixed", "peers-text", "peers-pad")


def ratio_figure(s: dict) -> dict:
    return {key: s.get(key) for key in ("n", "gm", "ci", "verdict", "min", "max", "below1")}


def figures_section(report: dict) -> dict:
    """Chart-ready extracts of the other sections."""
    by_k = report["scaling"]["byK"]
    notes_time = collections.defaultdict(dict)
    for row in by_k.values():
        if row["regime"] == "notes" and row["time"]:
            notes_time[row["arm"]][f"k{row['k']}"] = {"n": row["time"]["n"], **{key: row["time"][key] for key in ("median", "min", "max")}}
    cells = report["cells"]
    absolute = lambda cell: {arm: {"n": c["attempts"], "timeMedian": (c["turnSeconds"] or {}).get("median"),  # noqa: E731
                                   "timeN": (c["turnSeconds"] or {}).get("n", 0), "costMedian": (c["costUsd"] or {}).get("median")}
                             for arm, c in cells.get(cell, {}).items()}
    cost_ratio, time_ratio = {}, {}
    for cell, arms in report["paired"]["cells"].items():
        cost_ratio[cell] = {arm: ratio_figure(arms[arm]["cost"]) for arm in ("peers-ref", "peers-mixed") if arm in arms}
        time_ratio[cell] = {arm: ratio_figure(arms[arm]["time"]) for arm in FIGURE_TIME_ARMS if arm in arms}
    return {"notesTimeByK": dict(notes_time), "costRatioVsBaseline": cost_ratio, "timeRatioVsBaseline": time_ratio,
            "notesAbsoluteByK": {f"k{k}": absolute(f"notes k{k}") for k in (8, 16) if f"notes k{k}" in cells},
            "chainK4Absolute": absolute("chain k4"), "baseline": report["baseline"]}


def distribution(counts: list[int]) -> dict[str, int]:
    return {str(k): v for k, v in sorted(collections.Counter(counts).items())}


def has_board(record: dict) -> bool:
    return any(str(path).rsplit("/", 1)[-1].lower() == "board.md" for path in (record.get("files") or {}))


def pattern_section(cells: dict) -> dict:
    rows = {}
    for cell, arms in sorted(cells.items(), key=lambda kv: cell_sort_key(kv[0])):
        for arm, recs in sorted(arms.items(), key=lambda kv: arm_sort_key(kv[0])):
            peers, subs = [peer_calls_of(r) for r in recs], [sub_task_calls_of(r) for r in recs]
            n = len(recs)
            row = {"n": n, "peerAtLeast1": sum(p >= 1 for p in peers), "peerDistribution": distribution(peers),
                   "peerEqualsK": sum(p == cell[1] for p in peers), "peerBelowK": sum(0 < p < cell[1] for p in peers),
                   "peerAboveK": sum(p > cell[1] for p in peers), "subTaskAtLeast1": sum(s >= 1 for s in subs),
                   "subTaskDistribution": distribution(subs), "boardMd": sum(has_board(r) for r in recs),
                   "zeroPeerAndSubTask": sum(p == 0 and s == 0 for p, s in zip(peers, subs))}
            if arm.startswith("peers-"):
                row["didWhatItsNameSays"] = row["peerAtLeast1"]
                row["criterion"] = "patternCalls.peer >= 1"
            elif arm == "subtask":
                row["didWhatItsNameSays"] = row["subTaskAtLeast1"]
                row["criterion"] = "patternCalls.subTask >= 1"
            else:
                row["didWhatItsNameSays"] = row["zeroPeerAndSubTask"]
                row["criterion"] = "zero peer and sub_task calls"
            rows[f"{arm}|{cell_name(cell)}"] = {"arm": arm, "cell": cell_name(cell), **row}
    return rows


def loops_by_agent(record: dict) -> dict[str, dict]:
    """Per agent: calls, first-call prompts and loop counts of one attempt.

    A loop is one agent run on one task. Primary signal: distinct `task_id` among the agent's calls (first
    call of each = its first in completion order). Heuristic, also computed: calls whose prompt is within
    15% of the agent's smallest prompt. The heuristic is the only signal when a call has no task_id."""
    by_agent: dict[str, list[dict]] = collections.defaultdict(list)
    for call in record.get("calls") or []:
        by_agent[call.get("agent_name") or "unknown"].append(call)
    out = {}
    for agent, calls in by_agent.items():
        prompts = [c.get("prompt") or 0 for c in calls]
        floor = min(prompts)
        near_floor = [p for p in prompts if p <= floor * LOOP_PROMPT_TOLERANCE]
        task_ids = [c.get("task_id") for c in calls]
        if all(task_ids):
            first = {}
            for call in calls:
                first.setdefault(call["task_id"], call.get("prompt") or 0)
            loops, firsts, method = len(first), list(first.values()), "task_id"
        else:
            loops, firsts, method = len(near_floor), near_floor, "prompt-heuristic"
        out[agent] = {"calls": len(calls), "cost": sum(c.get("costUsd") or 0.0 for c in calls),
                      "output": sum(c.get("output") or 0 for c in calls), "firstPrompts": firsts, "loops": loops,
                      "loopsHeuristic": len(near_floor), "method": method,
                      "models": collections.Counter(model_family(c.get("model")) for c in calls)}
    return out


def anatomy_cell(recs: list[dict]) -> dict:
    n = len(recs)
    per_attempt = [loops_by_agent(r) for r in recs]
    agents = sorted({a for pa in per_attempt for a in pa})
    total_cost = sum(v["cost"] for pa in per_attempt for v in pa.values())
    rows = {}
    for agent in agents:
        present = [pa[agent] for pa in per_attempt if agent in pa]
        rows[agent] = {
            "attemptsWithAgent": len(present), "attempts": n,
            "meanCostPerAttempt": sum(p["cost"] for p in present) / n, "costShare": (sum(p["cost"] for p in present) / total_cost) if total_cost else None,
            "meanCallsPerAttempt": sum(p["calls"] for p in present) / n, "meanOutputPerAttempt": sum(p["output"] for p in present) / n,
            "firstCallPromptMedian": median_of([x for p in present for x in p["firstPrompts"]]),
            "loopsPerAttemptMedian": median_of([p["loops"] for p in present]),
            "loopsHeuristicPerAttemptMedian": median_of([p["loopsHeuristic"] for p in present]),
            "loopMethods": dict(collections.Counter(p["method"] for p in present)),
            "calls": dict(sum((p["models"] for p in present), collections.Counter())),
        }
    by_model_cost: dict[str, float] = collections.defaultdict(float)
    for r in recs:
        for model, row in (get_path(r, "usage", "byModel", default={}) or {}).items():
            by_model_cost[model_family(model)] += (row or {}).get("costUsd") or 0.0
    cache_write = median_of([get_path(r, "usage", "cacheWrite") for r in recs])
    cache_read = median_of([get_path(r, "usage", "cacheRead") for r in recs])
    return {"n": n, "agents": rows, "costByModel": dict(by_model_cost), "cacheWriteMedian": cache_write,
            "cacheReadMedian": cache_read,
            "writeToReadMedianOfRatios": median_of([r["usage"]["cacheWrite"] / r["usage"]["cacheRead"] for r in recs
                                                    if get_path(r, "usage", "cacheRead") and get_path(r, "usage", "cacheWrite") is not None])}


def orchestrator_output(record: dict) -> int | None:
    calls = record.get("calls") or []
    if not calls:
        return None
    first = calls[0].get("agent_name") or "unknown"
    return sum(c.get("output") or 0 for c in calls if (c.get("agent_name") or "unknown") == first)


def notes_comparison(cells: dict) -> dict:
    out = {}
    for cell, arms in sorted(cells.items(), key=lambda kv: cell_sort_key(kv[0])):
        if cell[0] != "notes":
            continue
        out[cell_name(cell)] = {}
        for arm, recs in sorted(arms.items(), key=lambda kv: arm_sort_key(kv[0])):
            words = [w for r in recs for w in get_path(r, "grade", "noteWords", default=[]) or []]
            out[cell_name(cell)][arm] = {"n": len(recs), "outputMedian": median_of([get_path(r, "usage", "output") for r in recs]),
                                         "orchestratorOutputMedian": median_of([orchestrator_output(r) for r in recs]),
                                         "noteWordsMedian": median_of(words), "noteWordsMin": min(words) if words else None}
    return out


def anatomy_section(cells: dict) -> dict:
    return {"cells": {f"{arm}|{cell_name(cell)}": {"arm": arm, "cell": cell_name(cell), **anatomy_cell(recs)}
                      for cell, arms in sorted(cells.items(), key=lambda kv: cell_sort_key(kv[0]))
                      for arm, recs in sorted(arms.items(), key=lambda kv: arm_sort_key(kv[0]))},
            "notes": notes_comparison(cells),
            "loopHeuristic": f"agent loops = distinct (agent_name, task_id) in calls[]; where a call has no task_id, "
                             f"calls with prompt within {round((LOOP_PROMPT_TOLERANCE - 1) * 100)}% of the agent's smallest prompt in the attempt "
                             "(each loop's first call carries the fixed prompt, so near-minimum prompts mark loop starts)"}


def share_of(counter: dict, key: str) -> float | None:
    total = sum(counter.values())
    return counter.get(key, 0) / total if total else None


def mixed_section(cells: dict, arm: str = "peers-mixed") -> dict:
    out = {"arm": arm, "cells": {}}
    for cell, arms in sorted(cells.items(), key=lambda kv: cell_sort_key(kv[0])):
        recs = arms.get(arm)
        if not recs:
            continue
        rec_calls, rec_cost = collections.Counter(), collections.defaultdict(float)
        tap_calls, tap_output = collections.Counter(), collections.Counter()
        agent_family: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        no_tap = 0
        for r in recs:
            for model, row in (get_path(r, "usage", "byModel", default={}) or {}).items():
                rec_calls[model_family(model)] += (row or {}).get("llmCalls") or 0
                rec_cost[model_family(model)] += (row or {}).get("costUsd") or 0.0
            for call in r.get("calls") or []:
                agent_family[call.get("agent_name") or "unknown"][model_family(call.get("model"))] += 1
            by_model = get_path(r, "tap", "byModel")
            if not isinstance(by_model, dict):
                no_tap += 1
                continue
            for model, row in by_model.items():
                tap_calls[model_family(model)] += (row or {}).get("calls") or 0
                tap_output[model_family(model)] += (row or {}).get("output") or 0
        total_cost = sum(rec_cost.values())
        out["cells"][cell_name(cell)] = {
            "n": len(recs), "recordCalls": dict(rec_calls), "recordCostUsd": dict(rec_cost),
            "recordCostShare": {f: (c / total_cost if total_cost else None) for f, c in rec_cost.items()},
            "recordCallShare": {f: share_of(rec_calls, f) for f in rec_calls},
            "tapCalls": dict(tap_calls), "tapOutputTokens": dict(tap_output), "tapCallShare": {f: share_of(tap_calls, f) for f in tap_calls},
            "attemptsWithoutTapData": no_tap, "agentCallsByFamily": {a: dict(c) for a, c in agent_family.items()}}
    return out


def synth_line(record: dict) -> str:
    text = ((record.get("turns") or [{}])[0] or {}).get("text") or ""
    found = ""
    for line in text.splitlines():
        m = re.match(r"^\W*S\W*:\s*(.*)$", re.sub(r"[*`_]", "", line), re.IGNORECASE)
        if m:
            found = m.group(1).strip()
    return found[:120]


def describe_expected(item: dict | None) -> str:
    if not item:
        return "(task not found in tasks.jsonl)"
    parts = []
    for value, tol in item.get("expectNumbers", []):
        parts.append(f"number {value:g}" + (f" +-{tol:g}" if tol else ""))
    if item.get("expectStrings"):
        parts.append("contains " + ", ".join(item["expectStrings"]))
    if item.get("rejectStrings"):
        parts.append("must not contain " + ", ".join(item["rejectStrings"]))
    return "; ".join(parts) or "(no expectation recorded)"


def failures_section(ok: dict[str, list[dict]]) -> list[dict]:
    tasks = load_tasks()
    out = []
    for arm, records in sorted(ok.items(), key=lambda kv: arm_sort_key(kv[0])):
        for r in records:
            grade = r.get("grade") if isinstance(r.get("grade"), dict) else {}
            task = tasks.get(r.get("taskId"), {})
            items = task.get("items", [])
            base = {"arm": arm, "taskId": r.get("taskId"), "repeat": r.get("repeat"), "rerun": bool(r.get("rerun"))}
            for d in grade.get("detail") or []:
                item = items[d["n"] - 1] if 0 < d["n"] <= len(items) else None
                if not d.get("pass"):
                    out.append({**base, "item": d["n"], "kind": "answer", "type": d.get("type"), "given": d.get("answer"),
                                "expected": describe_expected(item)})
                if d.get("notePass") is False:
                    words = (grade.get("noteWords") or [None] * d["n"])[d["n"] - 1]
                    out.append({**base, "item": d["n"], "kind": "note", "type": d.get("type"),
                                "given": f"{d.get('noteAnswer')!s} ({words} words)", "expected": describe_expected(item)})
            if grade.get("synthPass") is False:
                out.append({**base, "item": "S", "kind": "synthesis", "type": "synth", "given": synth_line(r),
                            "expected": describe_expected(task.get("synth")) + " (absolute value)"})
    return out


def claims_section(report: dict) -> dict:
    """What follows mechanically from n and the intervals."""
    verdicts = collections.Counter()
    distinguishable, small = [], []
    for cell, arms in report["paired"]["cells"].items():
        for arm, row in arms.items():
            for metric, label in (("cost", "cost"), ("time", "wall-clock")):
                s = row[metric]
                verdicts[(label, s["verdict"])] += 1
                if s["verdict"] in (LOWER, HIGHER):
                    distinguishable.append({"scope": f"{arm} vs {report['paired']['baseline']}, {cell}", "metric": label,
                                            "direction": s["verdict"], "gm": s["gm"], "ci": s["ci"], "n": s["n"]})
                elif s["verdict"] == SMALL_N:
                    small.append(f"{arm} {label} {cell}")
    scaling = []
    for row in report["scaling"]["rows"].values():
        for metric, label in (("time", "wall-clock"), ("cost", "cost")):
            s = row[metric]
            if s["verdict"] in (LOWER, HIGHER):
                scaling.append({"scope": f"{row['arm']} {row['regime']} {row['pair']}", "metric": label, "direction": s["verdict"],
                                "gm": s["gm"], "ci": s["ci"], "n": s["n"]})
    pair_verdicts, pair_distinguishable = collections.Counter(), []
    for cell, pairs in report["armVsArm"]["cells"].items():
        for pair, row in pairs.items():
            for metric, label in (("cost", "cost"), ("time", "wall-clock")):
                s = row[metric]
                pair_verdicts[s["verdict"]] += 1
                if s["verdict"] in (LOWER, HIGHER):
                    pair_distinguishable.append({"scope": f"{pair}, {cell}", "metric": label, "direction": s["verdict"], "gm": s["gm"],
                                                 "ci": s["ci"], "n": s["n"]})
    return {"verdictCounts": {f"{m}|{v}": c for (m, v), c in sorted(verdicts.items())}, "distinguishable": distinguishable,
            "scalingDistinguishable": scaling, "nTooSmall": small, "armVsArmVerdictCounts": dict(pair_verdicts),
            "armVsArmDistinguishable": pair_distinguishable}


def analyze(run_dir: pathlib.Path, baseline: str = DEFAULT_BASELINE) -> dict:
    run = load_run(run_dir)
    ok = {arm: recs for arm, recs in run["ok"].items() if recs}
    cells = group_cells(ok)
    report = {"dir": str(run_dir), "baseline": baseline, "bootstrap": {"resamples": RESAMPLES, "seed": BOOTSTRAP_SEED,
                                                                         "method": "percentile on log ratios, resampling instances", "level": CONFIDENCE},
              "health": health_section(run), "cells": cell_table_section(cells), "paired": paired_section(cells, baseline),
              "scaling": scaling_section(ok), "pattern": pattern_section(cells), "anatomy": anatomy_section(cells),
              "mixed": mixed_section(cells), "failures": failures_section(ok), "armVsArm": arm_vs_arm_section(cells),
              "thresholds": thresholds_section(ok)}
    report["figures"] = figures_section(report)
    report["claims"] = claims_section(report)
    return report


def ratio_text(x: float | None) -> str:
    if x is None:
        return "-"
    return f"{x:.0f}" if abs(x) >= 1000 else f"{x:.3g}"


def usd(x: float | None) -> str:
    return "-" if x is None else f"-${-x:.3f}" if x < 0 else f"${x:.3f}"


def secs(x: float | None) -> str:
    return "-" if x is None else f"{x:.1f}"


def count(x: float | None) -> str:
    return "-" if x is None else f"{x:,.0f}"


def mmm(s: dict | None, f) -> str:
    return "-" if not s else f"{f(s['median'])} [{f(s['min'])}, {f(s['max'])}]"


def med(s: dict | None, f) -> str:
    return "-" if not s else f(s["median"])


def pct(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:.0f}%"


def table(headers: list[str], rows: list[list]) -> list[str]:
    if not rows:
        return ["(no rows)"]
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return lines


def ci_text(s: dict) -> str:
    if s["n"] == 0:
        return "no pairs"
    if s["ci"] is None:
        return SMALL_N
    return f"{ratio_text(s['ci'][0])} to {ratio_text(s['ci'][1])}"


def paired_cells(s: dict, better: str) -> list[str]:
    if s["n"] == 0:
        return ["-", "-", "-", "-", "-"]
    ratios = ", ".join(ratio_text(r) for r in s["ratios"]) if s["verdict"] == SMALL_N else f"{ratio_text(s['min'])} to {ratio_text(s['max'])}"
    return [f"{ratio_text(s['gm'])} (n={s['n']})", ci_text(s), f"{s['below1']} of {s['n']} {better}", ratios, s["verdict"]]


def render_health(h: dict) -> list[str]:
    lines = ["## 1. Run health", ""]
    lines += [f"Files read: {', '.join(h['files']) or 'none'}.", ""]
    lines += [f"- Note: {n}" for n in h["notes"]] + ([""] if h["notes"] else [])
    rows = []
    for arm, a in h["arms"].items():
        missing = "-" if a["missingAttempts"] is None else (
            "none" if not a["missingAttempts"] else f"{len(a['missingAttempts'])} of {a['expectedAttempts']} ("
            + ", ".join(f"{c}: {n}" for c, n in sorted(a["missingByCell"].items())) + ")")
        rows.append([arm, a["ok"], a["infraErrors"], a["reruns"], a["warmups"],
                     a["dropped"] or "-", len(a["non200Records"]), len(a["tapZeroCalls"]), a["noTapData"], missing,
                     usd(a["spend"]["ok"]["usd"]), usd(a["spend"]["total"]["usd"])])
    lines += table(["arm", "ok attempts", "infra errors", "reruns (in ok)", "warm-ups", "dropped", "records with non200",
                    "records with tap.calls=0", "records without tap", "missing attempts", "spend ok", "spend total"], rows)
    lines += ["", f"Total spend (ok + warm-up + infra-error records): {usd(h['spend']['usd'])} over {h['spend']['n']} records"
              + (f"; {h['spend']['unpricedRecords']} records have no cost and count as 0" if h["spend"]["unpricedRecords"] else "") + "."]
    for arm, a in h["arms"].items():
        if a["infraStatus"]:
            lines.append(f"- {arm}: infra-error statuses {a['infraStatus']}; {a['infraNon200']} of them carry non200 responses.")
        for rec in a["non200Records"]:
            lines.append(f"- {arm} {rec['taskId']} r{rec['repeat']}: non200 {rec['non200']}")
        for rec in a["tapZeroCalls"]:
            lines.append(f"- {arm} {rec['taskId']} r{rec['repeat']}: tap.calls == 0 (rate-limit detection blind)")
        if a["missingAttempts"] is not None and a["expectedAttempts"] and not a["ok"]:
            lines.append(f"- {arm}: no ok records at all (assumed repeats {a['assumedRepeats']})")
    if h["dropped"]:
        lines.append(f"- Dropped arms (dropped-arms.json): {h['dropped']}")
    return lines


def render_cells(cells: dict) -> list[str]:
    lines = ["## 2. Per cell and arm", "",
             "Accuracy sums items over attempts; tasks = fully passed attempts. Cost, time and tokens are over attempts "
             "(the turnSeconds column states its own n, which leaves reruns out). Overlap = `providerSecondsMaxOverlapEstimate`; non-provider share = 1 - overlap / turnSeconds "
             "(local tools, broker, harness), over attempts with tap data.", ""]
    for cell, arms in cells.items():
        lines += [f"### {cell}", ""]
        rows = []
        for arm, c in arms.items():
            a = c["accuracy"]
            rows.append([arm, c["attempts"], c["instances"], f"{a['itemsPassed']}/{a['items']}", f"{a['tasksPassed']}/{a['tasks']}",
                         "-" if a["notes"] is None else f"{a['notesPassed']}/{a['notes']}", mmm(c["costUsd"], usd),
                         f"{mmm(c['turnSeconds'], secs)} (n={(c['turnSeconds'] or {}).get('n', 0)})", med(c["llmCalls"], count), med(c["output"], count),
                         med(c["peakPrompt"], count),
                         f"{med(c['providerOverlapSeconds'], secs)} (n={(c['providerOverlapSeconds'] or {}).get('n', 0)})",
                         med(c["nonProviderShare"], pct)])
        lines += table(["arm", "attempts", "instances", "items", "tasks passed", "notes", "cost median [min, max]", "turnSeconds median [min, max]",
                        "LLM calls med", "output tok med", "peak prompt med", "provider overlap s med", "non-provider share med"], rows)
        excluded = sum(c["rerunsExcludedFromTiming"] for c in arms.values())
        lines += ["", f"Reruns excluded from timing in this cell: {excluded}." if excluded else "No reruns in this cell.", ""]
    total_excluded = sum(c["rerunsExcludedFromTiming"] for arms in cells.values() for c in arms.values())
    lines.append(f"Total rerun records excluded from timing statistics: {total_excluded}.")
    return lines


def render_paired(p: dict) -> list[str]:
    lines = ["## 3. Paired comparison vs baseline", "",
             f"Baseline `{p['baseline']}`. Ratio = arm / baseline per instance (< 1 means the arm is cheaper or faster); geometric mean over instances, "
             f"95% bootstrap interval ({RESAMPLES:,} resamples, seed {BOOTSTRAP_SEED}, percentile on log ratios). Under {MIN_PAIRS_FOR_INTERVAL} "
             "pairs the individual ratios are listed and no interval is given. Timing pairs leave out any pair where either side is a rerun.", ""]
    if p["baselineMissingCells"]:
        lines += [f"Baseline has no records in: {', '.join(p['baselineMissingCells'])}; no comparison there.", ""]
    for metric, label, better in (("cost", "Cost per task", "cheaper"), ("time", "Wall-clock turnSeconds", "faster")):
        rows = []
        for cell, arms in p["cells"].items():
            for arm, row in arms.items():
                rows.append([cell, arm, *paired_cells(row[metric], better)])
        lines += [f"### {label}", ""] + table(
            ["cell", "arm", "geo-mean ratio", "95% interval", "count", "min to max ratio (or all ratios)", "verdict"], rows) + [""]
    excluded = sum(row["timeRecordsExcluded"] for arms in p["cells"].values() for row in arms.values())
    lines.append(f"Rerun records among the compared pairs (left out of timing only): {excluded}.")
    return lines


def render_scaling(s: dict) -> list[str]:
    lines = ["## 4. Scaling with k", "",
             "Paired ratio of the higher k to the next lower k present for the same regime and arm (instance i at the higher k against instance i "
             "at the lower k), geometric mean over instances with the same interval method. 1.0 means no growth; 2.0 means the time or cost doubled "
             "(doubling k is a 2.0 for proportional growth). With fewer than 4 pairs the individual ratios are listed instead of an interval.", ""]
    rows = []
    for row in s["rows"].values():
        cells = []
        for metric in ("time", "cost"):
            m = row[metric]
            cells += ["-", "-"] if m["n"] == 0 else [f"{ratio_text(m['gm'])} (n={m['n']})",
                                                      ci_text(m) + (": " + ", ".join(ratio_text(r) for r in m["ratios"]) if m["verdict"] == SMALL_N else "")]
        rows.append([row["regime"], row["arm"], row["pair"], *cells, row["time"]["verdict"], row["cost"]["verdict"]])
    lines += table(["regime", "arm", "pair", "wall-clock ratio (n)", "interval", "cost ratio (n)", "interval", "wall-clock verdict", "cost verdict"], rows)
    lines += ["", "### Time and cost by k", "",
              "Median, min and max over attempts at each k (n attempts; the time column leaves reruns out and states its own n).", ""]
    rows = [[r["regime"], r["arm"], f"k{r['k']}", r["n"], mmm(r["time"], secs) + f" (n={(r['time'] or {}).get('n', 0)})", mmm(r["cost"], usd)]
            for r in s["byK"].values()]
    lines += table(["regime", "arm", "k", "attempts", "turnSeconds median [min, max]", "cost median [min, max]"], rows)
    lines += ["", *[f"- skipped: {m}" for m in s["skipped"]]]
    return lines


def render_arm_vs_arm(a: dict) -> list[str]:
    lines = ["## 9. Arm versus arm", "",
             "Same method as section 3 (ratio = first arm / second arm per instance; < 1 means the first is cheaper or faster). Pairs: "
             + "; ".join(a["pairs"]) + ". Cells where either arm has no records are left out.", ""]
    for metric, label, better in (("cost", "Cost per task", "cheaper"), ("time", "Wall-clock turnSeconds", "faster")):
        rows = [[cell, pair, *paired_cells(row[metric], better)] for cell, pairs in a["cells"].items() for pair, row in pairs.items()]
        lines += [f"### {label}", ""] + table(["cell", "pair", "geo-mean ratio", "95% interval", "count", "min to max ratio (or all ratios)", "verdict"], rows) + [""]
    return lines


def fit_text(fit: dict | None, f=ratio_text) -> str:
    if not fit:
        return "-"
    sign, slope = ("-", -fit["slope"]) if fit["slope"] < 0 else ("+", fit["slope"])
    return (f"{f(fit['intercept'])} {sign} {f(slope)} per item" + (" (two-point line)" if fit["twoPointLine"] else f" ({fit['points']} points)"))


def crossing_text(c: dict | None) -> str:
    if not c:
        return "-"
    if c.get("k") is None:
        return c["reason"]
    if c["k"] <= 0:
        return f"no crossing at k > 0 (lines meet at k = {c['k']:.3g})"
    return f"k = {c['k']:.3g} ({'inside' if c['insideObservedRange'] else 'outside, extrapolated from'} the fitted range {c['observedRange'][0]:g} to {c['observedRange'][1]:g})"


def render_thresholds(t: dict) -> list[str]:
    lines = ["## 10. Thresholds (derived)", "",
             "Everything here is computed from per-k medians, not measured directly. Lines are least-squares fits of the median at each k on k "
             "(a two-point line passes exactly through its two medians); a crossing outside the fitted range is an extrapolation.", "",
             "### a. Lines of time and cost on k: single versus peers-ref", ""]
    rows = []
    for regime, metrics in t["fits"].items():
        for metric, row in metrics.items():
            fmt = secs if metric == "time" else usd
            rows.append([regime, metric, fit_text(row["single"], fmt), fit_text(row["peers-ref"], fmt), crossing_text(row["crossing"])])
    lines += table(["regime", "metric", "single: intercept + slope", "peers-ref: intercept + slope", "lines cross"], rows)
    lines += ["", "Cost lines are in dollars, time lines in seconds. Regimes with one k value only (chain) have no line.", "",
              "### b. Notes regime: the single agent's output", ""]
    rows = [[f"k{r['k']}", r["n"], med(r["outputMedian"], count), med(r["timeMedian"], secs),
             med(r["outputPerSecondMedian"], lambda x: f"{x:.1f}") + f" (n={(r['outputPerSecondMedian'] or {}).get('n', 0)})"]
            for r in t["notesSingle"].values()]
    lines += table(["k", "attempts", "output tokens median", "turnSeconds median", "output tokens per second median"], rows)
    if t.get("notesOutputFit"):
        lines += ["", f"Single output tokens on k: {fit_text(t['notesOutputFit'], count)}."]
    if t.get("notesOutputAtTimeCrossing") is not None:
        lines += [f"Single output tokens at the notes time crossing (line above): about {count(t['notesOutputAtTimeCrossing'])}."]
    lines += ["", "### c. Haiku prompt growth and the 100,000-token price tier", "",
              f"Calls over {prompt_tier_threshold():,} prompt tokens (Haiku calls only; Sonnet has one tier). Billed = the ledger cost of those calls; "
              "base tier = the same tokens recomputed at the base Haiku rates (`common/pricing.py`).", ""]
    rows = [[r["arm"], r["regime"], f"k{r['k']}", r["n"], count(r["peakPromptMedian"]), count(r["peakPromptMax"]), count(r["maxCallPrompt"]),
             f"{r['callsOverThreshold']} of {r['haikuCalls']}", f"{r['attemptsWithLongCall']} of {r['n']}", usd(r["longCallsBilledUsd"]),
             usd(r["longCallsAtBaseTierUsd"]), "-" if r["longCallsPriceMultiple"] is None else f"{r['longCallsPriceMultiple']:.3g}x"]
            for r in t["haikuPrompt"].values()]
    lines += table(["arm", "regime", "k", "attempts", "peakPrompt median", "peakPrompt max", "max call prompt", "Haiku calls over threshold",
                    "attempts with one", "billed", "at base tier", "billed / base"], rows)
    lines += ["", "Peak prompt on k (least squares on the per-k median of `usage.peakPrompt`):", ""]
    rows = []
    for arm, fits in t["haikuPeakFits"].items():
        for regime, fit in [*fits["byRegime"].items(), ("all regimes", fits["allRegimes"])]:
            if fit:
                reach = fit["reaches"]
                rows.append([arm, regime, fit_text(fit, count),
                             "slope not positive" if reach is None else f"k = {reach['k']:.3g} ({'inside' if reach['insideObservedRange'] else 'extrapolated'})"])
    lines += table(["arm", "regime", "peak prompt: intercept + slope", f"reaches {prompt_tier_threshold():,}"], rows)
    lines += ["", "### d. Fixed prompt per loop and loops per attempt", "",
              "First-call prompt = median prompt of each loop's first call, all cells pooled (min and max in brackets). Loops = distinct (agent, task id) "
              "per attempt, median over attempts at each k (all regimes pooled; 0 when the agent was not used).", ""]
    ks = sorted({k for r in t["loops"] for k in r["loopsByK"]}, key=int)
    rows = [[r["arm"], r["agent"], f"{med(r['firstCallPromptMedian'], count)} [{count(r['firstCallPromptMin'])}, {count(r['firstCallPromptMax'])}]",
             *[f"{r['loopsByK'][k]['loopsMedian']:g} (n={r['loopsByK'][k]['attempts']})" if k in r["loopsByK"] else "-" for k in ks]] for r in t["loops"]]
    lines += table(["arm", "agent", "first-call prompt", *[f"loops at k{k}" for k in ks]], rows)
    return lines


def dist_text(d: dict) -> str:
    return ", ".join(f"{k}x: {v}" for k, v in d.items()) or "-"


def render_pattern(p: dict) -> list[str]:
    lines = ["## 5. Pattern check", "",
             "`peers-*`: attempts with `patternCalls.peer >= 1`; distribution = peer call count: number of attempts (one request per investigation "
             "would be peer count = k). `subtask`: attempts with `patternCalls.subTask >= 1`. `single*`: attempts with zero peer and sub_task calls. "
             "`board.md`: attempts whose session files include board.md (peers-pad).", ""]
    rows = []
    for row in p.values():
        rows.append([row["arm"], row["cell"], row["n"], f"{row['didWhatItsNameSays']} of {row['n']} ({row['criterion']})",
                     dist_text(row["peerDistribution"]) if row["arm"].startswith("peers-") else "-",
                     f"{row['peerEqualsK']} / {row['peerBelowK']} / {row['peerAboveK']}" if row["arm"].startswith("peers-") else "-",
                     dist_text(row["subTaskDistribution"]) if row["arm"] == "subtask" else "-",
                     f"{row['boardMd']} of {row['n']}" if row["arm"] == "peers-pad" else "-"])
    return lines + table(["arm", "cell", "n", "did what its name says", "peer calls: attempts", "peer = k / < k / > k", "sub_task calls: attempts", "board.md"], rows)


def render_anatomy(a: dict) -> list[str]:
    lines = ["## 6. Cost anatomy", "",
             f"Per arm and cell, per attempt (means over the n attempts; an agent absent from an attempt counts 0). {a['loopHeuristic']}. "
             "Both loop counts are medians per attempt: `task_id` = distinct (agent, task id), `heur` = the prompt heuristic. "
             "First-call prompt = median prompt of each loop's first call, pooled over loops.", ""]
    rows = []
    for key, c in a["cells"].items():
        for agent, r in c["agents"].items():
            rows.append([c["arm"], c["cell"], agent, c["n"], usd(r["meanCostPerAttempt"]), pct(r["costShare"]), f"{r['meanCallsPerAttempt']:.1f}",
                         count(r["meanOutputPerAttempt"]), med(r["firstCallPromptMedian"], count) + f" (n={(r['firstCallPromptMedian'] or {}).get('n', 0)})",
                         med(r["loopsPerAttemptMedian"], lambda x: f"{x:g}"), med(r["loopsHeuristicPerAttemptMedian"], lambda x: f"{x:g}"),
                         dict(r["loopMethods"]), ", ".join(f"{m}:{n}" for m, n in sorted(r["calls"].items()))])
    lines += table(["arm", "cell", "agent", "n", "cost/attempt", "cost share", "calls/attempt", "output tok/attempt", "first-call prompt med",
                    "loops (task_id)", "loops (heur)", "loop signal", "calls by model"], rows)
    lines += ["", "### Cache tokens and cost by model", ""]
    rows = []
    for c in a["cells"].values():
        ratio = c["writeToReadMedianOfRatios"]
        rows.append([c["arm"], c["cell"], c["n"], med(c["cacheWriteMedian"], count), med(c["cacheReadMedian"], count),
                     med(ratio, lambda x: f"{x:.3g}"), ", ".join(f"{m} {usd(v)}" for m, v in sorted(c["costByModel"].items())) or "-"])
    lines += table(["arm", "cell", "n", "cache write tok med", "cache read tok med", "write/read med", "cost by model (sum over attempts)"], rows)
    lines += ["", "### Notes regime: output tokens and note length", "",
              "Orchestrator output = output tokens of the agent that made the attempt's first call. If the text-return arm retypes the notes, "
              "its orchestrator output exceeds `peers-ref`'s by about the notes' size."]
    for cell, arms in a["notes"].items():
        rows = [[arm, r["n"], med(r["outputMedian"], count), med(r["orchestratorOutputMedian"], count), med(r["noteWordsMedian"], count),
                 "-" if r["noteWordsMin"] is None else r["noteWordsMin"]] for arm, r in arms.items()]
        lines += ["", f"{cell}", ""] + table(["arm", "n", "output tok med", "orchestrator output tok med", "noteWords median", "noteWords min"], rows)
    return lines


def render_mixed(m: dict) -> list[str]:
    lines = ["## 7. Mixed-model check (peers-mixed)", ""]
    if not m["cells"]:
        return lines + ["No peers-mixed records."]
    rows = []
    fams = lambda d: ", ".join(f"{f} {v}" for f, v in sorted(d.items())) or "-"
    for cell, c in m["cells"].items():
        rows.append([cell, c["n"], fams(c["recordCalls"]), fams({f: pct(v) for f, v in c["recordCostShare"].items()}),
                     fams({f: usd(v) for f, v in c["recordCostUsd"].items()}), fams(c["tapCalls"]),
                     fams({f: pct(v) for f, v in c["tapCallShare"].items()}), fams(c["tapOutputTokens"]), c["attemptsWithoutTapData"]])
    lines += table(["cell", "n", "calls by model (records)", "cost share (records)", "cost (records)", "calls by model (tap, 200 only)",
                    "call share (tap)", "output tok by model (tap)", "attempts w/o tap"], rows)
    lines += ["", "Calls by agent and model family (records, summed over attempts):", ""]
    rows = [[cell, agent, fams(c)] for cell, cc in m["cells"].items() for agent, c in cc["agentCallsByFamily"].items()]
    return lines + table(["cell", "agent", "calls by model"], rows)


def render_failures(fs: list[dict]) -> list[str]:
    lines = ["## 8. Accuracy caveats: every failed item", ""]
    if not fs:
        return lines + ["No failed items."]
    rows = [[f["arm"], f"{f['taskId']} r{f['repeat']}" + (" (rerun)" if f["rerun"] else ""), f["item"], f["kind"], f["type"],
             str(f["given"]).replace("|", "/").replace("\n", " "), f["expected"].replace("|", "/")] for f in fs]
    return lines + table(["arm", "task", "item", "kind", "type", "answer given", "expected"], rows)


def claim_text(c: dict) -> str:
    return f"{c['scope']}, {c['metric']}: ratio {ratio_text(c['gm'])} (95% interval {ratio_text(c['ci'][0])} to {ratio_text(c['ci'][1])}, n={c['n']}), {c['direction']} than 1.0"


def render_claims(report: dict) -> list[str]:
    c = report["claims"]
    counts = collections.Counter()
    for key, n in c["verdictCounts"].items():
        counts[key.split("|", 1)[1]] += n
    total = sum(counts.values())
    graded = [(cell, arm, s["accuracy"]) for cell, arms in report["cells"].items() for arm, s in arms.items()]
    imperfect = [f"{arm} {cell} ({a['tasksPassed']}/{a['tasks']} tasks, {a['itemsPassed']}/{a['items']} items)" for cell, arm, a in graded
                 if a["tasks"] and a["tasksPassed"] < a["tasks"]]
    lines = ["## What can be claimed", ""]
    text = (f"Of {total} paired comparisons against `{report['baseline']}` (cost and wall-clock, per cell and arm), "
            f"{counts[LOWER]} have a 95% interval wholly below 1.0, {counts[HIGHER]} wholly above 1.0, {counts[NOT_DISTINGUISHABLE]} include 1.0 "
            f"and are not distinguishable, and {counts[SMALL_N]} have fewer than {MIN_PAIRS_FOR_INTERVAL} pairs (ratios shown, no interval; nothing is claimed). "
            "Intervals resample instances and say nothing about other task designs, models or load levels; reruns are excluded from timing. "
            + ("Accuracy differs between arms in " + str(len(imperfect)) + " arm-cell(s) (listed in section 8); with n this small a failed task is an observation, not a rate."
               if imperfect else "Every graded task passed in every arm-cell present." if graded else "No graded records yet."))
    lines += [text, ""]
    if c["distinguishable"]:
        lines += ["Distinguishable from the baseline:"] + [f"- {claim_text(x)}" for x in c["distinguishable"]] + [""]
    if c["scalingDistinguishable"]:
        lines += ["Scaling between adjacent k values distinguishable from 1.0:"] + [f"- {claim_text(x)}" for x in c["scalingDistinguishable"]] + [""]
    elif report["scaling"]["rows"]:
        lines += ["No scaling ratio between adjacent k values is distinguishable from 1.0 (or has enough pairs)."]
    pv = c["armVsArmVerdictCounts"]
    if pv:
        lines += ["", f"Arm versus arm (section 9), {sum(pv.values())} comparisons: {pv.get(LOWER, 0)} wholly below 1.0, {pv.get(HIGHER, 0)} wholly above, "
                  f"{pv.get(NOT_DISTINGUISHABLE, 0)} not distinguishable, {pv.get(SMALL_N, 0)} with fewer than {MIN_PAIRS_FOR_INTERVAL} pairs."]
        lines += [f"- {claim_text(x)}" for x in c["armVsArmDistinguishable"]]
    return lines


def render(report: dict) -> str:
    cells_present = sum(len(arms) for arms in report["cells"].values())
    lines = [f"# Fan-out analysis: {report['dir']}", "",
             f"Baseline arm `{report['baseline']}`; {cells_present} arm-cell groups with records.", ""]
    for section in (render_health(report["health"]), render_cells(report["cells"]), render_paired(report["paired"]),
                    render_scaling(report["scaling"]), render_pattern(report["pattern"]), render_anatomy(report["anatomy"]),
                    render_mixed(report["mixed"]), render_failures(report["failures"]), render_arm_vs_arm(report["armVsArm"]),
                    render_thresholds(report["thresholds"]), render_claims(report)):
        lines += section + [""]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--json")
    ap.add_argument("--md")
    ap.add_argument("--baseline", default=DEFAULT_BASELINE)
    args = ap.parse_args(argv)
    run_dir = pathlib.Path(args.dir)
    if not run_dir.is_dir():
        print(f"no such directory: {run_dir}", file=sys.stderr)
        return 1
    report = analyze(run_dir, args.baseline)
    markdown = render(report)
    sys.stdout.write(markdown)
    if args.md:
        pathlib.Path(args.md).write_text(markdown)
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(report, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
