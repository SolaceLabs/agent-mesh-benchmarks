"""Where Agent Mesh's gateway event pipeline sits, from a series of goroutine dumps (gorseries.sh).

  python -m overhead.prod.gorstate DUMP_DIR TIMELINE_JSON [TIMELINE_JSON ...]

For each run (timeline file), takes the dumps inside its steady window and reports, as shares of
samples: what each gateway event worker was doing (idle, or the call it was blocked in), whether
the single event dispatcher was waiting for the broker or blocked handing an event to a full
worker queue, and how many tasks were inside the agent versus open SSE streams.
"""

import collections
import json
import pathlib
import re
import sys

WORKER = "entrypoint.(*GatewayCore).eventWorkerLoop"
DISPATCH = "entrypoint.(*GatewayCore).eventDispatchLoop"
# The module path differs between the release binaries and a build of the public source.
OWN = re.compile(r"^github\.com/[^/]+/solace-agent-mesh(?:-go)?/internal/")


def groups(text: str):
    """(count, frames) per stack. The profile's header line sits directly above the first, largest group."""
    for block in re.sub(r"\Agoroutine profile:.*\n", "", text).split("\n\n"):
        m = re.match(r"(\d+) @", block)
        if m:
            frames = [ln.split()[2] for ln in block.splitlines() if ln.startswith("#\t") and len(ln.split()) > 2]
            yield int(m.group(1)), frames


def short(frame: str) -> str:
    return OWN.sub("", frame).split("/")[-1]


def own_frames(frames: list[str]) -> list[str]:
    """The frames in Agent Mesh's own packages, innermost first."""
    return [f for f in frames if OWN.match(f)]


def worker_state(frames: list[str]) -> str:
    own = own_frames(frames)
    if not own:
        return "other"
    if OWN.sub("", own[0]).startswith(WORKER):
        return "idle (waiting for an event)"
    if "sync.runtime_SemacquireMutex" in frames[0] or "sync.(*Mutex).Lock" in "".join(frames[:3]):
        return "waiting on mutex in " + short(own[0])
    repo = next((f for f in own if "store.(*" in f), None)
    if repo:
        return "db: " + short(repo)
    return "other: " + short(own[0])


def dispatcher_state(frames: list[str]) -> str:
    if any("SolaceBroker).Receive" in f for f in frames):
        return "waiting for broker"
    if any("eventDispatchLoop.func1" in f for f in frames[:2]):
        return "blocked: worker queue full"
    return "other: " + short(frames[0])


def summarize(dumps: list[pathlib.Path]) -> dict:
    workers, dispatch = collections.Counter(), collections.Counter()
    in_agent = streams = n = 0
    for path in dumps:
        text = path.read_text(errors="replace")
        if "goroutine profile" not in text:
            continue
        n += 1
        for count, frames in groups(text):
            joined = "\n".join(frames)
            if WORKER in joined:
                workers[worker_state(frames)] += count
            elif DISPATCH in joined:
                dispatch[dispatcher_state(frames)] += count
            if "agent.(*Agent).processMessage" in joined:
                in_agent += count
            if "subscribeHandler).streamLive" in joined and "subscriberLoop" not in frames[0]:
                streams += count
    wtotal, dtotal = sum(workers.values()) or 1, sum(dispatch.values()) or 1
    return {
        "dumps": n,
        "tasksInAgent": round(in_agent / max(n, 1)),
        "openStreams": round(streams / max(n, 1)),
        "workerSlots": round(wtotal / max(n, 1)),
        "worker": {k: round(v / wtotal, 3) for k, v in workers.most_common()},
        "dispatcher": {k: round(v / dtotal, 3) for k, v in dispatch.most_common()},
    }


def main() -> None:
    dump_dir = pathlib.Path(sys.argv[1])
    stamped = sorted((float(p.stem.split("-", 1)[1]), p) for p in dump_dir.glob("gor-*.txt"))
    for tl in sys.argv[2:]:
        d = json.loads(pathlib.Path(tl).read_text())
        a, b = d["start"] + d["window"][0], d["start"] + d["window"][1]
        picked = [p for t, p in stamped if a <= t <= b]
        r = d["row"]
        print(json.dumps({"run": pathlib.Path(tl).stem, "turnsPerSecond": r["turnsPerSecond"],
                          "appCoresBusy": r["appCoresBusy"], **summarize(picked)}))


if __name__ == "__main__":
    main()
