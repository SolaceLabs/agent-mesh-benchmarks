"""Every figure the runtime post quotes, from the runtime harness's duration rows.

  python -m analysis.runtime_post_figures --dir overhead/prod/out/aws-2588 --tag -aws-2588

Medians over repetitions per load level. Agent Mesh is compared with the four other frameworks.
"""

import argparse
import json
import pathlib
import statistics as st

FWS = ["sam", "maf", "da", "adk", "strands"]
NAMES = {"sam": "Agent Mesh", "da": "Deep Agents", "adk": "Google ADK", "maf": "Microsoft Agent Framework",
         "strands": "Strands Agents"}
STORE = {"sam": ["pg-sam", "solace"], "da": ["pg-da"], "adk": ["pg-adk"], "maf": ["redis-maf"], "strands": ["s3-strands"]}


def load(d: pathlib.Path, fw: str, tag: str):
    by = {}
    for line in (d / f"{fw}{tag}.duration.jsonl").open():
        r = json.loads(line)
        if r["framework"] == fw:
            by.setdefault(r["concurrency"], []).append(r)
    return by


def med(rows, key):
    return st.median(r[key] for r in rows)


def infra(rows, name, key="infraCpuMsPerTurn"):
    return st.median(r[key].get(name, 0) for r in rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, type=pathlib.Path)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    data = {fw: load(a.dir, fw, a.tag) for fw in FWS}
    levels = sorted(data["sam"])

    print("== throughput, turns/s (median per level)")
    for fw in FWS:
        print(f"  {NAMES[fw]:27}", " ".join(f"{lv}:{med(data[fw][lv], 'turnsPerSecond'):.1f}" for lv in levels))
    peak = {fw: max(levels, key=lambda lv: med(data[fw][lv], "turnsPerSecond")) for fw in FWS}
    pv = {fw: med(data[fw][peak[fw]], "turnsPerSecond") for fw in FWS}
    for fw in FWS:
        plateau = [med(data[fw][lv], "turnsPerSecond") for lv in levels if lv >= 100]
        print(f"  {NAMES[fw]:27} peak {pv[fw]:.1f} at {peak[fw]}; from 100 users {min(plateau):.1f}-{max(plateau):.1f}; "
              f"at 600 {med(data[fw][600], 'turnsPerSecond'):.1f}; Agent Mesh peak / this peak {pv['sam'] / pv[fw]:.2f}")

    for lv in (200, 50):
        print(f"\n== CPU per turn at {lv} users, ms (application + stores = total)")
        tot = {}
        for fw in FWS:
            rows = data[fw][lv]
            app = med(rows, "appCpuMsPerTurn")
            parts = {s: infra(rows, s) for s in STORE[fw]}
            tot[fw] = app + sum(parts.values())
            tot_ex = app + sum(v for s, v in parts.items() if s != "s3-strands")
            print(f"  {NAMES[fw]:27} app {app:6.1f}  {parts}  total {tot[fw]:6.1f}  total without S3 {tot_ex:6.1f}")
        app = {fw: med(data[fw][lv], "appCpuMsPerTurn") for fw in FWS}
        ex = {fw: app[fw] + sum(infra(data[fw][lv], s) for s in STORE[fw] if s != "s3-strands") for fw in FWS}
        others = [f for f in FWS if f != "sam"]
        print(f"  app ratio range {min(app[f] / app['sam'] for f in others):.2f}-{max(app[f] / app['sam'] for f in others):.2f}  "
              f"total range without S3 {min(ex[f] / ex['sam'] for f in others):.2f}-{max(ex[f] / ex['sam'] for f in others):.2f}  "
              f"with S3 max {max(tot[f] / tot['sam'] for f in others):.2f}")
        print("  per framework app ratio:", {NAMES[f]: round(app[f] / app["sam"], 2) for f in others})

    print("\n== cores busy (application + stores)")
    for fw in FWS:
        for lv in (peak[fw], 600):
            rows = data[fw][lv]
            cores = med(rows, "appCoresBusy") + sum(infra(rows, s, "infraCoresBusy") for s in STORE[fw])
            s3 = infra(rows, "s3-strands", "infraCoresBusy") if fw == "strands" else 0
            print(f"  {NAMES[fw]:27} at {lv:3}: app {med(rows, 'appCoresBusy'):.2f}  total {cores:.2f}  without S3 {cores - s3:.2f}")
    print("\n== turns/s per busy core (application + stores, S3 excluded)")
    for lv in (200, 300):
        per = {}
        for fw in FWS:
            rows = data[fw][lv]
            cores = med(rows, "appCoresBusy") + sum(infra(rows, s, "infraCoresBusy") for s in STORE[fw] if s != "s3-strands")
            per[fw] = med(rows, "turnsPerSecond") / cores
        best = max((f for f in FWS if f != "sam"), key=per.get)
        print(f"  at {lv}: Agent Mesh {per['sam']:.1f}, best other {NAMES[best]} {per[best]:.1f}, ratio {per['sam'] / per[best]:.2f}")

    print("\n== latency, seconds")
    for fw in FWS:
        r400, r600 = data[fw][400], data[fw][600]
        ratios = [med(data[fw][lv], "turnP95") / med(data[fw][lv], "turnP50") for lv in levels if lv >= 100]
        maxp95 = max(med(data[fw][lv], "turnP95") for lv in levels)
        print(f"  {NAMES[fw]:27} 400: p50 {med(r400, 'turnP50'):.2f} p95 {med(r400, 'turnP95'):.2f} | 600: p50 {med(r600, 'turnP50'):.2f} "
              f"p95 {med(r600, 'turnP95'):.2f} | p95/p50 from 100 users {min(ratios):.1f}-{max(ratios):.1f} | max p95 {maxp95:.1f}")
    print(f"  Agent Mesh at 200 users: {med(data['sam'][200], 'turnsPerSecond'):.1f} turns/s, p50 {med(data['sam'][200], 'turnP50'):.2f} s")

    print("\n== memory, MB (application)")
    for fw in FWS:
        print(f"  {NAMES[fw]:27} idle {med(data[fw][min(levels)], 'appIdleMB'):.0f}  peak at 600 {med(data[fw][600], 'appPeakMB'):.0f}")

    print("\n== total CPU per turn by level, ms (stores included, S3 excluded): is Agent Mesh lowest?")
    for lv in levels:
        tot = {fw: med(data[fw][lv], "appCpuMsPerTurn") + sum(infra(data[fw][lv], s) for s in STORE[fw] if s != "s3-strands")
               for fw in FWS}
        print(f"  {lv:3}: " + "  ".join(f"{NAMES[f].split()[0]} {tot[f]:.1f}" for f in FWS) + f"  lowest {min(tot, key=tot.get)}")


if __name__ == "__main__":
    main()
