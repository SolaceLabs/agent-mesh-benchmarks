"""Samples every container's cgroup CPU counter twice a second (runs in the cgmon container).

Writes /out/cgmon.jsonl rows {"t": wall time, "<id prefix>": usage_usec, "<id prefix>.thr": throttled_usec}, so the
orchestrator can take CPU over any window and plot cores per second.
"""

import glob
import json
import time

PERIOD = 0.5


def main() -> None:
    with open("/out/cgmon.jsonl", "a") as out:
        while True:
            t = time.time()
            row = {"t": t}
            for d in glob.glob("/hostcg/docker/*/"):
                cid = d.rstrip("/").rsplit("/", 1)[-1][:12]
                try:
                    with open(d + "cpu.stat") as f:
                        for line in f:
                            if line.startswith("usage_usec"):
                                row[cid] = int(line.split()[1])
                            elif line.startswith("throttled_usec"):
                                row[cid + ".thr"] = int(line.split()[1])
                except OSError:
                    pass
            out.write(json.dumps(row) + "\n")
            out.flush()
            time.sleep(max(0.0, PERIOD - (time.time() - t)))


if __name__ == "__main__":
    main()
