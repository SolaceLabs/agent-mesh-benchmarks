"""Replay stored session histories under the batched-placeholder rule at several thresholds.

  python -m analysis.stub_threshold .state/long-*-sam-*/agent-sessions.db ...

For every session and every turn, the history the next turn's first call would replay is built from the stored
messages (Agent Mesh's agent-sessions.db). For each threshold (0 = today's rule: every earlier result is a
placeholder) it reports how many turns rewrite earlier history (a cache break on Gemini), and how many raw
tool-result bytes the first call of a turn carries beyond the placeholders (the extra prompt).
"""

import collections
import json
import sqlite3
import statistics as st
import sys

THRESHOLDS = [0, 8 * 1024, 16 * 1024, 24 * 1024, 32 * 1024, 48 * 1024]
PLACEHOLDER = 196


def sessions(db: str):
    con = sqlite3.connect(db)
    rows = collections.defaultdict(list)
    for sid, msg in con.execute("select session_id, message from session_messages order by session_id, seq"):
        rows[sid].append(json.loads(msg))
    return rows.values()


def turns(messages):
    """Tool-result sizes per turn; a turn starts at a user message that is not a tool result."""
    out = []
    for m in messages:
        if m.get("Role") == "user":
            out.append([])
        elif m.get("Role") == "tool" and out:
            out[-1].append(len(m.get("Content") or ""))
    return out


def view(sizes, threshold):
    """Which replayed results are raw under the rule, as a tuple of booleans, and the raw bytes kept."""
    if threshold == 0:
        return tuple(False for _ in sizes), 0
    total = sum(sizes)
    boundary = total // threshold * threshold
    raw, start, kept = [], 0, 0
    for s in sizes:
        r = start >= boundary
        raw.append(r)
        kept += s if r else 0
        start += s
    return tuple(raw), kept


def main() -> None:
    for db in sys.argv[1:]:
        per_t = {t: {"rewrites": [], "kept": [], "maxkept": 0} for t in THRESHOLDS}
        n_sessions, n_turns = 0, 0
        for messages in sessions(db):
            ts = turns(messages)
            if len(ts) < 3:
                continue
            n_sessions += 1
            n_turns += len(ts) - 1
            for t in THRESHOLDS:
                prev, rewrites = None, 0
                for k in range(1, len(ts)):
                    sizes = [s for turn in ts[:k] for s in turn]
                    raw, kept = view(sizes, t)
                    if prev is not None and raw[:len(prev)] != prev:
                        rewrites += 1
                    if prev is not None and t == 0 and ts[k - 1]:
                        rewrites += 1
                    prev = raw
                    per_t[t]["kept"].append(kept)
                    per_t[t]["maxkept"] = max(per_t[t]["maxkept"], kept)
                per_t[t]["rewrites"].append(rewrites / (len(ts) - 1))
        name = db.split("/")[-2][:58]
        print(f"== {name}  sessions {n_sessions}, turns per session {n_turns / max(1, n_sessions):.0f}")
        for t in THRESHOLDS:
            d = per_t[t]
            label = "today (every turn)" if t == 0 else f"{t // 1024} KB batches"
            print(f"  {label:19} turns that rewrite history {st.mean(d['rewrites']):5.0%}   raw kept per call: "
                  f"mean {st.mean(d['kept']) / 1024:5.1f} KB, max {d['maxkept'] / 1024:5.1f} KB")


if __name__ == "__main__":
    main()
