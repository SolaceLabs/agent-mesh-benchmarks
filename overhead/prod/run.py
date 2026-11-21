"""Production-style overhead test orchestrator (host side).

  python -m overhead.prod.run --frameworks sam,da --levels 1,10,50,100,200,400 --duration 60 --reps 3

Needs the compose stack (overhead/prod/compose.yaml, project "ovh"). Both stacks stay up; at every
level the frameworks take turns, in alternating order per repetition, so slow drift on the host
falls on both. The idle one costs a little CPU, which the idle baseline subtracts. Each row also
records the host load average, cgroup CPU throttling and broker latency warnings in the window,
so runs disturbed by the host can be told apart. Per level and repetition: recreate the framework's
Postgres empty and its app container (fresh process, fresh memory peak), wait for health, warm up one turn, record 10 s of
idle CPU, then run N closed-loop sessions for --duration seconds. Sessions start spread over
--ramp seconds; only turns that finish in the steady-state window [ramp + warm, duration] are
counted, and CPU comes from the cgmon sampler over that same window, minus the idle rate.
Results: out/<framework><tag>.jsonl, plus a per-second timeline per run under out/timeline/.
"""

import argparse
import bisect
import datetime as dt
import json
import math
import os
import pathlib
import statistics as st
import subprocess
import time

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "out"
COMPOSE = ["docker", "compose", "-f", str(HERE / "compose.yaml"), "-p", "ovh"]
INFRA = {"sam": ["pg-sam", "solace"], "da": ["pg-da"], "adk": ["pg-adk"], "maf": ["redis-maf"],
         "strands": ["s3-strands"]}
DATABASE = {"sam": ("pg-sam", "sam"), "da": ("pg-da", "da"), "adk": ("pg-adk", "adk"), "maf": ("redis-maf", None),
            "strands": ("s3-strands", None)}
# How to tell a framework's store is up, when it is not PostgreSQL (those use pg_isready).
STORE_PROBE = {"redis-maf": ["redis-cli", "ping"],
               "s3-strands": ["curl", "-sf", "-o", "/dev/null", "http://127.0.0.1:8333/healthz"]}
HEALTH = {"sam": "http://sam:8800/api/v1/version", "da": "http://da:8000/ok", "adk": "http://adk:8000/ok",
          "maf": "http://maf:8000/ok", "strands": "http://strands:8000/ok"}
SETTLE = {"sam": 45, "da": 15, "adk": 15, "maf": 15, "strands": 15}  # a fresh database: let boot-time background jobs (deferred indexes) finish
WARM_LOAD_S = 15  # unmeasured load at the run's own concurrency before the idle baseline
SESSIONS_PER_DRIVER = 100
MAX_DRIVERS = 8
SPAWN_LEAD_S = 4


def sh(args: list[str], check: bool = True, timeout: float = 900) -> str:
    return subprocess.run(args, check=check, capture_output=True, text=True, timeout=timeout).stdout


def compose(*args: str, check: bool = True, timeout: float = 900) -> str:
    return sh([*COMPOSE, *args], check=check, timeout=timeout)


def container_id(service: str) -> str:
    return compose("ps", "-q", service).strip()[:12]


def mem_mb(service: str, name: str) -> float:
    v = compose("exec", "-T", service, "cat", f"/sys/fs/cgroup/{name}", check=False).strip()
    return int(v) / 1e6 if v.isdigit() else float("nan")


def driver_python(code: str) -> int:
    return subprocess.run([*COMPOSE, "exec", "-T", "driver", "python", "-c", code], capture_output=True).returncode


def wait_healthy(framework: str, timeout: float = 240) -> None:
    probe = f"import httpx,sys; sys.exit(0 if httpx.get('{HEALTH[framework]}', timeout=3).status_code < 500 else 1)"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if driver_python(probe) == 0:
            return
        time.sleep(2)
    raise RuntimeError(f"{framework} not healthy")


def wait_broker(timeout: float = 300) -> None:
    """Agent Mesh exits at boot if the Solace broker refuses connections, and the broker takes
    a minute or more to start; wait for both its SMF port and its management API."""
    probe = ("import socket,httpx,sys; socket.create_connection(('solace',55555),3).close(); "
             "r=httpx.get('http://solace:8080/SEMP/v2/monitor/msgVpns/default',auth=('admin','admin'),timeout=3); "
             "sys.exit(0 if r.status_code==200 else 1)")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if driver_python(probe) == 0:
            return
        time.sleep(3)
    raise RuntimeError("Solace broker not ready")


DA_STREAM = False  # set from --da-stream: Deep Agents turns stream over SSE instead of returning at the end


def run_load(framework: str, sessions: int, duration: float, ramp: float, turns: int = 0) -> dict:
    """Split the sessions over driver processes, since one Python process runs one thread at a
    time and at a few hundred streaming sessions would cap the client rather than the server."""
    procs = min(MAX_DRIVERS, max(1, math.ceil(sessions / SESSIONS_PER_DRIVER)))
    shares = [sessions // procs + (1 if i < sessions % procs else 0) for i in range(procs)]
    start_at = time.time() + (SPAWN_LEAD_S if duration else 0)
    mode = ["--duration", str(duration), "--ramp", str(ramp), "--start-at", repr(start_at)] if duration \
        else ["--turns", str(turns)]
    if framework == "da" and DA_STREAM:
        mode.append("--da-stream")
    running, offset = [], 0
    for n in shares:
        running.append(subprocess.Popen(
            [*COMPOSE, "exec", "-T", "driver", "python", "-m", "overhead.prod.load", "--framework", framework,
             "--sessions", str(n), "--offset", str(offset), "--total", str(sessions), *mode],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        offset += n
    parts = []
    for p in running:
        out, err = p.communicate(timeout=3600)
        if p.returncode != 0:
            raise RuntimeError(f"driver failed: {err[-500:]}")
        parts.append(json.loads(out.strip().splitlines()[-1]))
    return {"start": start_at if duration else min(x["start"] for x in parts), "drivers": len(parts),
            "turns": [t for x in parts for t in x["turns"]], "errors": [e for x in parts for e in x["errors"]]}


def jsonl(path: pathlib.Path):
    """Rows of a JSONL log another container appends to. Truncating it from the host leaves the
    container writing at its old offset, so the file can start with a run of NUL bytes."""
    with path.open() as f:
        for line in f:
            line = line.strip("\x00\n ")
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def cgmon_rows(since: float, until: float) -> list[dict]:
    rows = []
    for r in jsonl(OUT / "cgmon.jsonl"):
        if since - 2 <= r["t"] <= until + 2:
            rows.append(r)
    return rows


def usage_at(rows: list[dict], cid: str, t: float) -> float:
    """Linear interpolation of a container's cumulative CPU (usec) at wall time t."""
    pts = [(r["t"], r[cid]) for r in rows if cid in r]
    times = [p[0] for p in pts]
    i = bisect.bisect_left(times, t)
    if i == 0:
        return pts[0][1]
    if i >= len(pts):
        return pts[-1][1]
    (t0, u0), (t1, u1) = pts[i - 1], pts[i]
    return u0 + (u1 - u0) * (t - t0) / (t1 - t0)


def cores(rows: list[dict], cid: str, a: float, b: float) -> float:
    return (usage_at(rows, cid, b) - usage_at(rows, cid, a)) / 1e6 / (b - a)


def throttled_s(rows: list[dict], cid: str, a: float, b: float) -> float:
    key = cid + ".thr"
    pts = [r for r in rows if key in r]
    if not pts:
        return float("nan")
    before = [r[key] for r in pts if r["t"] <= a] or [pts[0][key]]
    after = [r[key] for r in pts if r["t"] >= b] or [pts[-1][key]]
    return (after[0] - before[-1]) / 1e6


def broker_latency_events(a: float, b: float) -> int:
    """Broker health warnings ("Compute Latency higher than expected") inside [a, b]: the broker
    itself was not scheduled, which means the VM or host, not the framework, stalled."""
    log = compose("exec", "-T", "solace", "sh", "-c",
                  "grep HEALTH_NONCRITICAL /usr/sw/jail/logs/event.log || true", check=False)
    n = 0
    for line in log.splitlines():
        try:
            t = dt.datetime.fromisoformat(line.split()[0]).timestamp()
        except ValueError:
            continue
        n += a <= t <= b
    return n


def mock_calls(since: float, until: float) -> list[dict]:
    path = OUT / "mock.jsonl"
    return [r for r in jsonl(path) if since <= r["t"] <= until]


def pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 3)


def profile(framework: str, at: float, tag: str) -> None:
    """Goroutine, block and CPU profiles of Agent Mesh from inside the stack network."""
    if framework != "sam":
        return
    time.sleep(max(0.0, at - time.time()))
    code = ("import httpx,sys; c=httpx.Client(base_url='http://sam:6060/debug/pprof', timeout=60); "
            f"open('/out/prof/{tag}-goroutine.txt','w').write(c.get('/goroutine', params={{'debug':1}}).text); "
            f"open('/out/prof/{tag}-cpu.pb.gz','wb').write(c.get('/profile', params={{'seconds':10}}).content); "
            f"open('/out/prof/{tag}-block.pb.gz','wb').write(c.get('/block').content); "
            f"open('/out/prof/{tag}-mutex.pb.gz','wb').write(c.get('/mutex').content); "
            f"open('/out/prof/{tag}-heap.pb.gz','wb').write(c.get('/heap').content); "
            f"open('/out/prof/{tag}-heap.txt','w').write(c.get('/heap', params={{'debug':1}}).text)")
    subprocess.Popen([*COMPOSE, "exec", "-T", "driver", "python", "-c", code],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # How the container's memory splits into process memory (anon) and page cache (file).
    (OUT / "prof" / f"{tag}-memory.stat").write_text(compose("exec", "-T", "sam", "cat", "/sys/fs/cgroup/memory.stat", check=False))


def gateway_lag() -> dict:
    """How long Agent Mesh's events waited before the gateway handled them over the run's last
    40 s: the gateway's append time of each stored event minus the agent's timestamp inside it
    (gateway_lag.sql). Both clocks are the same host's."""
    sql = (HERE / "gateway_lag.sql").read_text()
    out = subprocess.run([*COMPOSE, "exec", "-T", "pg-sam", "psql", "-U", "sam", "-d", "gateway", "-At", "-F", "\t"],
                         input=sql, capture_output=True, text=True).stdout
    lag = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 4:
            lag[parts[0]] = {"n": int(parts[1]), "p50": float(parts[2]), "p95": float(parts[3])}
    return lag


def fresh_app(framework: str) -> None:
    """Start every run from an empty database and a new app container, so a run never pays for
    the rows earlier runs left behind (databases grew to several GB over a long curve)."""
    service, user = DATABASE[framework]
    compose("rm", "-sfv", framework)
    compose("rm", "-sfv", service)
    compose("up", "-d", service)
    deadline = time.time() + 120
    probe = STORE_PROBE[service] if user is None else ["pg_isready", "-h", "127.0.0.1", "-U", user]
    while subprocess.run([*COMPOSE, "exec", "-T", service, *probe], capture_output=True).returncode != 0:
        if time.time() > deadline:
            raise RuntimeError(f"{service} not ready")
        time.sleep(1)
    compose("up", "-d", framework)


def run_level(framework: str, level: int, args: argparse.Namespace, rep: int) -> dict:
    fresh_app(framework)
    t_boot = time.time()
    wait_healthy(framework)
    boot_s = time.time() - t_boot
    time.sleep(SETTLE[framework])
    run_load(framework, 1, 0, 0, turns=1)  # warm-up
    run_load(framework, level, WARM_LOAD_S, min(args.ramp, WARM_LOAD_S / 3))
    idle_mb = mem_mb(framework, "memory.current")
    watch = [framework, *INFRA[framework], "mock", "driver"]
    ids = {s: container_id(s) for s in watch}
    idle_a = time.time()
    time.sleep(10)
    idle_b = time.time()

    run_tag = f"{framework}{args.tag}-{level}-r{rep}"
    w0 = None
    if args.profile:
        import threading
        expected_start = time.time() + SPAWN_LEAD_S
        threading.Thread(target=profile, args=(framework, expected_start + args.ramp + args.warm + 5, run_tag),
                         daemon=True).start()
    res = run_load(framework, level, args.duration, args.ramp)
    start = res["start"]
    w0, w1 = start + args.ramp + args.warm, start + args.duration
    time.sleep(1.5)  # let cgmon record past the window end
    rows = cgmon_rows(idle_a, max(w1, max((t["e"] for t in res["turns"]), default=w1)))
    idle_cores = {s: cores(rows, ids[s], idle_a, idle_b) for s in watch}
    busy = {s: max(0.0, cores(rows, ids[s], w0, w1) - idle_cores[s]) for s in watch}

    win = [t for t in res["turns"] if w0 <= t["e"] <= w1]
    n, span = len(win), w1 - w0
    lat = [t["e"] - t["s"] for t in win]
    calls = mock_calls(w0, w1)
    model_s = sum(c["seconds"] for c in calls) / n if n else float("nan")
    # Little's law check: mean turns in flight over the window, from each turn's overlap with it.
    in_flight = sum(max(0.0, min(t["e"], w1) - max(t["s"], w0)) for t in res["turns"]) / span
    row = {
        "framework": framework, "concurrency": level, "rep": rep, "tag": args.tag,
        "daStream": DA_STREAM if framework == "da" else None,
        "hostLoad1m": round(os.getloadavg()[0], 1),
        "throttledS": {s: round(throttled_s(rows, ids[s], w0, w1), 2) for s in watch},
        "brokerLatencyEvents": broker_latency_events(w0, w1) if framework == "sam" else None,
        "firstTurnP50": pct([t["e"] - t["s"] for t in win if t.get("k") == 1], 0.5),
        "laterTurnP50": pct([t["e"] - t["s"] for t in win if t.get("k", 2) > 1], 0.5),
        "durationS": args.duration, "rampS": args.ramp, "warmS": args.warm, "windowS": round(span, 1),
        "turnsInWindow": n, "turnsTotal": len(res["turns"]), "sessionErrors": len(res["errors"]),
        "errorSample": res["errors"][:2], "turnsPerSecond": round(n / span, 2),
        "turnP50": pct(lat, 0.5), "turnP95": pct(lat, 0.95), "turnP99": pct(lat, 0.99),
        "meanInFlight": round(in_flight, 1),
        "modelSecondsPerTurn": round(model_s, 3), "callsPerTurn": round(len(calls) / n, 2) if n else None,
        "mockCallP50": pct([c["seconds"] for c in calls], 0.5), "mockCallP99": pct([c["seconds"] for c in calls], 0.99),
        "appCpuMsPerTurn": round(busy[framework] * span * 1000 / n, 2) if n else None,
        "appCoresBusy": round(busy[framework], 2),
        "infraCpuMsPerTurn": {s: round(busy[s] * span * 1000 / n, 2) for s in INFRA[framework]} if n else None,
        "infraCoresBusy": {s: round(busy[s], 2) for s in INFRA[framework]},
        "mockCoresBusy": round(busy["mock"], 2), "driverCoresBusy": round(busy["driver"], 2),
        "idleCores": {s: round(v, 3) for s, v in idle_cores.items()},
        "appIdleMB": round(idle_mb, 1), "appPeakMB": round(mem_mb(framework, "memory.peak"), 1),
        "bootSeconds": round(boot_s, 1), "drivers": res["drivers"],
    }
    if win and win[0].get("first"):
        row["firstEventP50"] = pct([t["first"] - t["s"] for t in win if t.get("first")], 0.5)
    if framework == "sam" and win:
        row["samSendP50"] = pct([t["sent"] - t["s"] for t in win], 0.5)
        row["samFirstEventP50"] = pct([t["first"] - t["s"] for t in win if t.get("first")], 0.5)
        row["samFirstEventP95"] = pct([t["first"] - t["s"] for t in win if t.get("first")], 0.95)
        row["samStreamP50"] = pct([t["e"] - t["first"] for t in win if t.get("first")], 0.5)
    if framework == "sam":
        row["gatewayLagMs"] = gateway_lag()
    timeline = []
    end = max((t["e"] for t in res["turns"]), default=w1)
    sec = math.floor(start)
    ends = sorted(t["e"] for t in res["turns"])
    while sec < end + 1:
        done = bisect.bisect_left(ends, sec + 1) - bisect.bisect_left(ends, sec)
        timeline.append({"t": round(sec - start, 1), "turns": done,
                         **{s: round(cores(rows, ids[s], sec, sec + 1), 2) for s in watch}})
        sec += 1
    (OUT / "timeline").mkdir(exist_ok=True)
    (OUT / "timeline" / f"{run_tag}.json").write_text(json.dumps(
        {"row": row, "start": start, "window": [w0 - start, w1 - start], "timeline": timeline}))
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frameworks", default="sam,da", help="run in turn at every level, order alternating per rep")
    ap.add_argument("--levels", default="1,10,50,100,200,400")
    ap.add_argument("--duration", type=float, default=60)
    ap.add_argument("--ramp", type=float, default=5)
    ap.add_argument("--warm", type=float, default=10)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--tag", default="", help="suffix for the output file, e.g. -nolog")
    ap.add_argument("--profile", action="store_true", help="take pprof profiles mid-window (Agent Mesh)")
    ap.add_argument("--da-stream", action="store_true", help="Deep Agents streams each turn over SSE")
    args = ap.parse_args()
    global DA_STREAM
    DA_STREAM = args.da_stream
    OUT.mkdir(exist_ok=True)
    (OUT / "prof").mkdir(exist_ok=True)
    frameworks = args.frameworks.split(",")
    infra = [s for fw in frameworks for s in INFRA[fw]]
    compose("up", "-d", *infra, "mock", "driver", "cgmon")
    if "sam" in frameworks:
        wait_broker()
    compose("up", "-d", *frameworks)
    for rep in range(1, args.reps + 1):
        order = frameworks if rep % 2 else frameworks[::-1]
        for level in [int(x) for x in args.levels.split(",")]:
            for fw in order:
                print(f"{fw}{args.tag} {level} r{rep} ...", flush=True)
                row = run_level(fw, level, args, rep)
                print(json.dumps(row), flush=True)
                with open(OUT / f"{fw}{args.tag}.duration.jsonl", "a") as f:
                    f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
