"""Summarise logsession / uploadsession records per arm and model.

  python -m analysis.newfamilies results/logsession/claude-sonnet-5-5/*.jsonl

Per arm: turns correct, sessions fully correct, mean $ / output tokens / model calls
per session, peak prompt (max over sessions), median session seconds, accuracy by
turn type, the share of replies with an explicit `Answer:` line, and tool use.
"""

import collections
import json
import pathlib
import statistics
import sys


def load(paths: list[str]) -> list[dict]:
    recs = []
    for p in paths:
        if p.endswith(".warmup.jsonl") or "/tap-" in p or not p.endswith(".jsonl"):
            continue
        for line in pathlib.Path(p).read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("dataset") in ("logsession", "uploadsession") and r.get("repeat", 0) >= 0:
                    recs.append(r)
    return recs


def summarize(recs: list[dict]) -> dict:
    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for r in recs:
        groups[f"{r['dataset']}|{r['taskId']}|{r['arm']}|{r['model']}"].append(r)
    out = {}
    for key, rs in sorted(groups.items()):
        n_turns = len(rs[0]["grade"]["turns"])
        types: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
        answer_lines = 0
        tools: collections.Counter = collections.Counter()
        for r in rs:
            for t in r["grade"]["turns"]:
                types[t["type"]][0] += bool(t["pass"])
                types[t["type"]][1] += 1
                answer_lines += bool(t.get("answerLine"))
            tools.update(r.get("toolCallsByName") or {})
        out[key] = {
            "sessions": len(rs),
            "statuses": dict(collections.Counter(r["status"] for r in rs)),
            "turnsCorrect": f"{sum(r['grade']['turnsPassed'] for r in rs)}/{n_turns * len(rs)}",
            "sessionsAllCorrect": sum(bool(r["grade"]["pass"]) for r in rs),
            "costPerSession": round(statistics.mean(r["usage"]["costUsd"] or 0 for r in rs), 4),
            "costRange": [round(min(r["usage"]["costUsd"] or 0 for r in rs), 4),
                          round(max(r["usage"]["costUsd"] or 0 for r in rs), 4)],
            "outputPerSession": round(statistics.mean(r["usage"]["output"] for r in rs)),
            "callsPerSession": round(statistics.mean(r["usage"]["llmCalls"] for r in rs), 1),
            "peakPrompt": max(r["usage"]["peakPrompt"] for r in rs),
            "medianSeconds": round(statistics.median(r["seconds"] for r in rs), 1),
            "byType": {k: f"{p}/{n}" for k, (p, n) in sorted(types.items())},
            "answerLineShare": round(answer_lines / (n_turns * len(rs)), 3),
            "toolCallsPerSession": {k: round(v / len(rs), 1) for k, v in tools.most_common()},
            "peakPromptByTurn": [round(statistics.mean(u[i]["peakPrompt"] for u in [r["turnUsage"] for r in rs]
                                                       if i < len(u)))
                                 for i in range(max(len(r.get("turnUsage") or []) for r in rs))],
        }
    return out


def main() -> None:
    print(json.dumps(summarize(load(sys.argv[1:])), indent=1))


if __name__ == "__main__":
    main()
