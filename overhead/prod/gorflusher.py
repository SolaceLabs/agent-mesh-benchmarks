"""What the gateway event log's background flusher was doing across a goroutine series, per run.

  python -m overhead.prod.gorflusher DUMP_DIR TIMELINE_JSON [...]
"""

import collections
import json
import pathlib
import sys

from overhead.prod.gorstate import groups, own_frames, short


def state(frames: list[str]) -> str:
    own = own_frames(frames)
    if not own:
        return "other"
    if "flushLoop" in own[0]:
        return "idle (waiting for tick or signal)"
    if "Semacquire" in frames[0]:
        return "waiting on mutex in " + short(own[0])
    repo = next((f for f in own if "store.(*" in f), None)
    return ("db: " + short(repo)) if repo else ("other: " + short(own[0]))


def main() -> None:
    dump_dir = pathlib.Path(sys.argv[1])
    stamped = sorted((float(p.stem.split("-", 1)[1]), p) for p in dump_dir.glob("gor-*.txt"))
    for tl in sys.argv[2:]:
        d = json.loads(pathlib.Path(tl).read_text())
        a, b = d["start"] + d["window"][0], d["start"] + d["window"][1]
        c = collections.Counter()
        for t, p in stamped:
            if a <= t <= b:
                for n, frames in groups(p.read_text(errors="replace")):
                    if "PersistentEventLog).flushLoop" in "\n".join(frames):
                        c[state(frames)] += n
        total = sum(c.values()) or 1
        print(json.dumps({"run": pathlib.Path(tl).stem, "flusher": {k: round(v / total, 2) for k, v in c.most_common()}}))


if __name__ == "__main__":
    main()
