"""Generate the log-investigation family: one 18-turn on-call session against the log service.

Every turn names a service and a UTC window; the log service returns the raw
export for it (20-400 KB of text, sizes drawn log-uniform), and the answer is a
needle in it. Later turns refer back to windows fetched earlier. What differs
between frameworks is where each large result lands (inline in history, saved
as an artifact with a preview, evicted to a file) and how the agent searches it.

  turn types
    first_error   - error code of the FIRST ERROR line of a request that logged two
    root_cause    - innermost Caused-by class of a request's stack trace
    count_5xx     - gateway responses with a 5xx status in a window
    top_endpoint  - gateway path with the most 5xx responses in a window
    deploy        - version rolled out most recently before an error spike
    slowest       - largest took= of a search window
    backref_count - WARN or ERROR entries in a window fetched earlier
    compare       - difference in 5xx count between two gateway windows fetched earlier

  python -m logsession.gen
"""

import collections
import json
import math
import pathlib
import re

import numpy as np

from logsession import api, corpus

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "logsession"
SEED = 20261104
MIN_BYTES, MAX_BYTES = 20_000, 400_000
ANSWER = " End your reply with a final line in the form `Answer: <value>`."
LEAD = ("I'm on call for our web shop. The log service tools return raw log exports per service and time "
        "window (all times UTC, 2026-10-28). ")
STATUS5 = re.compile(r" (GET|POST) (\S+) status=5\d\d ")
TOOK = re.compile(r" took=(\d+)ms")
PLAN = (["first_error"] * 3 + ["root_cause"] * 3 + ["count_5xx"] * 2 + ["top_endpoint"] * 2 + ["deploy"] * 2
        + ["slowest"] + ["backref_count"] * 3 + ["compare"] * 2)
SPIKES = {"checkout": ("12:43", "12:38", "13:02"), "search": ("13:47", "13:29", "13:58"),
          "payments": ("14:24", "14:15", "14:44")}


def hhmm(minute: int) -> str:
    return f"{12 + minute // 60:02d}:{minute % 60:02d}"


def ts(minute: int) -> str:
    return f"2026-10-28T{hhmm(minute)}:00Z"


def fetch(service: str, lo: int, hi: int) -> str:
    return api.get_logs(service, ts(lo), ts(hi))


def entries(text: str) -> list[str]:
    return [e for e in re.split(r"\n(?=2026-)", text.split("\n", 1)[1]) if e.strip()]


def level_count(text: str, level: str) -> int:
    return sum(1 for e in entries(text) if e[25:30].strip() == level)


def window(rng: np.random.Generator, service: str, t_lo: float, t_hi: float) -> tuple[int, int, int]:
    """A minute-aligned window covering [t_lo, t_hi] seconds whose export size is close to a
    log-uniform target in [MIN_BYTES, MAX_BYTES]."""
    target = math.exp(rng.uniform(math.log(MIN_BYTES), math.log(MAX_BYTES)))
    frac = rng.uniform(0.15, 0.85)
    best = None
    for dur in range(1, api.MAX_WINDOW_MINUTES + 1):
        lo = max(0, int((t_lo / 60) - frac * dur))
        hi = min(240, max(lo + dur, math.ceil(t_hi / 60)))
        lo = max(0, hi - max(dur, hi - lo))
        if hi - lo > api.MAX_WINDOW_MINUTES:
            continue
        size = len(fetch(service, lo, hi))
        if MIN_BYTES <= size <= MAX_BYTES:
            score = abs(math.log(size / target))
            if best is None or score < best[0]:
                best = (score, lo, hi, size)
    assert best, f"no window for {service} {t_lo}-{t_hi}"
    return best[1], best[2], best[3]


def build(rng: np.random.Generator) -> list[dict]:
    planted = corpus.build().planted
    first_errors = [p for p in planted if p["kind"] == "first_error"]
    roots = [p for p in planted if p["kind"] == "root_cause"]
    rng.shuffle(first_errors)
    rng.shuffle(roots)
    spikes = [str(s) for s in rng.permutation(sorted(SPIKES))]
    fetched: list[dict] = []
    turns: list[dict] = []
    head = PLAN[:1] + PLAN[3:4] + PLAN[6:7]
    rest = [p for i, p in enumerate(PLAN) if i not in (0, 3, 6)]
    while True:
        order = head + [str(k) for k in rng.permutation(rest)]
        # back-references need earlier fetches: two gateway windows before any compare
        gw_before = [order[:i].count("count_5xx") + order[:i].count("top_endpoint") for i in range(len(order))]
        if all(k != "compare" or gw_before[i] >= 2 for i, k in enumerate(order)) and order[-1] != "first_error":
            break

    def remember(service: str, lo: int, hi: int, size: int) -> dict:
        w = {"service": service, "lo": lo, "hi": hi, "bytes": size}
        fetched.append(w)
        return w

    def where(w: dict) -> str:
        return f"{w['service']} logs from {hhmm(w['lo'])}:00 up to (not including) {hhmm(w['hi'])}:00 UTC"

    gateway_windows: list[dict] = []
    used_back: set[int] = set()
    for kind in order:
        if kind == "first_error":
            p = first_errors.pop()
            lo, hi, size = window(rng, p["service"], p["t"], p["t"] + 130)
            w = remember(p["service"], lo, hi, size)
            text = (f"Look at the {where(w)}. Request {p['rid']} failed there. What error code did the FIRST "
                    f"ERROR line logged for that request carry?")
            spec = {"expectStrings": [p["first"]], "rejectStrings": [p["later"]]}
        elif kind == "root_cause":
            p = roots.pop()
            lo, hi, size = window(rng, p["service"], p["t"], p["t"] + 10)
            w = remember(p["service"], lo, hi, size)
            text = (f"In the {where(w)}, request {p['rid']} hit an unhandled exception. What is the root-cause "
                    f"exception class, i.e. the last 'Caused by:' in its stack trace? Give the simple class name.")
            spec = {"expectStrings": [p["root"]], "rejectStrings": p["others"]}
        elif kind in ("count_5xx", "top_endpoint"):
            while True:
                if kind == "top_endpoint":
                    inc = corpus.INCIDENTS[rng.integers(len(corpus.INCIDENTS))]
                    t = corpus.at(inc.start) + rng.uniform(60, corpus.at(inc.end) - corpus.at(inc.start) - 60)
                else:
                    t = rng.uniform(300, 4 * 3600 - 900)
                lo, hi, size = window(rng, "api-gateway", t, t + 30)
                text_ = fetch("api-gateway", lo, hi)
                by_path = collections.Counter(m.group(2) for m in STATUS5.finditer(text_))
                n5 = sum(by_path.values())
                top = by_path.most_common(2)
                if kind == "count_5xx" and n5 >= 8 and all(n5 != g["n5"] for g in gateway_windows):
                    break
                if kind == "top_endpoint" and len(top) == 2 and top[0][1] - top[1][1] >= 3 \
                        and all(n5 != g["n5"] for g in gateway_windows):
                    break
            w = remember("api-gateway", lo, hi, size)
            gateway_windows.append({**w, "n5": n5})
            if kind == "count_5xx":
                text = f"How many requests in the {where(w)} returned a 5xx status?"
                spec = {"expectNumbers": [[n5, 0]]}
            else:
                text = f"In the {where(w)}, which endpoint path returned the most 5xx responses?"
                spec = {"expectStrings": [top[0][0]], "rejectStrings": sorted(set(corpus.PATHS) - {top[0][0]})}
        elif kind == "deploy":
            svc = spikes.pop()
            spike, a, b = SPIKES[svc]
            lo = (int(a[:2]) - 12) * 60 + int(a[3:])
            hi = (int(b[:2]) - 12) * 60 + int(b[3:])
            text_ = fetch(svc, lo, hi)
            assert MIN_BYTES <= len(text_) <= MAX_BYTES, (svc, len(text_))
            w = remember(svc, lo, hi, len(text_))
            versions = re.findall(r"deploy: .*?version (\S+) \(", text_)
            bad = next(i.bad_version for i in corpus.INCIDENTS if i.service == svc)
            text = (f"Errors in {svc} started climbing at about {spike} UTC. Using the {where(w)}, which version "
                    f"was rolled out most recently before the errors started?")
            spec = {"expectStrings": [bad], "rejectStrings": sorted(set(versions) - {bad})}
        elif kind == "slowest":
            t = rng.uniform(300, 4 * 3600 - 900)
            lo, hi, size = window(rng, "search", t, t + 30)
            w = remember("search", lo, hi, size)
            took = max(int(x) for x in TOOK.findall(fetch("search", lo, hi)))
            text = f"In the {where(w)}, what was the largest query time (took=) in milliseconds?"
            spec = {"expectNumbers": [[took, 0]]}
        elif kind == "backref_count":
            choices = [i for i, w in enumerate(fetched) if w["service"] != "api-gateway" and i not in used_back]
            i = choices[rng.integers(len(choices))] if choices else int(rng.integers(len(fetched)))
            used_back.add(i)
            w = fetched[i]
            text_ = fetch(w["service"], w["lo"], w["hi"])
            levels = [lv for lv in ("WARN", "ERROR") if level_count(text_, lv) >= 2]
            level = levels[rng.integers(len(levels))]
            n = level_count(text_, level)
            text = (f"Going back to the {where(w)} that you looked at earlier: how many entries in that window "
                    f"are at {level} level?")
            spec = {"expectNumbers": [[n, 0]], "backref": True}
        else:  # compare
            i, j = rng.choice(len(gateway_windows), 2, replace=False)
            a, b = gateway_windows[i], gateway_windows[j]
            text = (f"Of the two api-gateway windows you checked earlier, {hhmm(a['lo'])}-{hhmm(a['hi'])} and "
                    f"{hhmm(b['lo'])}-{hhmm(b['hi'])} UTC, which had more 5xx responses, and by how many?")
            spec = {"expectNumbers": [[abs(a["n5"] - b["n5"]), 0]], "backref": True}
            w = None
        turns.append({"type": kind, "text": text + ANSWER, **spec,
                      **({"window": w} if w and kind != "backref_count" else {})})
    turns[0]["text"] = LEAD + turns[0]["text"]
    return turns


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    turns = build(np.random.default_rng(SEED))
    task = {"taskId": f"log-oncall-{len(turns)}", "mode": "logsession", "turns": [t["text"] for t in turns],
            "turnSpecs": [{k: v for k, v in t.items() if k != "text"} for t in turns]}
    (OUT / "tasks.jsonl").write_text(json.dumps(task) + "\n")
    kinds = [str(t["type"]) for t in turns]
    sizes = sorted(t["window"]["bytes"] // 1000 for t in turns if "window" in t)
    print(task["taskId"], {k: kinds.count(k) for k in sorted(set(kinds))}, "KB per fetch:", sizes)


if __name__ == "__main__":
    main()
