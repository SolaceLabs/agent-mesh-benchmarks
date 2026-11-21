"""Generate the overflow family: one 50-turn incident session whose history would
reach far past 200k tokens if kept whole.

29 turns each fetch one service-hour of logs (30-150 KB of JSON) and ask about
it; the rest ask about data or facts from earlier:

  fetch       - fetch a batch and answer a question about it (recent)
  followup    - another question about the batch fetched the turn before (recent)
  early_data  - a question about a batch fetched 12+ turns earlier, not asked before
                (the data is re-fetchable from the API)
  early_fact  - a fact the user stated in one of the first 12 turns (in the
                conversation only; no tool can return it)

Each question about a batch has one answer a reader can find without arithmetic
(the single FATAL entry, the single circuit-breaker entry, an ERROR entry by its
request id, the single config reload).

  python -m overflow.gen
"""

import json
import pathlib
import random

from overflow.api import SERVICES, batch

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "overflow"
SEED = 20261105
LEAD = "Use the service logs API to answer. "
INSTRUCTION = "You are an incident-response assistant. You investigate production incidents using the service logs API."

FACTS = [
    ("For the record, this incident is tracked as INC-48213.", "What is the incident number we are tracking this under?", "INC-48213"),
    ("FYI, Dana Whitfield is the on-call engineer for this incident.", "Who did I say is the on-call engineer for this incident?", "Dana Whitfield"),
    ("Customer impact started at 08:47 UTC according to the status page.", "According to what I told you earlier, at what time UTC did customer impact start?", "08:47"),
    ("The suspect deploy is build 2026.11.03-rc4.", "What was the build number of the suspect deploy I mentioned at the start?", "2026.11.03-rc4"),
    ("The rollback is approved under change ticket CHG-5512.", "Which change ticket did I say the rollback is approved under?", "CHG-5512"),
    ("The war-room call is on bridge 7741.", "What bridge number is the war-room call on?", "7741"),
]

# The session's shape: F fetch, U follow-up, D early data, E early fact. Facts ride on
# the fetch turns marked * (in order).
PLAN = ("F* F* U F* F F* U F F* F U F* F F U F F D F E F D F U E "
        "F D F F U E F D F F E U F D F E F D F E F").split()


def hhmmss(entry: dict) -> str:
    return entry["ts"][11:19]


def question(kind: str, b: dict) -> tuple[str, list[str], list[list[float]]]:
    if kind == "fatal":
        return ("Which host logged the FATAL entry, and at what time (HH:MM:SS)?", [b["fatal"]["host"], hhmmss(b["fatal"])], [])
    if kind == "breaker":
        return ("For which upstream did the circuit breaker open, and on which host?", [b["upstream"], b["breaker"]["host"]], [])
    if kind == "reload":
        return ("Which config version was reloaded, and at what time (HH:MM:SS)?", [b["version"], hhmmss(b["reload"])], [])
    err = b["errors"][2]
    return (f"An alert fired for request {err['request_id']}. Which route was it, what status code did it return, and "
            f"what was its latency in ms?", [err["route"]], [[err["status"], 0], [err["latency_ms"], 0]])


def build(rng: random.Random) -> list[dict]:
    hours = [f"2026-11-03T{h:02d}" for h in range(24)]
    pairs = [(s, h) for s in SERVICES for h in hours]
    rng.shuffle(pairs)
    kinds = ["fatal", "breaker", "reload", "alert"]
    turns: list[dict] = []
    fetched: list[dict] = []  # {"service","hour","turn","asked":set}
    facts = list(FACTS)
    told: list[tuple[int, tuple]] = []
    for i, step in enumerate(PLAN):
        if step.startswith("F"):
            service, hour = pairs.pop()
            b = batch(service, hour)
            kind = kinds[rng.randrange(4)]
            q, strings, numbers = question(kind, b)
            prefix = ""
            if step == "F*":
                fact = facts.pop(0)
                told.append((i, fact))
                prefix = fact[0] + " "
            text = (f"{prefix}{LEAD}Pull the {service} logs for {hour[11:]}:00 UTC on {hour[:10]}. {q}")
            fetched.append({"service": service, "hour": hour, "turn": i, "asked": {kind}})
            turns.append({"type": "fetch", "text": text, "expectStrings": strings, "expectNumbers": numbers,
                          "batch": [service, hour], "question": kind, "bytes": len(json.dumps(b["entries"]))})
        elif step == "U":
            last = fetched[-1]
            kind = next(k for k in kinds if k not in last["asked"])
            last["asked"].add(kind)
            q, strings, numbers = question(kind, batch(last["service"], last["hour"]))
            turns.append({"type": "followup", "text": f"In that same {last['service']} batch: {q}", "expectStrings": strings,
                          "expectNumbers": numbers, "batch": [last["service"], last["hour"]], "question": kind,
                          "distance": i - last["turn"]})
        elif step == "D":
            pool = [f for f in fetched if i - f["turn"] >= 12 and len(f["asked"]) < 4 and f["turn"] < 15]
            f = pool[rng.randrange(len(pool))]
            kind = next(k for k in kinds if k not in f["asked"])
            f["asked"].add(kind)
            q, strings, numbers = question(kind, batch(f["service"], f["hour"]))
            turns.append({"type": "early_data", "text": (
                f"Going back to the {f['service']} logs for {f['hour'][11:]}:00 UTC on {f['hour'][:10]} that you pulled "
                f"earlier: {q}"), "expectStrings": strings, "expectNumbers": numbers,
                "batch": [f["service"], f["hour"]], "question": kind, "distance": i - f["turn"]})
        else:
            j, fact = told.pop(0)
            turns.append({"type": "early_fact", "text": fact[1], "expectStrings": [fact[2]], "expectNumbers": [],
                          "distance": i - j})
    return turns


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    turns = build(random.Random(SEED))
    task = {"taskId": f"overflow-incident-{len(turns)}", "mode": "overflow", "turns": [t["text"] for t in turns],
            "turnSpecs": [{k: v for k, v in t.items() if k != "text"} for t in turns]}
    (OUT / "tasks.jsonl").write_text(json.dumps(task) + "\n")
    kinds = [t["type"] for t in turns]
    total = sum(t.get("bytes", 0) for t in turns)
    print(task["taskId"], {k: kinds.count(k) for k in sorted(set(kinds))}, f"fetched {total / 1e6:.2f} MB",
          "first 25:", f"{sum(t.get('bytes', 0) for t in turns[:25]) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
