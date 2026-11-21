"""What the measured per-unit costs mean per month at an example volume.

  python -m analysis.at_scale

Every per-unit cost is the mean over the published runs (the records the blog's ratios use);
volumes are illustrative, 30-day months, Anthropic list prices as metered. Losses are included.
"""

import json
import pathlib
import statistics as st

R = pathlib.Path(__file__).resolve().parent.parent / "results"
S, H = "claude-sonnet-5-5", "claude-haiku-5-5"


def mean_cost(rel: str, dataset: str | None = None, task_filter: str | None = None) -> tuple[float, int]:
    rs = [json.loads(x) for x in (R / rel).open()]
    if dataset:
        rs = [r for r in rs if r.get("dataset") == dataset]
    if task_filter:
        rs = [r for r in rs if task_filter in r["taskId"]]
    return st.mean(r["usage"]["costUsd"] for r in rs), len(rs)


# name, model, unit, units per day, Agent Mesh record, Deep Agents record, dataset, task filter
ROWS = [
    ("Table and report tasks", "Sonnet", "task", 10_000, f"m1104-sample/{S}/sam-main1104.jsonl", "sample/" + S + "/da-stock.jsonl", "deliverables", None),
    ("40-turn analyst session, wide tables", "Sonnet", "session", 1_000, f"m1104-longsession/{S}/sam-all.jsonl", f"da734-longsession/{S}/da-stock-all.jsonl", None, "wide"),
    ("40-turn analyst session, smaller tables", "Sonnet", "session", 1_000, f"m1104-longsession/{S}/sam-all.jsonl", f"da734-longsession/{S}/da-stock-all.jsonl", None, "std"),
    ("40-turn analyst session, both table sizes", "Haiku", "session", 1_000, f"m1104-haiku-long/{H}/sam-all.jsonl", f"da734-longsession/{H}/da-stock-all.jsonl", None, None),
    ("18-turn log investigation", "Sonnet", "session", 1_000, f"logsession/{S}/sam-log-all.jsonl", f"da734-logsession/{S}/da-stock-all.jsonl", None, None),
    ("18-turn log investigation", "Haiku", "session", 1_000, f"logsession/{H}/sam-log-all.jsonl", f"da734-logsession/{H}/da-stock-all.jsonl", None, None),
    ("20-turn orders API session", "Sonnet", "session", 1_000, f"m1104-api/{S}/sam-api-all.jsonl", f"apisession/{S}/da-stock-all.jsonl", None, None),
    ("15-turn file-upload session", "Sonnet", "session", 1_000, f"uploadsession/{S}/sam-all.jsonl", f"da734-uploadsession/{S}/da-stock-all.jsonl", None, None),
    ("80 tools, short task", "Sonnet", "task", 10_000, f"manytools/{S}/sam-all-all.jsonl", f"manytools/{S}/da-stock-all.jsonl", None, None),
]


def main() -> None:
    print(f"{'workload':42} {'model':6} {'volume':>14} | {'AM $/unit':>9} {'DA $/unit':>9} | {'AM $/month':>11} {'DA $/month':>11} {'ratio':>6}")
    for name, model, unit, per_day, am, da, ds, tf in ROWS:
        try:
            a, na = mean_cost(am, ds, tf)
            d, nd = mean_cost(da, ds, tf)
        except FileNotFoundError as e:
            print(f"{name:42} missing {e.filename}")
            continue
        print(f"{name:42} {model:6} {per_day:>8,}/{unit:<5} | {a:9.4f} {d:9.4f} | {a * per_day * 30:11,.0f} {d * per_day * 30:11,.0f} {a / d:6.2f}   (n {na}/{nd})")


if __name__ == "__main__":
    main()
