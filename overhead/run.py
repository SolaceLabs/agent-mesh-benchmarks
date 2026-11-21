"""Framework overhead with the model mocked out: CPU, memory and added latency per turn.

  .venv-overhead/bin/python -m overhead.run --framework sam --levels 1,10,50,100
  .venv-overhead/bin/python -m overhead.run --framework da  --levels 1,10,50,100

Both frameworks run as a single-process local server: Agent Mesh as `sam run --embedded`
(broker, gateway, agent runtime, tool runtime, SQLite), Deep Agents behind LangGraph's local
server (`langgraph dev`, in-memory runtime, N_JOBS_PER_WORKER raised so runs never queue).
Each level starts a fresh server, runs N concurrent sessions of TURNS turns (each turn: one tool
call to a cheap built-in tool, then a text answer, all served by overhead/mock_anthropic.py with
fixed latency), and samples the server's whole process tree. The client runs in this process
and is not measured. Results: one JSON line per level in results/overhead/<framework>.jsonl.
"""

import argparse
import concurrent.futures as cf
import json
import os
import pathlib
import shutil
import signal
import statistics as st
import subprocess
import threading
import time

import httpx
import psutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "overhead"
STATE = pathlib.Path("/tmp/agent-mesh-benchmarks")
MOCK_PORT, SAM_PORT, DA_PORT = 11900, 11910, 11920
MOCK_URL = f"http://127.0.0.1:{MOCK_PORT}"
MODEL = "claude-sonnet-5-5"
PROMPT = "Turn {k}: list the files you can see, then say you are done."


def tree(pid: int) -> list[psutil.Process]:
    try:
        p = psutil.Process(pid)
        return [p, *p.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []


def cpu_seconds(pid: int) -> float:
    total = 0.0
    for p in tree(pid):
        try:
            t = p.cpu_times()
            total += t.user + t.system
        except psutil.Error:
            pass
    return total


def rss_mb(pid: int) -> float:
    total = 0
    for p in tree(pid):
        try:
            total += p.memory_info().rss
        except psutil.Error:
            pass
    return total / 1e6


class Sampler(threading.Thread):
    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.pid, self.peak, self.stop_flag = pid, 0.0, threading.Event()

    def run(self) -> None:
        while not self.stop_flag.is_set():
            self.peak = max(self.peak, rss_mb(self.pid))
            time.sleep(0.2)


def wait_http(url: str, timeout: float = 180) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError(f"timed out waiting for {url}")


# ---- Agent Mesh ----------------------------------------------------------------------------

def start_sam(level: int) -> tuple[subprocess.Popen, str]:
    """`sam run --embedded` with arms/sam/up.sh's isolation, minus the token-ledger flag."""
    state = STATE / f"overhead-sam-{level}-{int(time.time())}"
    (state / "data").mkdir(parents=True)
    (state / "home").mkdir()
    (state / ".env").write_text("")
    env = {**os.environ, "BENCH_ROOT": str(ROOT), "BENCH_STATE_DIR": str(state), "BENCH_MODEL": MODEL,
           "ANTHROPIC_API_KEY": "mock", "BENCH_ANTHROPIC_BASE_URL": MOCK_URL, "BENCH_GATEWAY_LLM_BASE_URL": MOCK_URL,
           "SAM_DATA_DIR": str(state / "data"), "SAM_TOOLS_DIR": os.path.expanduser("~/.sam/tools"),
           "BENCH_SAM_PORT": str(SAM_PORT), "LLM_SERVICE_ENDPOINT": MOCK_URL, "LLM_SERVICE_API_KEY": "mock",
           "LLM_SERVICE_GENERAL_MODEL_NAME": MODEL, "LLM_SERVICE_PLANNING_MODEL_NAME": MODEL}
    env.pop("SAM_FEATURE_TOKEN_GOVERNANCE", None)
    cfg = ROOT / "arms" / "sam" / "config"
    log = open(OUT / f"server-sam-{level}.log", "w")
    proc = subprocess.Popen([str(ROOT / "bin" / "sam-main1104"), "run", str(cfg / "agent.yaml"), str(cfg / "webui.yaml"),
                             "--embedded", "--sam-home", str(state / "home"), "--listen", f":{SAM_PORT}"],
                            cwd=state, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    wait_http(f"http://127.0.0.1:{SAM_PORT}/api/v1/version")
    time.sleep(15)  # the runners' settle time: agent card discovery
    return proc, str(state)


def sam_session(turns: int) -> list[float]:
    import sys
    sys.path.insert(0, str(ROOT))
    from arms.sam.client import SamClient
    client = SamClient(f"http://127.0.0.1:{SAM_PORT}", "BenchAgent", pathlib.Path("/dev/null"))
    session, times = None, []
    for k in range(turns):
        t0 = time.monotonic()
        sent = client.send(PROMPT.format(k=k + 1), session, [])
        session = session or sent["contextId"]
        res = client.follow(sent["taskId"], 300)
        if res["timedOut"] or not res["final"]:
            raise RuntimeError("Agent Mesh turn did not finish")
        times.append(time.monotonic() - t0)
    return times


# ---- Deep Agents ---------------------------------------------------------------------------

def start_da(level: int) -> tuple[subprocess.Popen, str]:
    root = STATE / f"overhead-da-{level}-{int(time.time())}"
    root.mkdir(parents=True)
    env = {**os.environ, "MOCK_URL": MOCK_URL, "BENCH_MODEL": MODEL, "OVERHEAD_DA_ROOT": str(root),
           "N_JOBS_PER_WORKER": "200", "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false"}
    log = open(OUT / f"server-da-{level}.log", "w")
    exe = ROOT / ".venv-overhead" / "bin" / "langgraph"
    proc = subprocess.Popen([str(exe), "dev", "--config", "langgraph.json", "--port", str(DA_PORT), "--host", "127.0.0.1",
                             "--no-browser", "--no-reload", "--allow-blocking",
                             # The env var alone left the dev server at one job at a time (log: max=1).
                             "--n-jobs-per-worker", "200"],
                            cwd=ROOT / "overhead", env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    wait_http(f"http://127.0.0.1:{DA_PORT}/ok")
    time.sleep(15)
    return proc, str(root)


def da_session(turns: int) -> list[float]:
    from langgraph_sdk import get_sync_client
    client = get_sync_client(url=f"http://127.0.0.1:{DA_PORT}")
    thread = client.threads.create()
    times = []
    for k in range(turns):
        t0 = time.monotonic()
        out = client.runs.wait(thread["thread_id"], "agent",
                               input={"messages": [{"role": "user", "content": PROMPT.format(k=k + 1)}]})
        if not isinstance(out, dict) or not out.get("messages"):
            raise RuntimeError(f"Deep Agents turn did not finish: {str(out)[:200]}")
        times.append(time.monotonic() - t0)
    return times


# ---- driver --------------------------------------------------------------------------------

def mock_calls(log: pathlib.Path, since: float, until: float) -> list[dict]:
    if not log.exists():
        return []
    rows = [json.loads(x) for x in log.open()]
    return [r for r in rows if since <= r["t"] <= until]


def da_run_timings(level: int, since: float) -> tuple[list[float], list[float]]:
    """run_exec_ms and run_wait_time_ms of each run the LangGraph server logged after `since`.

    The in-memory runtime of `langgraph dev` polls its queue every 0.5 s, so a run waits up to
    about a second before it starts; that wait belongs to the dev server, not to Deep Agents.
    """
    import datetime as dt
    import re
    execs, waits = [], []
    for line in (OUT / f"server-da-{level}.log").open(errors="replace"):
        line = re.sub(r"\x1b\[[0-9;]*m", "", line)
        if "Background run succeeded" not in line:
            continue
        f = dict(kv.split("=", 1) for kv in line.split() if "=" in kv)
        if dt.datetime.fromisoformat(f["run_created_at"]).timestamp() < since:
            continue
        execs.append(float(f["run_exec_ms"]))
        waits.append(float(f["run_wait_time_ms"]))
    return execs, waits


def run_level(framework: str, level: int, turns: int, mock_log: pathlib.Path) -> dict:
    start, session = (start_sam, sam_session) if framework == "sam" else (start_da, da_session)
    t_boot = time.monotonic()
    proc, state = start(level)
    boot_s = time.monotonic() - t_boot - 15
    try:
        idle_rss = rss_mb(proc.pid)
        session(1)  # warm-up, not measured
        cpu0, t0, wall0 = cpu_seconds(proc.pid), time.time(), time.monotonic()
        sampler = Sampler(proc.pid)
        sampler.start()
        errors, turn_times = 0, []
        with cf.ThreadPoolExecutor(max_workers=level) as pool:
            for fut in cf.as_completed([pool.submit(session, turns) for _ in range(level)]):
                try:
                    turn_times += fut.result()
                except Exception as e:  # noqa: BLE001 - counted and reported
                    errors += 1
                    print(f"  session error: {e}", flush=True)
        wall = time.monotonic() - wall0
        cpu = cpu_seconds(proc.pid) - cpu0
        sampler.stop_flag.set()
        sampler.join()
        calls = mock_calls(mock_log, t0, time.time())
    finally:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(20)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
        shutil.rmtree(state, ignore_errors=True)
    n_turns = len(turn_times)
    model_s = [c["seconds"] for c in calls]
    per_turn_model = sum(model_s) / n_turns if n_turns else float("nan")
    q = st.quantiles(turn_times, n=20) if n_turns >= 20 else [float("nan")] * 19
    extra = {}
    if framework == "da":
        execs, waits = da_run_timings(level, t0)
        if execs:
            extra = {"daRuns": len(execs), "daRunExecMsP50": st.median(execs), "daQueueWaitMsP50": st.median(waits),
                     "addedMsPerTurnP50ExQueue": round(1000 * st.median(turn_times) - st.median(waits)
                                                       - 1000 * per_turn_model, 1)}
    return extra | {
        "framework": framework, "concurrency": level, "turnsPerSession": turns, "turns": n_turns,
        "sessionErrors": errors, "wallSeconds": round(wall, 2), "turnsPerSecond": round(n_turns / wall, 3),
        "bootSeconds": round(boot_s, 1), "idleRssMB": round(idle_rss, 1), "peakRssMB": round(sampler.peak, 1),
        "cpuSeconds": round(cpu, 2), "cpuMsPerTurn": round(1000 * cpu / n_turns, 1) if n_turns else None,
        "turnP50": round(st.median(turn_times), 3) if n_turns else None, "turnP95": round(q[18], 3),
        "modelCalls": len(calls), "callsPerTurn": round(len(calls) / n_turns, 2) if n_turns else None,
        "modelSecondsPerTurn": round(per_turn_model, 3),
        "addedMsPerTurnP50": round(1000 * (st.median(turn_times) - per_turn_model), 1) if n_turns else None,
        "callKinds": {k: sum(1 for c in calls if c["kind"] == k) for k in ("tool", "text")},
        "maxPromptBytes": max((c["requestBytes"] for c in calls), default=0),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--framework", choices=["sam", "da"], required=True)
    ap.add_argument("--levels", default="1,10,50,100")
    ap.add_argument("--turns", type=int, default=5)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    mock_log = OUT / "mock.jsonl"
    for level in [int(x) for x in args.levels.split(",")]:
        print(f"{args.framework} concurrency {level} ...", flush=True)
        row = run_level(args.framework, level, args.turns, mock_log)
        print(json.dumps(row), flush=True)
        with open(OUT / f"{args.framework}.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
