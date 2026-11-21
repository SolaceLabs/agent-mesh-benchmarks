"""Published against reproduced: Agent Mesh's mean cost per run as a multiple of Deep Agents', and
each side's pass rate, for every cost row of the post.

  python -m analysis.repro_compare --published <dir of the published results> [--repro results]

The published records are the raw results of the original runs (the published-runs-2026-11 release
asset of this repository). The reproduction is scripts/reproduce_cost.sh: Agent Mesh from release
2.588.1 and Deep Agents 0.7.34, straight to the Anthropic API.
"""

import argparse
import json
import pathlib
import statistics as st

from analysis.feed import JEV_PER_DECISION

S, H = "claude-sonnet-5-5", "claude-haiku-5-5"

# row, model, published (Agent Mesh, Deep Agents), reproduced (Agent Mesh, Deep Agents), dataset, task filter
ROWS = [
    ("Tables, 28 tasks", S, ("m1104-sample/{m}/sam-main1104.jsonl", "sample/{m}/da-stock.jsonl"),
     ("repro-tables/{m}/sam-2588.jsonl", "repro-tables/{m}/da-stock.jsonl"), "deliverables", None),
    ("DABstep, 100 hard", S, ("m1104-dabstep/{m}/sam-main1104.jsonl", "da734-dabstep/{m}/da-stock.jsonl"),
     ("repro-dabstep/{m}/sam-2588.jsonl", "repro-dabstep/{m}/da-stock.jsonl"), "dabstep", None),
    ("DABstep pilot", H, ("m1104-haiku-pilot/{m}/sam-main1104.jsonl", "da734-dabstep-pilot/{m}/da-stock.jsonl"),
     ("repro-dabstep-pilot/{m}/sam-2588.jsonl", "repro-dabstep-pilot/{m}/da-stock.jsonl"), "dabstep", None),
    ("40-turn sessions, smaller tables", S, ("m1104-longsession/{m}/sam-all.jsonl", "da734-longsession/{m}/da-stock-all.jsonl"),
     ("repro-longsession/{m}/sam-all.jsonl", "repro-longsession/{m}/da-stock-all.jsonl"), None, "std"),
    ("40-turn sessions, wide tables", S, ("m1104-longsession/{m}/sam-all.jsonl", "da734-longsession/{m}/da-stock-all.jsonl"),
     ("repro-longsession/{m}/sam-all.jsonl", "repro-longsession/{m}/da-stock-all.jsonl"), None, "wide"),
    ("40-turn sessions", H, ("m1104-haiku-long/{m}/sam-all.jsonl", "da734-longsession/{m}/da-stock-all.jsonl"),
     ("repro-longsession/{m}/sam-all.jsonl", "repro-longsession/{m}/da-stock-all.jsonl"), None, None),
]
for model in (S, H):
    ROWS += [
        ("18-turn log investigation", model, ("logsession/{m}/sam-log-all.jsonl", "da734-logsession/{m}/da-stock-all.jsonl"),
         ("repro-logsession/{m}/sam-log-all.jsonl", "repro-logsession/{m}/da-stock-all.jsonl"), None, None),
        ("15-turn file uploads", model, ("uploadsession/{m}/sam-all.jsonl", "da734-uploadsession/{m}/da-stock-all.jsonl"),
         ("repro-uploadsession/{m}/sam-all.jsonl", "repro-uploadsession/{m}/da-stock-all.jsonl"), None, None),
        ("46-turn incident", model, ("overflow/{m}/sam-all.jsonl", "da734-overflow/{m}/da-stock-all.jsonl"),
         ("repro-overflow/{m}/sam-all.jsonl", "repro-overflow/{m}/da-stock-all.jsonl"), None, None),
        ("80 tools", model, ("manytools/{m}/sam-all-all.jsonl", "manytools/{m}/da-stock-all.jsonl"),
         ("repro-manytools/{m}/sam-all-all.jsonl", "repro-manytools/{m}/da-stock-all.jsonl"), None, None),
        ("80 tools, skills on both", model, ("manytools/{m}/sam-skills-all.jsonl", "manytools/{m}/da-skills-all.jsonl"),
         ("repro-manytools/{m}/sam-skills-all.jsonl", "repro-manytools/{m}/da-skills-all.jsonl"), None, None),
        ("Monitor, one session vs one thread", model, ("m1104-feed/{m}/sam-main.jsonl", "feed/{m}/da-stock.jsonl"),
         ("repro-feed/{m}/sam-main.jsonl", "repro-feed/{m}/da-stock.jsonl"), None, None),
        ("Monitor, fresh session each hour", model, ("m1104-feed-fresh/{m}/sam-main-fresh.jsonl", "feed/{m}/da-stock-fresh.jsonl"),
         ("repro-feed/{m}/sam-main-fresh.jsonl", "repro-feed/{m}/da-stock-fresh.jsonl"), None, None),
        ("Monitor, workflow vs thread", model, ("m1104-feed/{m}/sam-wf.jsonl", "feed/{m}/da-stock.jsonl"),
         ("repro-feed/{m}/sam-wf.jsonl", "repro-feed/{m}/da-stock.jsonl"), None, None),
    ]
ROWS += [
    ("20-turn orders API", S, ("m1104-api/{m}/sam-api-all.jsonl", "apisession/{m}/da-stock-all.jsonl"),
     ("repro-api/{m}/sam-api-all.jsonl", "repro-api/{m}/da-stock-all.jsonl"), None, None),
    ("Two-level delegation", S, ("m1104-hop/{m}/sam-chain-all.jsonl", "hopsession/{m}/da-chain-all.jsonl"),
     ("repro-hop/{m}/sam-chain-all.jsonl", "repro-hop/{m}/da-chain-all.jsonl"), None, None),
    ("Monitor, decision-node workflow vs thread", S, ("feed/{m}/sam-wf-jev.jsonl", "feed/{m}/da-stock.jsonl"),
     ("repro-feed/{m}/sam-wf-jev.jsonl", "repro-feed/{m}/da-stock.jsonl"), None, None),
    ("Monitor, LangGraph pipeline vs thread", S, ("feed/{m}/lg-pipeline.jsonl", "feed/{m}/da-stock.jsonl"),
     ("repro-feed/{m}/lg-pipeline.jsonl", "repro-feed/{m}/da-stock.jsonl"), None, None),
    ("Ticket routing, decision node vs Deep Agents", S, ("triage/{m}/sam-decision.jsonl", "triage/{m}/da-stock.jsonl"),
     ("repro-triage/{m}/sam-decision.jsonl", "repro-triage/{m}/da-stock.jsonl"), None, None),
    ("Ticket routing, agent vs Deep Agents", S, ("triage/{m}/sam-lean.jsonl", "triage/{m}/da-stock.jsonl"),
     ("repro-triage/{m}/sam-lean.jsonl", "repro-triage/{m}/da-stock.jsonl"), None, None),
]


def passed(r: dict) -> bool:
    g = r.get("grade")
    if isinstance(g, dict):
        return bool(g.get("pass"))
    return bool(g)


def cost(r: dict) -> float:
    """A record's cost. A decision-only record (every call went to the Jev decision model) is priced
    at what OpenRouter billed per decision: the platform ledger prices Jev at the chat model's rates,
    about 90 times too high."""
    models = r.get("observedModel") or []
    if models and all("jev" in m for m in models):
        return r["usage"]["llmCalls"] * JEV_PER_DECISION
    return r["usage"]["costUsd"]


def load(path: pathlib.Path, dataset, task_filter):
    if not path.is_file():
        return None
    rs = [json.loads(x) for x in path.open() if x.strip()]
    if dataset:
        rs = [r for r in rs if r.get("dataset") == dataset]
    if task_filter:
        rs = [r for r in rs if task_filter in r["taskId"]]
    if not rs:
        return None
    return st.mean(cost(r) for r in rs), sum(passed(r) for r in rs) / len(rs), len(rs)


def side(base: pathlib.Path, pair, model, dataset, task_filter):
    am = load(base / pair[0].format(m=model), dataset, task_filter)
    da = load(base / pair[1].format(m=model), dataset, task_filter)
    if not am or not da:
        return None
    return am[0] / da[0], am, da


def fmt(res) -> str:
    if not res:
        return f"{'—':>7} {'':>23}"
    ratio, am, da = res
    shown = f"{ratio:6.4f}" if ratio < 0.01 else f"{ratio:6.3f}" if ratio < 0.1 else f"{ratio:6.2f}"
    return f"{shown}x  AM {am[1]:4.0%} n={am[2]:<3} DA {da[1]:4.0%} n={da[2]:<3}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--published", required=True, type=pathlib.Path)
    ap.add_argument("--repro", default=pathlib.Path(__file__).resolve().parent.parent / "results", type=pathlib.Path)
    args = ap.parse_args()
    print(f"{'row':44} {'model':6} | {'published':40} | {'reproduced (2.588.1, direct API)':40}")
    for name, model, pub, rep, dataset, task_filter in ROWS:
        short = "Sonnet" if model == S else "Haiku"
        print(f"{name:44} {short:6} | {fmt(side(args.published, pub, model, dataset, task_filter)):40} | "
              f"{fmt(side(args.repro, rep, model, dataset, task_filter)):40}")


if __name__ == "__main__":
    main()
