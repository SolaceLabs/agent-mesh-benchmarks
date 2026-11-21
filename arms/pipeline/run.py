"""The event-feed monitor written as a LangGraph pipeline: what a LangChain team would
build instead of an agent. Per heartbeat, SQL over events.csv computes rules R1-R6
and lists the window's complaints (the same SQL as SAM's FeedMonitor workflow),
then, only when there are complaints, one direct model call with the same judge
instruction decides R7. No agent loop, no tools, no history.

  BENCH_ANTHROPIC_BASE_URL=http://127.0.0.1:8931 python -m arms.pipeline.run \
      --set session --model claude-sonnet-5-5 --repeats 3 --out results/feed/<model>/lg-pipeline-session.jsonl
"""

import argparse
import json
import os
import pathlib
import sqlite3
import time
import traceback
from typing import TypedDict

import pandas as pd
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from arms.da.agent import UsageRecorder
from common import pricing, records
from datasets_registry import FEED, grade, load_specs
from feed.grade import _json_objects
from feed.rules import JUDGE
from feed.sql import COMPLAINTS_SQL, RULES_SQL

JUDGE_FORMAT = 'Reply with only a JSON object: {"event_ids": ["..."]}.'


class Beat(TypedDict, total=False):
    start: str
    end: str
    notifications: list[dict]
    complaints: list[dict]
    escalations: list[str]


def build(db: sqlite3.Connection, llm: ChatAnthropic):
    def rules(s: Beat) -> Beat:
        rows = db.execute(RULES_SQL.format(start=s["start"], end=s["end"])).fetchall()
        found = db.execute(COMPLAINTS_SQL.format(start=s["start"], end=s["end"])).fetchall()
        return {"notifications": [{"event_id": e, "rule": r} for e, r in rows],
                "complaints": [{"event_id": e, "text": t} for e, t in found]}

    def judge(s: Beat) -> Beat:
        reply = llm.invoke([SystemMessage(JUDGE), HumanMessage(json.dumps(s["complaints"]) + "\n\n" + JUDGE_FORMAT)])
        text = reply.content if isinstance(reply.content, str) else "".join(
            b.get("text", "") for b in reply.content if isinstance(b, dict))
        ids = next((o["event_ids"] for o in _json_objects(text) if isinstance(o, dict) and "event_ids" in o), [])
        return {"escalations": [e for e in ids if isinstance(e, str)]}

    g = StateGraph(Beat)
    g.add_node("rules", rules)
    g.add_node("judge", judge)
    g.add_edge(START, "rules")
    g.add_conditional_edges("rules", lambda s: "judge" if s["complaints"] else END)
    g.add_edge("judge", END)
    return g.compile()


def run_attempt(spec: dict, model: str, repeat: int, max_tokens: int) -> dict:
    df = pd.read_csv(FEED / "events.csv")
    db = sqlite3.connect(":memory:", check_same_thread=False)
    df.to_sql("events", db, index=False)
    llm = ChatAnthropic(model=model, max_tokens=max_tokens, timeout=600, max_retries=4, streaming=True,
                        api_key=os.environ.get("ANTHROPIC_API_KEY"),
                        base_url=os.environ.get("BENCH_ANTHROPIC_BASE_URL") or None)
    graph = build(db, llm)
    recorder = UsageRecorder()
    t0 = time.time()
    turns, status, error, bounds = [], "ok", None, []
    try:
        for beat in spec["turnSpecs"]:
            ts = time.time()
            bounds.append(len(recorder.calls))
            out = graph.invoke({"start": beat["start"], "end": beat["end"]}, config={"callbacks": [recorder]})
            text = json.dumps({"notifications": out.get("notifications", []),
                               "escalations": out.get("escalations", [])})
            turns.append({"text": text, "seconds": round(time.time() - ts, 3)})
    except Exception as e:  # recorded, never averaged in silently
        status, error = "error", f"{type(e).__name__}: {e}"[:2000]
        traceback.print_exc()
    bounds.append(len(recorder.calls))
    return {
        "arm": "lg-pipeline", "model": model, "dataset": spec["dataset"], "taskId": spec["taskId"],
        "repeat": repeat, "status": status, "error": error, "turns": turns, "startedAt": t0,
        "seconds": round(time.time() - t0, 2), "usage": pricing.summarize(model, recorder.calls),
        "turnUsage": [pricing.summarize(model, recorder.calls[a:b]) for a, b in zip(bounds, bounds[1:])],
        "toolCalls": 0, "toolCallsByName": {}, "observedModel": sorted(recorder.models), "files": {},
        "extra": {"usageSources": sorted(recorder.sources)}, "grade": grade(spec, turns, {}),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--max-tokens", type=int, default=128000)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = pathlib.Path(args.out)
    done = records.done_keys(out)
    specs = load_specs("feed", args.set, "da")
    for r in range(args.repeats):
        for s in specs:
            if (s["taskId"], r) in done:
                continue
            rec = run_attempt(s, args.model, r, args.max_tokens)
            records.append(out, rec)
            u, g = rec["usage"], rec["grade"]
            print(f"{rec['taskId']} r{r} {rec['status']} P={g['precision']} R={g['recall']} calls={u['llmCalls']} "
                  f"${u['costUsd'] or 0:.4f} {rec['seconds']}s", flush=True)


if __name__ == "__main__":
    main()
