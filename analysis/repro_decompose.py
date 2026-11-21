"""For each row where the reproduction disagrees with the published run: which side's cost moved,
and which token component moved it. Mean per run of calls, uncached input, cache reads, cache
writes, output tokens and cost, published against reproduced.

  python -m analysis.repro_decompose --published <published results dir> [--repro results]
"""

import argparse
import json
import pathlib
import statistics as st

S, H = "claude-sonnet-5-5", "claude-haiku-5-5"
FIELDS = ("llmCalls", "uncachedInput", "cacheRead", "cacheWrite", "output", "costUsd")
# row, model, dataset filter, (published AM, published DA), (reproduced AM, reproduced DA)
ROWS = [
    ("DABstep, 100 hard", S, "dabstep", ("m1104-dabstep/{m}/sam-main1104.jsonl", "da734-dabstep/{m}/da-stock.jsonl"),
     ("repro-dabstep/{m}/sam-2588.jsonl", "repro-dabstep/{m}/da-stock.jsonl")),
    ("DABstep pilot", H, "dabstep", ("m1104-haiku-pilot/{m}/sam-main1104.jsonl", "da734-dabstep-pilot/{m}/da-stock.jsonl"),
     ("repro-dabstep-pilot/{m}/sam-2588.jsonl", "repro-dabstep-pilot/{m}/da-stock.jsonl")),
    ("File uploads", S, None, ("uploadsession/{m}/sam-all.jsonl", "da734-uploadsession/{m}/da-stock-all.jsonl"),
     ("repro-uploadsession/{m}/sam-all.jsonl", "repro-uploadsession/{m}/da-stock-all.jsonl")),
    ("File uploads", H, None, ("uploadsession/{m}/sam-all.jsonl", "da734-uploadsession/{m}/da-stock-all.jsonl"),
     ("repro-uploadsession/{m}/sam-all.jsonl", "repro-uploadsession/{m}/da-stock-all.jsonl")),
    ("80 tools", S, None, ("manytools/{m}/sam-all-all.jsonl", "manytools/{m}/da-stock-all.jsonl"),
     ("repro-manytools/{m}/sam-all-all.jsonl", "repro-manytools/{m}/da-stock-all.jsonl")),
    ("80 tools, skills", S, None, ("manytools/{m}/sam-skills-all.jsonl", "manytools/{m}/da-skills-all.jsonl"),
     ("repro-manytools/{m}/sam-skills-all.jsonl", "repro-manytools/{m}/da-skills-all.jsonl")),
    ("Monitor, one session", S, None, ("m1104-feed/{m}/sam-main.jsonl", "feed/{m}/da-stock.jsonl"),
     ("repro-feed/{m}/sam-main.jsonl", "repro-feed/{m}/da-stock.jsonl")),
    ("Monitor, fresh each hour", H, None, ("m1104-feed-fresh/{m}/sam-main-fresh.jsonl", "feed/{m}/da-stock-fresh.jsonl"),
     ("repro-feed/{m}/sam-main-fresh.jsonl", "repro-feed/{m}/da-stock-fresh.jsonl")),
    ("Ticket routing, agent", S, None, ("triage/{m}/sam-lean.jsonl", "triage/{m}/da-stock.jsonl"),
     ("repro-triage/{m}/sam-lean.jsonl", "repro-triage/{m}/da-stock.jsonl")),
    ("Orders API", S, None, ("m1104-api/{m}/sam-api-all.jsonl", "apisession/{m}/da-stock-all.jsonl"),
     ("repro-api/{m}/sam-api-all.jsonl", "repro-api/{m}/da-stock-all.jsonl")),
]


def means(path: pathlib.Path, dataset):
    rs = [json.loads(x) for x in path.open() if x.strip()]
    if dataset:
        rs = [r for r in rs if r.get("dataset") == dataset]
    return {f: st.mean(r["usage"].get(f) or 0 for r in rs) for f in FIELDS}, len(rs)


def fmt(m: dict) -> str:
    return (f"calls {m['llmCalls']:6.1f}  unc {m['uncachedInput']:8.0f}  read {m['cacheRead']:9.0f}  "
            f"write {m['cacheWrite']:8.0f}  out {m['output']:7.0f}  ${m['costUsd']:.4f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--published", required=True, type=pathlib.Path)
    ap.add_argument("--repro", default=pathlib.Path(__file__).resolve().parent.parent / "results", type=pathlib.Path)
    args = ap.parse_args()
    for name, model, ds, pub, rep in ROWS:
        print(f"\n== {name}, {'Sonnet' if model == S else 'Haiku'}")
        for side, (pa, ra) in (("Agent Mesh ", (pub[0], rep[0])), ("Deep Agents", (pub[1], rep[1]))):
            (p, pn), (r, rn) = means(args.published / pa.format(m=model), ds), means(args.repro / ra.format(m=model), ds)
            print(f"  {side} published  n={pn:<3} {fmt(p)}")
            print(f"  {side} reproduced n={rn:<3} {fmt(r)}   cost {100 * (r['costUsd'] / p['costUsd'] - 1):+.0f}%")


if __name__ == "__main__":
    main()
