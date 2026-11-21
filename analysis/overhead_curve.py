"""Scaling curve from the production-style overhead runs (overhead/prod/out/<fw><tag>.duration.jsonl).

  python -m analysis.overhead_curve --tag=-clean
  python -m analysis.overhead_curve --tag=-clean --tag-da=-clean-stream   # Deep Agents streaming

One line per framework and concurrency level: the median over repetitions, with the range, of
steady-state turns per second, median and p95 turn time, app CPU per turn, app cores busy, infra
CPU per turn and peak memory. A run is flagged noisy when the broker logged a latency warning in
its window, an infra, mock or driver container was CPU-throttled for more than 1 s of it, the
host load average was above 20, or no turn finished in the window.
"""

import argparse
import json
import pathlib
import statistics as st

OUT = pathlib.Path(__file__).resolve().parent.parent / "overhead" / "prod" / "out"
NAMES = {"sam": "Agent Mesh", "da": "Deep Agents", "adk": "Google ADK", "maf": "Microsoft Agent Framework",
         "strands": "Strands Agents"}


def noisy(r: dict) -> bool:
    """Disturbed by something other than the framework under test. An app throttled at its own
    CPU cap is the measurement (a CPU-bound app), not noise, so only infra, mock and driver count."""
    thr = [v for k, v in (r.get("throttledS") or {}).items() if k != r["framework"] and v == v]
    return (bool(r.get("brokerLatencyEvents")) or any(v > 1 for v in thr)
            or (r.get("hostLoad1m") or 0) > 20 or not r.get("turnsInWindow"))


def span(xs: list[float], fmt: str = "{:.0f}") -> str:
    xs = [x for x in xs if x is not None]
    if not xs:
        return "-"
    m = st.median(xs)
    return fmt.format(m) if len(xs) == 1 or min(xs) == max(xs) else f"{fmt.format(m)} ({fmt.format(min(xs))}–{fmt.format(max(xs))})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="-curve")
    ap.add_argument("--tag-da", help="read Deep Agents rows from this tag instead, e.g. -clean-stream")
    ap.add_argument("--tags", help="per-framework tags, e.g. sam=-aws,da=-aws,adk=-aws1110,maf=-aws1110 "
                                   "(frameworks measured in different sessions; say so wherever the table goes)")
    ap.add_argument("--dir", help="results directory (default overhead/prod/out)")
    ap.add_argument("--keep-noisy", action="store_true")
    args = ap.parse_args()
    out = pathlib.Path(args.dir) if args.dir else OUT
    tags = dict(kv.split("=", 1) for kv in args.tags.split(",")) if args.tags else {}
    rows = {}
    for fw in NAMES:
        if tags and fw not in tags:
            continue
        tag = tags.get(fw) or (args.tag_da if fw == "da" and args.tag_da else args.tag)
        path = out / f"{fw}{tag}.duration.jsonl"
        if path.exists():
            rows[fw] = [json.loads(l) for l in path.open()]
    print("| Sessions | Framework | Turns/s | Median turn (s) | p95 turn (s) | App CPU ms/turn | App cores | "
          "Infra CPU ms/turn | Peak MB | Runs (noisy) |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    levels = sorted({r["concurrency"] for rs in rows.values() for r in rs})
    for level in levels:
        for fw, rs in rows.items():
            at = [r for r in rs if r["concurrency"] == level]
            bad = [r for r in at if noisy(r)]
            use = at if args.keep_noisy else [r for r in at if not noisy(r)] or at
            infra = [sum(r["infraCpuMsPerTurn"].values()) for r in use if r.get("infraCpuMsPerTurn")]
            print(f"| {level} | {NAMES[fw]} | {span([r['turnsPerSecond'] for r in use])} | "
                  f"{span([r['turnP50'] for r in use], '{:.2f}')} | {span([r['turnP95'] for r in use], '{:.2f}')} | "
                  f"{span([r['appCpuMsPerTurn'] for r in use], '{:.1f}')} | {span([r['appCoresBusy'] for r in use], '{:.2f}')} | "
                  f"{span(infra, '{:.1f}')} | {span([r['appPeakMB'] for r in use])} | {len(at)} ({len(bad)}) |")


if __name__ == "__main__":
    main()
