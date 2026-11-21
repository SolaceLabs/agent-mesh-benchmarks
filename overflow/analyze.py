"""Summarise overflow runs per arm: accuracy on recent vs early-reference turns,
cost, output, calls, peak prompt, compaction events and window rejections.

  python -m overflow.analyze results/overflow/claude-sonnet-5-5 [--set all]

Reads <dir>/<arm>-<set>.jsonl, <dir>/tap-<arm>.jsonl and the window tap's sidecar
<dir>/tap-<arm>.window.jsonl. Repeats of one arm run one after another, so an
attempt's requests are the ones inside its time window.
"""

import argparse
import json
import pathlib
import statistics

from overflow.grade import grade
from overflow.specs import load as load_specs


def load(path: pathlib.Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


def prompt_of(t: dict) -> int:
    u = t.get("usage") or {}
    return sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def attempt_row(spec: dict, rec: dict, taps: list[dict], side: list[dict], nxt: float | None) -> dict:
    lo, hi = rec["startedAt"] - 2, rec["startedAt"] + rec["seconds"] + 5
    if nxt is not None:
        hi = min(hi, nxt)
    calls = [t for t in taps if lo <= t["ts"] < hi]
    reqs = [s for s in side if lo <= s["ts"] < hi]
    g = grade(spec, rec["turns"], {})  # re-graded with the current grader, not the stored grade
    ok =[t for t in calls if t.get("status") == 200]
    empty = sum(1 for t in rec["turns"] if not t["text"].strip())
    return {
        "repeat": rec["repeat"], "status": rec["status"], "error": (rec.get("error") or "")[:160],
        "turnsRun": len(rec["turns"]), "turnsPassed": g["turnsPassed"], "turnsTotal": len(g["turns"]),
        "recent": g["recent"], "early": g["early"], "byType": g["byType"],
        "cost": rec["usage"]["costUsd"] or 0, "output": rec["usage"]["output"], "llmCalls": rec["usage"]["llmCalls"],
        "peakPrompt": max((prompt_of(t) for t in ok), default=0), "medianPrompt": rec["usage"]["medianPrompt"],
        "summarizations": sum(1 for s in reqs if s["summarizer"]),
        "windowRejections": sum(1 for s in reqs if s["rejected"]),
        "otherHttpErrors": sum(1 for t in calls if t.get("status") not in (200, 400)),
        "emptyReplies": empty, "seconds": rec["seconds"],
        "promptByTurn": [u["peakPrompt"] for u in rec.get("turnUsage") or []],
        "failedTurns": [i + 1 for i, t in enumerate(g["turns"]) if not t["pass"]],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--set", default="all")
    ap.add_argument("--by-turn", action="store_true")
    args = ap.parse_args()
    d = pathlib.Path(args.dir)
    out = {}
    for rec_path in sorted(p for p in d.glob(f"*-{args.set}.jsonl") if not p.name.startswith("tap-")):
        arm = rec_path.name[: -len(f"-{args.set}.jsonl")]
        recs = sorted(load(rec_path), key=lambda r: r["startedAt"])
        taps, side = load(d / f"tap-{arm}.jsonl"), load(d / f"tap-{arm}.window.jsonl")
        spec = load_specs(args.set, "sam")[0]
        rows = [attempt_row(spec, r, taps, side, n) for r, n in zip(recs, [r["startedAt"] for r in recs[1:]] + [None])]
        if not rows:
            continue
        tot = lambda k: [sum(r[k][0] for r in rows), sum(r[k][1] for r in rows)]  # noqa: E731
        types: dict[str, list[int]] = {}
        for r in rows:
            for k, v in r["byType"].items():
                types.setdefault(k, [0, 0])
                types[k][0] += v["passed"]
                types[k][1] += v["total"]
        out[arm] = {
            "attempts": len(rows), "statuses": [r["status"] for r in rows],
            "turnAccuracy": f"{sum(r['turnsPassed'] for r in rows)}/{sum(r['turnsTotal'] for r in rows)}",
            "recent": "{}/{}".format(*tot("recent")), "early": "{}/{}".format(*tot("early")),
            "byType": {k: f"{p}/{n}" for k, (p, n) in sorted(types.items())},
            "costPerSession": round(statistics.mean(r["cost"] for r in rows), 4),
            "outputPerSession": round(statistics.mean(r["output"] for r in rows)),
            "llmCallsPerSession": round(statistics.mean(r["llmCalls"] for r in rows), 1),
            "peakPrompt": max(r["peakPrompt"] for r in rows),
            "medianPrompt": round(statistics.median(r["medianPrompt"] for r in rows)),
            "summarizationsPerSession": [r["summarizations"] for r in rows],
            "windowRejectionsPerSession": [r["windowRejections"] for r in rows],
            "otherHttpErrors": sum(r["otherHttpErrors"] for r in rows),
            "emptyReplies": sum(r["emptyReplies"] for r in rows),
            "secondsPerSession": round(statistics.mean(r["seconds"] for r in rows)),
            "failedTurns": [r["failedTurns"] for r in rows],
            "errors": [r["error"] for r in rows if r["error"]],
        }
        if args.by_turn:
            out[arm]["promptByTurn"] = [r["promptByTurn"] for r in rows]
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
