"""Summarise the multi-hop family: per arm, accuracy, cost and context; for the
chain arms, which tier (orchestrator, lead, analyst) spent what, from the tap.

  python -m analysis.hopsession results/hopsession/claude-sonnet-5-5
"""

import json
import pathlib
import statistics
import sys

from common.pricing import CallUsage, call_cost

ARMS = ("sam-api", "sam-chain", "da-stock", "da-chain")


def tier(call: dict) -> str:
    """Which agent made a tap call. SAM agents differ by their peer tools, Deep
    Agents ones by the first words of the system prompt (the analyst alone has
    the orders API on both)."""
    names = set(call.get("toolNames") or [])
    head = call.get("systemHead") or ""
    if "list_orders" in names:
        return "analyst"
    if "peer_SalesLead" in names or head.startswith("You are an orchestrator"):
        return "orchestrator"
    if "peer_OrdersAnalyst" in names or head.startswith("You are the sales lead"):
        return "lead"
    return "other"


def usage(call: dict) -> CallUsage:
    u = call["usage"]
    return CallUsage(uncached=u.get("input_tokens") or 0, cache_read=u.get("cache_read_input_tokens") or 0,
                     cache_write=u.get("cache_creation_input_tokens") or 0, output=u.get("output_tokens") or 0)


def main(base: str) -> None:
    out = pathlib.Path(base)
    for arm in ARMS:
        path = out / f"{arm}-all.jsonl"
        if not path.exists():
            continue
        recs = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
        recs = [r for r in recs if r.get("repeat", 0) >= 0]
        med = lambda xs: statistics.median(xs) if xs else 0  # noqa: E731
        print(f"== {arm}: sessions {len(recs)}, status {sorted({r['status'] for r in recs})}")
        print(f"   turns {sum(r['grade']['turnsPassed'] for r in recs)}/{sum(len(r['grade']['turns']) for r in recs)}"
              f"  tables {sum(r['grade']['tablesPassed'] for r in recs)}/{sum(r['grade']['tables'] for r in recs)}"
              f"  $ median {med([r['usage']['costUsd'] for r in recs]):.3f}"
              f"  output {med([r['usage']['output'] for r in recs]):,.0f}"
              f"  peak prompt {med([r['usage']['peakPrompt'] for r in recs]):,.0f}"
              f"  calls {med([r['usage']['llmCalls'] for r in recs]):.0f}"
              f"  seconds {med([r['seconds'] for r in recs]):.0f}")
        tap_path = out / f"tap-{arm}.jsonl"
        if not tap_path.exists() or "chain" not in arm:
            continue
        taps = [json.loads(l) for l in tap_path.read_text().splitlines() if l.strip()]
        taps = [t for t in taps if t.get("usage")]
        by_tier: dict[str, list[dict]] = {}
        for t in taps:
            by_tier.setdefault(tier(t), []).append(t)
        n = len(recs) or 1
        for name in ("orchestrator", "lead", "analyst", "other"):
            calls = by_tier.get(name, [])
            if not calls:
                continue
            us = [usage(c) for c in calls]
            print(f"   {name:12s} calls/session {len(calls) / n:5.1f}  $/session "
                  f"{sum(call_cost(recs[0]['model'], u) for u in us) / n:.3f}  output/session "
                  f"{sum(u.output for u in us) / n:,.0f}  cache write/session {sum(u.cache_write for u in us) / n:,.0f}"
                  f"  median prompt {statistics.median(u.prompt for u in us):,.0f}")


if __name__ == "__main__":
    main(sys.argv[1])
