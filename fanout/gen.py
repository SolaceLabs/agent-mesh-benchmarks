"""Generate the fan-out family: one request that holds k log investigations.

Seven cells, six instances each (42 tasks, instance i drawn from seed SEED+i), then a notes k=16
cell for instances 1 to 3 appended after them (45 tasks):

  lookup  k = 4, 8  independent questions, answers only
  notes   k = 4, 8  the same questions (paired with lookup), plus a 350+ word incident note per
                    question saved as note-<n>.md that ends with its own `Answer:` line
  deep    k = 4, 8  independent investigations of three dependent steps each; only the final
                    answer of an investigation is asked for (`steps` keeps the intermediate values)
  chain   k = 4     four questions where each window or filter is set by the previous answer
  notes   k = 16    (instances 1-3) the instance's k=8 items, then eight new ones drawn from a separate
                    rng (SEED + 1000 + instance) so the first 42 tasks are byte-identical to before

An instance draws 8 independent items whose types are shuffled, with exactly two count_5xx items
among the first four positions; its k=4 task is the first 4 items of its k=8 task, and lookup and
notes share items. Lookup/notes end with one synthesis question over the two count questions.

Deep uses the primitive chain (top 5xx path, count for that path in another window, then search
took= or payments WARN count at minute N) because the corpus does not link gateway lines to service
log entries: gateway request ids never appear in any service log.

  python -m fanout.gen
"""

import collections
import json
import pathlib
import re

import numpy as np

from logsession import api, corpus
from logsession import gen as lg

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "fanout"
SEED = 20261117
INSTANCES = 6
CELLS = [("lookup", 4), ("lookup", 8), ("notes", 4), ("notes", 8), ("deep", 4), ("deep", 8), ("chain", 4)]
INDEPENDENT_KINDS = ["first_error", "root_cause", "top_endpoint", "slowest", "deploy"]
NOTE_WORDS = (400, 500)
DEEP_MIN_COUNT, DEEP_MAX_COUNT, DEEP_MIN_WARNS = 5, 200, 2
JITTER_MINUTES = 6
K16_INSTANCES = 3
K16_EXTRA = 8
UNLIMITED_KINDS = ["count_5xx", "top_endpoint", "slowest"]


def where(w: dict) -> str:
    return f"{w['service']} logs from {lg.hhmm(w['lo'])}:00 up to (not including) {lg.hhmm(w['hi'])}:00 UTC"


def five_xx_by_path(text: str) -> collections.Counter:
    return collections.Counter(m.group(2) for m in lg.STATUS5.finditer(text))


def win(service: str, lo: int, hi: int, size: int | None = None) -> dict:
    return {"service": service, "lo": lo, "hi": hi, "bytes": len(lg.fetch(service, lo, hi)) if size is None else size}


def incident_time(rng: np.random.Generator, service: str | None = None) -> float:
    pool = [i for i in corpus.INCIDENTS if service is None or i.service == service]
    inc = pool[rng.integers(len(pool))]
    return corpus.at(inc.start) + rng.uniform(60, corpus.at(inc.end) - corpus.at(inc.start) - 60)


def count_item(rng: np.random.Generator, seen: set[int]) -> dict:
    while True:
        t = rng.uniform(300, 4 * 3600 - 900)
        lo, hi, size = lg.window(rng, "api-gateway", t, t + 30)
        n5 = sum(five_xx_by_path(lg.fetch("api-gateway", lo, hi)).values())
        if n5 >= 8 and n5 not in seen:
            break
    seen.add(n5)
    w = win("api-gateway", lo, hi, size)
    return {"type": "count_5xx", "window": w, "expectNumbers": [[n5, 0]],
            "text": f"How many requests in the {where(w)} returned a 5xx status?"}


def error_codes(text: str, rid: str) -> list[str]:
    """Codes of the request's ERROR lines, oldest first, as the log service returns them."""
    return [m.group(1) for e in lg.entries(text) if e[25:30].strip() == "ERROR" and f"[req={rid}]" in e
            and (m := re.search(r" code=(\S+)", e))]


def first_error_item(rng: np.random.Generator, p: dict) -> dict:
    """The expected codes come from the export itself: the corpus plants the two ERROR lines at
    independently jittered offsets, so its `first` is not always the earlier line."""
    lo, hi, size = lg.window(rng, p["service"], p["t"], p["t"] + 130)
    w = win(p["service"], lo, hi, size)
    codes = error_codes(lg.fetch(p["service"], lo, hi), p["rid"])
    assert len(codes) == 2 and codes[0] != codes[1], (p["rid"], codes)
    return {"type": "first_error", "window": w, "needle": p["rid"],
            "expectStrings": [codes[0]], "rejectStrings": [codes[1]],
            "text": (f"Look at the {where(w)}. Request {p['rid']} failed there. What error code did the FIRST "
                     f"ERROR line logged for that request carry?")}


def root_cause_item(rng: np.random.Generator, p: dict) -> dict:
    lo, hi, size = lg.window(rng, p["service"], p["t"], p["t"] + 10)
    w = win(p["service"], lo, hi, size)
    return {"type": "root_cause", "window": w, "needle": p["rid"],
            "expectStrings": [p["root"]], "rejectStrings": p["others"],
            "text": (f"In the {where(w)}, request {p['rid']} hit an unhandled exception. What is the root-cause "
                     f"exception class, i.e. the last 'Caused by:' in its stack trace? Give the simple class name.")}


def top_endpoint_item(rng: np.random.Generator) -> dict:
    while True:
        lo, hi, size = lg.window(rng, "api-gateway", (t := incident_time(rng)), t + 30)
        top = five_xx_by_path(lg.fetch("api-gateway", lo, hi)).most_common(2)
        if len(top) == 2 and top[0][1] - top[1][1] >= 3:
            break
    w = win("api-gateway", lo, hi, size)
    return {"type": "top_endpoint", "window": w, "expectStrings": [top[0][0]],
            "rejectStrings": sorted(set(corpus.PATHS) - {top[0][0]}),
            "text": f"In the {where(w)}, which endpoint path returned the most 5xx responses?"}


def slowest_item(rng: np.random.Generator) -> dict:
    t = rng.uniform(300, 4 * 3600 - 900)
    lo, hi, size = lg.window(rng, "search", t, t + 30)
    took = max(int(x) for x in lg.TOOK.findall(lg.fetch("search", lo, hi)))
    w = win("search", lo, hi, size)
    return {"type": "slowest", "window": w, "expectNumbers": [[took, 0]],
            "text": f"In the {where(w)}, what was the largest query time (took=) in milliseconds?"}


def deploy_item(rng: np.random.Generator, svc: str) -> dict:
    """The spike's window with its edges moved a few minutes, so a reused spike is a different export."""
    spike, a, b = lg.SPIKES[svc]
    base_lo, base_hi = (int(a[:2]) - 12) * 60 + int(a[3:]), (int(b[:2]) - 12) * 60 + int(b[3:])
    while True:
        lo, hi = base_lo - int(rng.integers(0, JITTER_MINUTES)), base_hi + int(rng.integers(0, JITTER_MINUTES))
        export = lg.fetch(svc, lo, hi)
        if lg.MIN_BYTES <= len(export) <= lg.MAX_BYTES:
            break
    w = win(svc, lo, hi, len(export))
    versions = lg.re.findall(r"deploy: .*?version (\S+) \(", export)
    bad = next(i.bad_version for i in corpus.INCIDENTS if i.service == svc)
    return {"type": "deploy", "window": w, "needle": svc, "expectStrings": [bad],
            "rejectStrings": sorted(set(versions) - {bad}),
            "text": (f"Errors in {svc} started climbing at about {spike} UTC. Using the {where(w)}, which version "
                     f"was rolled out most recently before the errors started?")}


def independent_items(rng: np.random.Generator, planted: list[dict]) -> list[dict]:
    """8 items: two count_5xx among the first four, the other six a shuffled mix of the five other types."""
    first_errors = [p for p in planted if p["kind"] == "first_error"]
    roots = [p for p in planted if p["kind"] == "root_cause"]
    rng.shuffle(first_errors)
    rng.shuffle(roots)
    spikes = [str(s) for s in rng.permutation(sorted(lg.SPIKES))]
    others = [*INDEPENDENT_KINDS, INDEPENDENT_KINDS[rng.integers(len(INDEPENDENT_KINDS))]]
    others = [str(k) for k in rng.permutation(others)]
    count_slots = {int(i) for i in rng.choice(4, 2, replace=False)}
    seen: set[int] = set()
    items = []
    for slot in range(8):
        kind = "count_5xx" if slot in count_slots else others.pop()
        items.append({"count_5xx": lambda: count_item(rng, seen),
                      "first_error": lambda: first_error_item(rng, first_errors.pop()),
                      "root_cause": lambda: root_cause_item(rng, roots.pop()),
                      "top_endpoint": lambda: top_endpoint_item(rng),
                      "slowest": lambda: slowest_item(rng),
                      "deploy": lambda: deploy_item(rng, spikes.pop())}[kind]())
    return items


def extra_items(instance: int, planted: list[dict], first8: list[dict]) -> list[dict]:
    """Items 9-16 of a k=16 task: unlimited types always, needle types only while an unused needle remains."""
    rng = np.random.default_rng(SEED + 1000 + instance)
    used = {it["needle"] for it in first8 if "needle" in it}
    pools = {"first_error": [p for p in planted if p["kind"] == "first_error" and p["rid"] not in used],
             "root_cause": [p for p in planted if p["kind"] == "root_cause" and p["rid"] not in used],
             "deploy": [svc for svc in sorted(lg.SPIKES) if svc not in used]}
    for pool in pools.values():
        rng.shuffle(pool)
    seen = {it["expectNumbers"][0][0] for it in first8 if it["type"] == "count_5xx"}
    items = []
    for _ in range(K16_EXTRA):
        kinds = [*UNLIMITED_KINDS, *(k for k, pool in pools.items() if pool)]
        kind = kinds[rng.integers(len(kinds))]
        items.append({"count_5xx": lambda: count_item(rng, seen), "top_endpoint": lambda: top_endpoint_item(rng),
                      "slowest": lambda: slowest_item(rng),
                      "first_error": lambda: first_error_item(rng, pools["first_error"].pop()),
                      "root_cause": lambda: root_cause_item(rng, pools["root_cause"].pop()),
                      "deploy": lambda: deploy_item(rng, pools["deploy"].pop())}[kind]())
    return items


def deep_item(rng: np.random.Generator, parity: int, taken: set[tuple[str, int]]) -> dict:
    """Top 5xx path -> its 5xx count in a second window (N) -> a fact about minutes N..N+10 of another service."""
    while True:
        lo1, hi1, size1 = lg.window(rng, "api-gateway", (t := incident_time(rng)), t + 30)
        top = five_xx_by_path(lg.fetch("api-gateway", lo1, hi1)).most_common(2)
        if len(top) < 2 or top[0][1] - top[1][1] < 3:
            continue
        path = top[0][0]
        owner = corpus.PATHS[path]
        t2 = incident_time(rng, owner) if any(i.service == owner for i in corpus.INCIDENTS) \
            else rng.uniform(300, 4 * 3600 - 900)
        lo2, hi2, size2 = lg.window(rng, "api-gateway", t2, t2 + 30)
        if (lo2, hi2) == (lo1, hi1):
            continue
        n = five_xx_by_path(lg.fetch("api-gateway", lo2, hi2))[path]
        service = "search" if parity == 0 else "payments"
        if not DEEP_MIN_COUNT <= n <= DEEP_MAX_COUNT or (service, n) in taken:
            continue
        text3 = lg.fetch(service, n, n + 10)
        final = max(int(x) for x in lg.TOOK.findall(text3)) if parity == 0 else lg.level_count(text3, "WARN")
        if parity == 1 and final < DEEP_MIN_WARNS:
            continue
        break
    taken.add((service, n))
    w1, w2, w3 = win("api-gateway", lo1, hi1, size1), win("api-gateway", lo2, hi2, size2), win(service, n, n + 10, len(text3))
    ask = ("the largest query time (took=) in milliseconds" if parity == 0
           else "how many entries are at WARN level")
    text = (f"Step 1: in the {where(w1)}, find the endpoint path that returned the most 5xx responses. "
            f"Step 2: in the {where(w2)}, count the requests to that path (the answer to step 1) that returned a "
            f"5xx status. Step 3: let N be that count. In the {service} logs for the 10 minutes that start N "
            f"minutes after 12:00 UTC, find {ask}. Give the answer to step 3.")
    return {"type": "deep_took" if parity == 0 else "deep_warn", "windows": [w1, w2, w3],
            "steps": {"topPath": path, "count": n, "final": final}, "expectNumbers": [[final, 0]], "text": text}


def deep_items(rng: np.random.Generator) -> list[dict]:
    taken: set[tuple[str, int]] = set()
    return [deep_item(rng, i % 2, taken) for i in range(8)]


def chain_items(rng: np.random.Generator) -> list[dict]:
    """Four questions; the path, then two windows, come from the answer before."""
    while True:
        lo1, hi1, size1 = lg.window(rng, "api-gateway", (t := incident_time(rng)), t + 30)
        top = five_xx_by_path(lg.fetch("api-gateway", lo1, hi1)).most_common(2)
        if len(top) < 2 or top[0][1] - top[1][1] < 3:
            continue
        path = top[0][0]
        t2 = rng.uniform(300, 4 * 3600 - 900)
        lo2, hi2, size2 = lg.window(rng, "api-gateway", t2, t2 + 30)
        if (lo2, hi2) == (lo1, hi1):
            continue
        n2 = five_xx_by_path(lg.fetch("api-gateway", lo2, hi2))[path]
        if not 5 <= n2 <= 200:
            continue
        search = lg.fetch("search", n2, n2 + 10)
        took = max(int(x) for x in lg.TOOK.findall(search))
        m = took % 200
        payments = lg.fetch("payments", m, m + 10)
        warns = lg.level_count(payments, "WARN")
        if warns >= 2:
            break
    w1, w2 = win("api-gateway", lo1, hi1, size1), win("api-gateway", lo2, hi2, size2)
    return [
        {"type": "top_endpoint", "window": w1, "expectStrings": [path],
         "rejectStrings": sorted(set(corpus.PATHS) - {path}),
         "text": f"In the {where(w1)}, which endpoint path returned the most 5xx responses?"},
        {"type": "count_on_path", "window": w2, "expectNumbers": [[n2, 0]],
         "text": (f"In the {where(w2)}, how many requests to that endpoint path (the answer to question 1) "
                  f"returned a 5xx status?")},
        {"type": "slowest_at", "window": win("search", n2, n2 + 10, len(search)), "expectNumbers": [[took, 0]],
         "text": ("Let N be the answer to question 2. In the search logs for the 10 minutes that start N minutes "
                  "after 12:00 UTC, what was the largest query time (took=) in milliseconds?")},
        {"type": "warn_count_at", "window": win("payments", m, m + 10, len(payments)), "expectNumbers": [[warns, 0]],
         "text": ("Let M be the answer to question 3 modulo 200. In the payments logs for the 10 minutes that "
                  "start M minutes after 12:00 UTC, how many entries are at WARN level?")},
    ]


def numbered(items: list[dict]) -> str:
    return "\n".join(f"{i}. {it['text']}" for i, it in enumerate(items, 1))


def answer_lines(k: int, synth: bool) -> str:
    lines = ", ".join(f"`A{i}: <answer>`" for i in range(1, k + 1))
    tail = ", then `S: <the difference as a number>`" if synth else ""
    return (f"End your reply with these lines, one per line, and nothing after them: {lines}{tail}. "
            "Put only the value after the colon.")


def note_instruction() -> str:
    return (f"For each question, also write an incident note of {NOTE_WORDS[0]} to {NOTE_WORDS[1]} words "
            "covering the question, the steps taken, the evidence (quote the relevant log lines), the "
            "answer, and a recommended next step. End each note with a final line in the form "
            "`Answer: <value>`, with only the value after the colon. Save each note as a Markdown artifact "
            "named `note-<n>.md` (`note-1.md` for question 1, and so on). Do not paste the notes into your "
            "reply.\n\n")


def task(regime: str, instance: int, items: list[dict], counts: list[int] | None = None) -> dict:
    k = len(items)
    synth, extra = None, {}
    if regime == "chain":
        body = (f"Answer these {k} questions in order. Each one depends on the answer before it.\n\n"
                f"{numbered(items)}\n\n{answer_lines(k, False)}")
    elif regime == "deep":
        body = (f"Answer these {k} investigations. They are independent of each other, but each one has three "
                "steps and every step uses the answer to the step before it. Give only the final answer of "
                f"each investigation.\n\n{numbered(items)}\n\n{answer_lines(k, False)}")
    else:
        a, b = counts
        body = (f"Answer these {k} questions. They are independent of each other.\n\n{numbered(items)}\n\n"
                f"Then one more: of the two windows in questions {a} and {b}, which had more 5xx responses, and by "
                f"how many? On the S line give only the difference.\n\n"
                f"{note_instruction() if regime == 'notes' else ''}{answer_lines(k, True)}")
        x, y = (items[n - 1]["expectNumbers"][0][0] for n in (a, b))
        assert x != y
        synth = {"expectNumbers": [[abs(x - y), 0]]}
        extra = {"synthQuestions": [a, b]}
    return {"taskId": f"fan-{regime}-k{k}-i{instance}", "regime": regime, "k": k, "instance": instance,
            "turns": [lg.LEAD + body], "items": [{key: v for key, v in it.items() if key != "text"} for it in items],
            "synth": synth, **extra}


def item_kb(item: dict) -> int:
    return sum(w["bytes"] for w in item.get("windows", [item.get("window")])) // 1000


def instance_tasks(instance: int, planted: list[dict]) -> dict[tuple[str, int], dict]:
    items = independent_items(np.random.default_rng(SEED + instance), planted)
    counts = [n for n, it in enumerate(items[:4], 1) if it["type"] == "count_5xx"]
    out = {}
    for regime in ("lookup", "notes"):
        for k in (4, 8):
            out[(regime, k)] = task(regime, instance, items[:k], counts)
    if instance <= K16_INSTANCES:
        out[("notes", 16)] = task("notes", instance, items + extra_items(instance, planted, items[:8]), counts)
    deep = deep_items(np.random.default_rng([SEED + instance, 1]))
    for k in (4, 8):
        out[("deep", k)] = task("deep", instance, deep[:k])
    out[("chain", 4)] = task("chain", instance, chain_items(np.random.default_rng([SEED + instance, 2])))
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    planted = corpus.build().planted
    by_instance = {i: instance_tasks(i, planted) for i in range(1, INSTANCES + 1)}
    tasks = [by_instance[i][cell] for cell in CELLS for i in range(1, INSTANCES + 1)]
    tasks += [by_instance[i][("notes", 16)] for i in range(1, K16_INSTANCES + 1)]
    (OUT / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    for t in tasks:
        print(t["taskId"], [it["type"] for it in t["items"]], "KB", [item_kb(it) for it in t["items"]])
    print(f"\n{'task':<20}" + "".join(f"{'i' + str(i):>7}" for i in range(1, INSTANCES + 1)) + "   (total export KB)")
    for regime, k in [*CELLS, ("notes", 16)]:
        row = [sum(item_kb(it) for it in by_instance[i][(regime, k)]["items"]) if (regime, k) in by_instance[i] else ""
               for i in range(1, INSTANCES + 1)]
        print(f"{f'{regime}-k{k}':<20}" + "".join(f"{v:>7}" for v in row))
    assert api.MAX_WINDOW_MINUTES >= 10


if __name__ == "__main__":
    main()
