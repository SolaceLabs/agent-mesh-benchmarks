"""The runtime post's five-framework table, from the runtime harness's duration rows.

  python -m analysis.runtime_table --dir overhead/prod/out/aws-2588 --tags sam=-aws-2588,da=-aws-2588,...

Every figure is the median over the repetitions of one load level: peak turns per second (the
highest level median) and the level it is reached at, the rate at the top level, application and
total CPU milliseconds per turn at 200 users (total adds each framework's database or store and
Agent Mesh's broker), the slowest 5% of turns at 400 users, the application's idle memory and its
peak at the top level.
"""

import argparse
import json
import pathlib
import statistics as st

NAMES = {"sam": "Agent Mesh", "da": "Deep Agents", "adk": "Google ADK", "maf": "Microsoft Agent Framework",
         "strands": "Strands Agents"}


def load(directory: pathlib.Path, fw: str, tag: str) -> dict[int, list[dict]]:
    by_level: dict[int, list[dict]] = {}
    for line in (directory / f"{fw}{tag}.duration.jsonl").open():
        row = json.loads(line)
        if row.get("framework") == fw:
            by_level.setdefault(row["concurrency"], []).append(row)
    return by_level


def median(rows: list[dict], key: str) -> float:
    return st.median(r[key] for r in rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, type=pathlib.Path)
    ap.add_argument("--tags", required=True, help="framework=tag pairs, comma separated")
    ap.add_argument("--cpu-level", type=int, default=200)
    ap.add_argument("--p95-level", type=int, default=400)
    args = ap.parse_args()
    tags = dict(pair.split("=", 1) for pair in args.tags.split(","))
    print(f"{'framework':27} {'peak t/s':>14} {'top t/s':>8} {'app ms':>7} {'total ms':>9} "
          f"{'p95 s':>6} {'idle MB':>8} {'peak MB':>8} {'runs':>5}")
    for fw, tag in tags.items():
        levels = load(args.dir, fw, tag)
        rates = {level: median(rows, "turnsPerSecond") for level, rows in levels.items()}
        peak_level = max(rates, key=rates.get)
        top = max(levels)
        cpu = levels.get(args.cpu_level, [])
        app = median(cpu, "appCpuMsPerTurn") if cpu else float("nan")
        infra = st.median(sum(r["infraCpuMsPerTurn"].values()) for r in cpu) if cpu else float("nan")
        p95 = median(levels[args.p95_level], "turnP95") if args.p95_level in levels else float("nan")
        idle = median(levels[min(levels)], "appIdleMB")
        peak_mb = median(levels[top], "appPeakMB")
        runs = sum(len(rows) for rows in levels.values())
        print(f"{NAMES.get(fw, fw):27} {rates[peak_level]:8.1f} @{peak_level:<4} {rates[top]:8.1f} {app:7.1f} "
              f"{app + infra:9.1f} {p95:6.1f} {idle:8.0f} {peak_mb:8.0f} {runs:5}")


if __name__ == "__main__":
    main()
