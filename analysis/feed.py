"""Summarise event-feed records: notification quality, cost and context per monitored day.

A session arm has one record per day (24 heartbeats); a fresh arm has one record
per heartbeat, joined here into days by repeat and re-graded as one day so a
duplicate across heartbeats still counts. Prompt sizes over Haiku's 100k price
tier are counted from the arm's tap log.

  python -m analysis.feed results/feed/claude-sonnet-5-5
"""

import json
import pathlib
import statistics
import sys
from collections import defaultdict

from feed.grade import grade_turns

TIER = 100_000
# A decision-node arm makes no chat-model call: every ledger row is a Jev decision,
# which the ledger prices at the chat model's rates. Jev 1.13 via OpenRouter cost
# $0.0028 over 122 decisions on the key's usage counter (triage study, 2026-10-30).
JEV_PER_DECISION = 0.000023


def _records(path: pathlib.Path) -> list[dict]:
    return [r for r in (json.loads(l) for l in path.read_text().splitlines() if l.strip())
            if r.get("dataset") == "feed" and r.get("repeat", 0) >= 0]


def _index(r: dict) -> int:
    """Heartbeat index of a record's first turn: a fresh record feed-hHH covers the
    hour ending at HH, and feed-h00 is the day's last heartbeat."""
    tid = r["taskId"]
    if not tid.startswith("feed-h"):
        return 0
    hh = int(tid[len("feed-h"):])
    return 23 if hh == 0 else hh - 1


def _days(recs: list[dict], specs: list[dict]) -> list[dict]:
    """One entry per monitored day: its turns in heartbeat order with their specs."""
    by_repeat: dict[int, list[dict]] = defaultdict(list)
    for r in recs:
        by_repeat[r["repeat"]].append(r)
    days = []
    for repeat, rs in sorted(by_repeat.items()):
        turns, turn_specs, statuses = [], [], set()
        for r in sorted(rs, key=_index):
            i = _index(r)
            turns += r["turns"]
            turn_specs += specs[i:i + len(r["turns"])]
            statuses.add(r["status"])
        days.append({"repeat": repeat, "turns": turns, "specs": turn_specs,
                     "cost": sum(r["usage"]["costUsd"] or 0 for r in rs),
                     "calls": sum(r["usage"]["llmCalls"] for r in rs),
                     "output": sum(r["usage"]["output"] for r in rs),
                     "peakPrompt": max(r["usage"]["peakPrompt"] for r in rs),
                     "statuses": statuses, "complete": len(turns)})
    return days


def _tap_over_tier(path: pathlib.Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    over = total = 0
    for line in path.read_text().splitlines():
        try:
            u = (json.loads(line).get("usage") or {})
        except json.JSONDecodeError:
            continue
        if not u:
            continue
        prompt = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
        total += 1
        over += prompt > TIER
    return over, total


def summarize(result_dir: pathlib.Path) -> dict:
    from datasets_registry import load_specs

    specs = load_specs("feed", "session", "sam")[0]["turnSpecs"]
    out = {}
    for path in sorted(result_dir.glob("*.jsonl")):
        if path.name.startswith("tap-") or path.name.endswith(".warmup.jsonl"):
            continue
        recs = _records(path)
        if not recs:
            continue
        arm = path.stem
        days = _days(recs, specs)
        if "jev" in arm:
            for d in days:
                d["cost"] = d["calls"] * JEV_PER_DECISION
        grades = [grade_turns(d["specs"], d["turns"]) for d in days]
        seconds = sorted(t["seconds"] for d in days for t in d["turns"])
        over, total = _tap_over_tier(result_dir / f"tap-{arm}.jsonl")
        mean = lambda xs: round(statistics.mean(xs), 4) if xs else None  # noqa: E731
        out[arm] = {
            "days": len(days), "heartbeats": [d["complete"] for d in days],
            "statuses": sorted(set().union(*(d["statuses"] for d in days))),
            "precision": mean([g["precision"] for g in grades]), "recall": mean([g["recall"] for g in grades]),
            "f1": mean([g["f1"] for g in grades]),
            "falseAlarmsPerDay": mean([g["falseAlarms"] for g in grades]),
            "duplicatesPerDay": mean([g["duplicates"] for g in grades]),
            "sameReplyRepeatsPerDay": mean([g["sameReplyRepeats"] for g in grades]),
            "missesPerDay": mean([g["misses"] for g in grades]),
            "quietCorrect": f"{sum(g['quietCorrect'] for g in grades)}/{sum(g['quietHeartbeats'] for g in grades)}",
            "unparsedReplies": sum(g["unparsed"] for g in grades),
            "costPerDay": mean([d["cost"] for d in days]),
            "llmCallsPerDay": mean([d["calls"] for d in days]),
            "outputPerDay": mean([d["output"] for d in days]),
            "peakPrompt": max(d["peakPrompt"] for d in days),
            "heartbeatP50s": seconds[len(seconds) // 2] if seconds else None,
            "heartbeatP90s": seconds[int(len(seconds) * 0.9)] if seconds else None,
            "tapCallsOver100k": f"{over}/{total}",
        }
    return out


def main() -> None:
    for d in sys.argv[1:]:
        print(json.dumps(summarize(pathlib.Path(d)), indent=1))


if __name__ == "__main__":
    main()
