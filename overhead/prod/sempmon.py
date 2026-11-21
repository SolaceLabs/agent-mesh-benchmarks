"""Samples broker queue depths (SEMP v1) once a second: spooled (current) and delivered-unacked per queue.

  python semp.py OUT.jsonl SECONDS
"""
import json
import re
import sys
import time
import urllib.request

QUEUES = ["solace-agent-mesh/q/a2a/BenchAgent", "solace-agent-mesh/q/gdk/gateway/bench-webui-gw",
          "solace-agent-mesh/q/gdk/task_log/bench-webui-gw", "solace-agent-mesh/q/governance/spend"]
URL = "http://localhost:18080/SEMP"
auth = "Basic " + __import__("base64").b64encode(b"admin:admin").decode()


def show(name: str) -> dict:
    body = f"<rpc><show><queue><name>{name}</name><vpn-name>default</vpn-name><detail/></queue></show></rpc>".encode()
    req = urllib.request.Request(URL, data=body, headers={"Authorization": auth})
    x = urllib.request.urlopen(req, timeout=3).read().decode()
    out = {}
    for key in ["num-messages-spooled", "total-delivered-unacked-msgs", "bind-count"]:
        m = re.search(rf"<{key}>(\d+)</{key}>", x)
        out[key] = int(m.group(1)) if m else None
    return out


def main() -> None:
    path, seconds = sys.argv[1], float(sys.argv[2])
    end = time.time() + seconds
    with open(path, "a") as f:
        while time.time() < end:
            t = time.time()
            row = {"t": t}
            for q in QUEUES:
                try:
                    s = show(q)
                    row[q.split("/q/")[1]] = [s["num-messages-spooled"], s["total-delivered-unacked-msgs"]]
                except Exception as e:  # noqa: BLE001
                    row[q.split("/q/")[1]] = str(e)[:60]
            f.write(json.dumps(row) + "\n")
            f.flush()
            time.sleep(max(0.0, 1.0 - (time.time() - t)))


if __name__ == "__main__":
    main()
