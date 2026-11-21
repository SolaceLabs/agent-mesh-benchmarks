"""Mean number of active Postgres backends per (database, wait event, statement) inside each run's
steady window, from pgseries.sh output.

  python -m overhead.prod.pgstate PG_SERIES_FILE TIMELINE_JSON [...]
"""

import collections
import json
import pathlib
import sys


def samples(path: pathlib.Path):
    t, rows = None, []
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("== "):
            if t is not None:
                yield t, rows
            t, rows = float(line[3:]), []
        elif line.count("|") >= 4:
            *key, n = line.rsplit("|", 1)[0].split("|", 3), line.rsplit("|", 1)[1]
            rows.append((tuple(key[0]), int(n)))
    if t is not None:
        yield t, rows


def main() -> None:
    series = list(samples(pathlib.Path(sys.argv[1])))
    for tl in sys.argv[2:]:
        d = json.loads(pathlib.Path(tl).read_text())
        a, b = d["start"] + d["window"][0], d["start"] + d["window"][1]
        picked = [rows for t, rows in series if a <= t <= b]
        c = collections.Counter()
        for rows in picked:
            for key, n in rows:
                c[key] += n
        k = max(len(picked), 1)
        print(json.dumps({"run": pathlib.Path(tl).stem, "samples": len(picked),
                          "activeBackends": round(sum(c.values()) / k, 1)}))
        for key, n in c.most_common(12):
            print(f"  {n / k:5.2f}  {' | '.join(key)}")


if __name__ == "__main__":
    main()
