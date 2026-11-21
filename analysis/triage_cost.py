"""Ticket routing cost per arm, with the Jev decision model priced as OpenRouter billed it.

  python -m analysis.triage_cost [RESULTS_DIR]   (default: results/repro-triage/claude-sonnet-5-5)

The platform ledger prices each Jev decision at the chat model's rates, about 90 times what
OpenRouter charged. A decision arm's true cost is its Claude calls, priced from the recording
proxy's log, plus one Jev decision per ticket at JEV_PER_DECISION. The decision-only arm makes no
Claude call; the escalating arm sends the tickets the decision model is unsure of to an agent.
"""

import json
import pathlib
import sys

from analysis.feed import JEV_PER_DECISION
from common.pricing import CallUsage, call_cost

MODEL = "claude-sonnet-5-5"
DEFAULT = pathlib.Path(__file__).resolve().parent.parent / "results/repro-triage" / MODEL


def records(d: pathlib.Path, arm: str) -> list[dict]:
    return [json.loads(x) for x in (d / f"{arm}.jsonl").open() if x.strip()]


def claude_cost(d: pathlib.Path, arm: str) -> tuple[float, int]:
    path = d / f"tap-{arm}.jsonl"
    if not path.is_file():
        return 0.0, 0
    total, calls = 0.0, 0
    for line in path.open():
        u = json.loads(line)["usage"]
        total += call_cost(MODEL, CallUsage(u.get("input_tokens", 0), u.get("cache_read_input_tokens", 0),
                                            u.get("cache_creation_input_tokens", 0), u.get("output_tokens", 0)))
        calls += 1
    return total, calls


def main() -> None:
    d = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    da = records(d, "da-stock")
    da_cost = sum(r["usage"]["costUsd"] for r in da)
    print(f"{'arm':24} {'tickets':>7} {'right':>6} {'ledger $':>9} {'true $':>8} {'vs Deep Agents':>15}")
    print(f"{'da-stock':24} {len(da):7d} {sum(r['grade']['pass'] for r in da):6d} {da_cost:9.4f} {da_cost:8.4f} {1:14.3f}x")
    for arm in ("sam-decision", "sam-decision-escalate", "sam-lean"):
        if not (d / f"{arm}.jsonl").is_file():
            continue
        rs = records(d, arm)
        ledger = sum(r["usage"]["costUsd"] for r in rs)
        decisions = sum(1 for r in rs if any("jev" in m for m in r.get("observedModel") or []))
        if decisions:
            claude, _ = claude_cost(d, arm)
            true = claude + decisions * JEV_PER_DECISION
        else:
            true = ledger
        right = sum(r["grade"]["pass"] for r in rs)
        print(f"{arm:24} {len(rs):7d} {right:6d} {ledger:9.4f} {true:8.4f} {true / da_cost:14.3f}x")


if __name__ == "__main__":
    main()
