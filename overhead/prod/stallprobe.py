"""Samples Postgres activity and Agent Mesh goroutines during a run, to catch a stall in the act.

  python -m overhead.prod.stallprobe --seconds 120

Writes out/stall/pg.jsonl (pg_stat_activity grouped by state and wait event, every 0.5 s) and
out/stall/gor-<unix time>.txt (goroutine dumps every 2 s, from the driver container).
"""

import argparse
import json
import pathlib
import subprocess
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "out" / "stall"
COMPOSE = ["docker", "compose", "-f", str(HERE / "compose.yaml"), "-p", "ovh"]
PG_SQL = ("select datname, state, coalesce(wait_event_type,'-'), coalesce(wait_event,'-'), "
          "left(regexp_replace(query, '\\s+', ' ', 'g'), 90), count(*) from pg_stat_activity "
          "where backend_type='client backend' and pid<>pg_backend_pid() group by 1,2,3,4,5 order by 6 desc")


def pg_loop(until: float) -> None:
    with (OUT / "pg.jsonl").open("a") as f:
        while time.time() < until:
            t = time.time()
            out = subprocess.run([*COMPOSE, "exec", "-T", "pg-sam", "psql", "-U", "sam", "-d", "platform", "-At",
                                  "-F", "\t", "-c", PG_SQL], capture_output=True, text=True).stdout
            f.write(json.dumps({"t": t, "rows": [r.split("\t") for r in out.splitlines()]}) + "\n")
            f.flush()
            time.sleep(max(0.0, 0.5 - (time.time() - t)))


def gor_loop(until: float) -> None:
    while time.time() < until:
        t = time.time()
        code = ("import httpx; print(httpx.get('http://sam:6060/debug/pprof/goroutine', "
                "params={'debug': 1}, timeout=10).text)")
        out = subprocess.run([*COMPOSE, "exec", "-T", "driver", "python", "-c", code],
                             capture_output=True, text=True).stdout
        (OUT / f"gor-{t:.1f}.txt").write_text(out)
        time.sleep(max(0.0, 2.0 - (time.time() - t)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    until = time.time() + args.seconds
    threads = [threading.Thread(target=pg_loop, args=(until,)), threading.Thread(target=gor_loop, args=(until,))]
    for th in threads:
        th.start()
    for th in threads:
        th.join()


if __name__ == "__main__":
    main()
