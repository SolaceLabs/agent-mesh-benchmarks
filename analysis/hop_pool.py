"""Pool the multi-hop runs by build and split the chain arms' cost by tier.

  python -m analysis.hop_pool
"""

import json
import pathlib
import statistics

from analysis.hopsession import tier, usage
from common.pricing import call_cost

ROOT = pathlib.Path(__file__).resolve().parents[1] / "results"
MODEL = "claude-sonnet-5-5"
GROUPS = {
    "sam-api": [("hopsession", "sam-api")],
    "da-stock": [("hopsession", "da-stock")],
    "sam-chain main": [("hopsession", "sam-chain")],
    "sam-chain fix": [("hopfix", "sam-chain"), ("hopfix2", "sam-chain")],
    "da-chain": [("hopsession", "da-chain"), ("hopfix", "da-chain"), ("hopfix2", "da-chain")],
}


def main() -> None:
    for name, sources in GROUPS.items():
        costs, tiers, sessions = [], {}, 0
        for run, arm in sources:
            base = ROOT / run / MODEL
            recs = [json.loads(l) for l in (base / f"{arm}-all.jsonl").read_text().splitlines() if l.strip()]
            recs = [r for r in recs if r["repeat"] >= 0]
            ok = [r for r in recs if r["status"] == "ok"]
            costs += [r["usage"]["costUsd"] for r in ok]
            # Tier sums need every session in the tap to be a counted one.
            if "chain" in arm and len(ok) == len(recs):
                sessions += len(recs)
                for line in (base / f"tap-{arm}.jsonl").read_text().splitlines():
                    call = json.loads(line) if line.strip() else {}
                    if call.get("usage"):
                        tiers.setdefault(tier(call), []).append(call)
        costs.sort()
        print(f"{name:15s} n={len(costs)} $ median {statistics.median(costs):.2f} mean {statistics.mean(costs):.2f}"
              f" range {costs[0]:.2f}-{costs[-1]:.2f}")
        for k in ("orchestrator", "lead", "analyst"):
            calls = tiers.get(k)
            if not calls:
                continue
            us = [usage(c) for c in calls]
            print(f"   {k:12s} $/session {sum(call_cost(MODEL, u) for u in us) / sessions:.3f}"
                  f"  cache write/session {sum(u.cache_write for u in us) / sessions:,.0f}"
                  f"  median prompt {statistics.median(u.prompt for u in us):,.0f}  (sessions {sessions})")


if __name__ == "__main__":
    main()
