"""Summarise long-session records: accuracy by turn type and by position, and how
prompt size and cost grow over the conversation.

  python -m analysis.longsession results/longsession/claude-sonnet-5-5/*.jsonl
"""

import json
import pathlib
import statistics
import sys
from collections import defaultdict

BUCKET = 10


def load(paths: list[str]) -> list[dict]:
    recs = []
    for p in paths:
        if p.endswith(".warmup.jsonl") or "/tap-" in p:
            continue
        for line in pathlib.Path(p).read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("dataset") == "longsession" and r.get("repeat", 0) >= 0:
                    recs.append(r)
    return recs


def summarize(recs: list[dict]) -> dict:
    out = {}
    by_arm: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        by_arm[f"{r['arm']}|{r['taskId']}"].append(r)
    for key, rs in sorted(by_arm.items()):
        types: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        buckets: dict[int, list[int]] = defaultdict(lambda: [0, 0])
        prompt_by_turn: dict[int, list[int]] = defaultdict(list)
        cost_by_turn: dict[int, list[float]] = defaultdict(list)
        for r in rs:
            for i, t in enumerate(r["grade"]["turns"]):
                types[t["type"]][0] += bool(t["pass"])
                types[t["type"]][1] += 1
                buckets[i // BUCKET][0] += bool(t["pass"])
                buckets[i // BUCKET][1] += 1
            for i, u in enumerate(r.get("turnUsage") or []):
                prompt_by_turn[i].append(u["peakPrompt"])
                cost_by_turn[i].append(u["costUsd"] or 0.0)
        n_turns = len(rs[0]["grade"]["turns"])
        out[key] = {
            "attempts": len(rs),
            "statuses": sorted({r["status"] for r in rs}),
            "turnAccuracy": round(sum(r["grade"]["turnsPassed"] for r in rs) / (n_turns * len(rs)), 4),
            "byType": {k: f"{p}/{n}" for k, (p, n) in sorted(types.items())},
            "byPosition": {f"{b * BUCKET + 1}-{min(n_turns, (b + 1) * BUCKET)}": f"{p}/{n}"
                           for b, (p, n) in sorted(buckets.items())},
            "costPerSession": round(statistics.mean(r["usage"]["costUsd"] or 0 for r in rs), 4),
            "outputPerSession": round(statistics.mean(r["usage"]["output"] for r in rs)),
            "llmCallsPerSession": round(statistics.mean(r["usage"]["llmCalls"] for r in rs), 1),
            "peakPrompt": max(r["usage"]["peakPrompt"] for r in rs),
            "secondsPerSession": round(statistics.mean(r["seconds"] for r in rs), 1),
            "peakPromptByTurn": [round(statistics.mean(v)) for _, v in sorted(prompt_by_turn.items())],
            "costByTurn": [round(statistics.mean(v), 4) for _, v in sorted(cost_by_turn.items())],
        }
    return out


def main() -> None:
    print(json.dumps(summarize(load(sys.argv[1:])), indent=1))


if __name__ == "__main__":
    main()
