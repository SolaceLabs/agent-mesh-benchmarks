"""Generate the multi-hop delegation family: the API session's 20 turns plus four
large tables, asked of an agent that may sit two delegation hops above the data.

The multi-agent arms chain three agents: an orchestrator the user talks to, a
sales lead it delegates to, and an orders analyst, the only agent with the orders
API. Every API result (up to ~250 KB) lands at the analyst, and every answer
travels back up two hops before the user sees it. The tables (top 40-100
customers) are the large intermediate results: what each hop does with them
(relay a reference, retype the rows, summarise them away) is what this family
measures. Single-agent arms run the same turns, so the price of each hop shows
up directly.

  turn types: the API session's (apisession/gen.py), plus
    table - top K customers by completed revenue for a region and month, in the reply

  python -m hopsession.gen
"""

import json
import pathlib

import numpy as np

from apisession import gen as api_gen
from longsession.gen import MONTH_NAMES, TABLE_ASK, TABLE_REPLY, completed, top_customers

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "hopsession"
SEED = 20261102
TABLE_KS = (40, 60, 80, 100)
# Turn positions (0-based) of the tables in the merged session: one early enough
# that a six-turn smoke run covers it, the rest spread across the session.
TABLE_AT = (2, 8, 14, 20)


def table_turns(rng: np.random.Generator, truth_dir: pathlib.Path) -> list[dict]:
    from apisession.api import orders

    df = completed(orders())
    pairs = [(r, m) for r in api_gen.REGIONS for m in MONTH_NAMES]
    turns = []
    for i, k in enumerate(rng.permutation(TABLE_KS)):
        region, month = pairs[rng.integers(len(pairs))]
        frame = top_customers(df, region, month, int(k))
        truth = truth_dir / f"table{i + 1}.csv"
        frame.to_csv(truth, index=False)
        ask = TABLE_ASK.format(region=region, month_name=MONTH_NAMES[month], k=int(k))
        text = api_gen.LEAD + ask[0].upper() + ask[1:] + TABLE_REPLY.format(k=int(k))
        turns.append({"type": "table", "text": text, "truth": str(truth.relative_to(ROOT)), "key": "customer_id",
                      "k": int(k)})
    return turns


def build() -> list[dict]:
    api_turns = api_gen.build(np.random.default_rng(api_gen.SEED))
    tables = iter(table_turns(np.random.default_rng(SEED), OUT))
    merged, api = [], iter(api_turns)
    for i in range(len(api_turns) + len(TABLE_AT)):
        merged.append(next(tables) if i in TABLE_AT else next(api))
    return merged


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    turns = build()
    task = {"taskId": f"hop-orders-{len(turns)}", "mode": "hopsession", "turns": [t["text"] for t in turns],
            "turnSpecs": [{k: v for k, v in t.items() if k != "text"} for t in turns]}
    (OUT / "tasks.jsonl").write_text(json.dumps(task) + "\n")
    kinds = [str(t["type"]) for t in turns]
    print(task["taskId"], {k: kinds.count(k) for k in sorted(set(kinds))})


if __name__ == "__main__":
    main()
