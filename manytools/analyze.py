"""Summarise many-tools runs per arm: accuracy, route quality from the tap trace,
prompt size (first call and median), cost and calls.

  python -m manytools.analyze results/manytools/claude-sonnet-5-5 [--set all]

Reads <dir>/<arm>-<set>.jsonl and <dir>/tap-<arm>.jsonl. Attempts run one at a
time per arm, so an attempt's calls are the tap records inside its window.
"""

import argparse
import json
import pathlib
import statistics

from analysis.behaviour import calls_for
from datasets_registry import load_specs
from manytools.grade import grade, grade_trace  # re-graded with the current grader, not the stored grade


def prompt_of(tap: dict) -> int:
    u = tap.get("usage") or {}
    return (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)


def arm_rows(rec_path: pathlib.Path, tap_path: pathlib.Path, specs: dict) -> list[dict]:
    recs = sorted((json.loads(l) for l in rec_path.read_text().splitlines() if l.strip()), key=lambda r: r["startedAt"])
    taps = [json.loads(l) for l in tap_path.read_text().splitlines() if l.strip()] if tap_path.exists() else []
    rows = []
    for rec, nxt in zip(recs, [r["startedAt"] for r in recs[1:]] + [None]):
        calls = [c for c in calls_for(rec, taps, nxt) if c.get("status") == 200]
        trace = grade_trace(specs[rec["taskId"]], calls)
        prompts = [prompt_of(c) for c in calls]
        rows.append({"taskId": rec["taskId"], "repeat": rec["repeat"], "status": rec["status"],
                     "pass": bool(grade(specs[rec["taskId"]], rec["turns"], {})["pass"]), **trace, "usage": rec["usage"],
                     "firstPrompt": prompts[0] if prompts else None, "tapCalls": len(calls),
                     "toolsOnFirstCall": calls[0].get("tools") if calls else None,
                     "toolsOnLastCall": calls[-1].get("tools") if calls else None})
    return rows


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    med = lambda xs: statistics.median(xs) if xs else None  # noqa: E731
    return {
        "attempts": n,
        "accuracy": f"{sum(r['pass'] for r in rows)}/{n}",
        "requiredCallsMet": f"{sum(r['requiredCallsMet'] for r in rows)}/{n}",
        "statuses": {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})},
        "wrongToolCalls": sum(r["wrongToolCalls"] for r in rows),
        "attemptsWithWrongTool": sum(r["wrongToolCalls"] > 0 for r in rows),
        "failedDomainCalls": sum(r["failedDomainCalls"] for r in rows),
        "domainCallsPerAttempt": round(statistics.mean(r["domainCalls"] for r in rows), 2),
        "frameworkCallsPerAttempt": round(statistics.mean(r["frameworkCalls"] for r in rows), 2),
        "frameworkTools": sorted({t for r in rows for t in r["frameworkTools"]}),
        "llmCallsPerAttempt": round(statistics.mean(r["usage"]["llmCalls"] for r in rows), 2),
        "costTotal": round(sum(r["usage"]["costUsd"] or 0 for r in rows), 4),
        "costPerAttempt": round(statistics.mean(r["usage"]["costUsd"] or 0 for r in rows), 5),
        "outputTotal": sum(r["usage"]["output"] for r in rows),
        "firstCallPromptMedian": med([r["firstPrompt"] for r in rows if r["firstPrompt"]]),
        "medianPromptMedian": med([r["usage"]["medianPrompt"] for r in rows]),
        "peakPrompt": max(r["usage"]["peakPrompt"] for r in rows),
        "promptTokensTotal": sum(r["usage"]["promptTotal"] for r in rows),
        "toolsOnFirstCall": med([r["toolsOnFirstCall"] for r in rows if r["toolsOnFirstCall"] is not None]),
        "toolsOnLastCall": med([r["toolsOnLastCall"] for r in rows if r["toolsOnLastCall"] is not None]),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--set", default="all")
    ap.add_argument("--tasks", action="store_true", help="also print per-task pass counts")
    args = ap.parse_args()
    d = pathlib.Path(args.dir)
    specs = {s["taskId"]: s for s in load_specs("manytools", "all", "sam")}
    out = {}
    for rec_path in sorted(p for p in d.glob(f"*-{args.set}.jsonl") if not p.name.startswith("tap-")):
        arm = rec_path.name[: -len(f"-{args.set}.jsonl")]
        rows = arm_rows(rec_path, d / f"tap-{arm}.jsonl", specs)
        if not rows:
            continue
        out[arm] = summarize(rows)
        if args.tasks:
            per = {}
            for r in rows:
                per.setdefault(r["taskId"], []).append(("P" if r["pass"] else "F") + ("" if r["requiredCallsMet"] else "r")
                                                       + (f"w{r['wrongToolCalls']}" if r["wrongToolCalls"] else ""))
            out[arm]["perTask"] = {k: " ".join(v) for k, v in sorted(per.items())}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
