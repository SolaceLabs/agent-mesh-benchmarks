"""Run fan-out tasks through a running SAM, one attempt at a time, and write one record per attempt.

Start SAM first (arms/sam/up.sh). Attempts run sequentially because wall-clock
(`turnSeconds`, send to final response) is a measured quantity; repeats are
interleaved (repeat 0 of every task, then repeat 1, ...). One attempt can use
several models (an orchestrator delegating to peers), so every ledger call is
priced by its own model: `usage.costUsd` is that sum, `usage.byModel` splits it,
and `calls` lists each LLM call in completion order with the ledger's optional
columns (agent, task, timing) when the schema has them. The other usage fields
keep the shape analysis/tap_check.py reads. A timed-out task is cancelled through the gateway
(POST /api/v1/tasks/{taskId}:cancel) so it stops spending; `cancelled` records whether that was accepted.

The ledger's model_name is NULL when the call used a platform model configuration,
so a missing name is looked up in token_spend_ledger_details (resolved_model_name,
then the sent/requested model name) and, failing that, taken to be --model; each
call records which (`modelSource`) and the record counts the last case in
`unpricedFallbackCalls`.

  python -m fanout.run --arm sam-orch --set all:k4@i1 --model claude-sonnet-5-5 \
      --platform-db $BENCH_STATE_DIR/home/data/platform.db --repeats 3 --warmup \
      --out results/fanout/sam-orch.jsonl
"""

import argparse
import pathlib
import sqlite3
import time
import traceback

from arms.sam.client import SamClient
from arms.sam.run import usage_from_final
from common import pricing, records
from common.pricing import CallUsage
from fanout import specs
from fanout.grade import grade

TURN_TIMEOUT_S = 900
DETAIL_SETTLE_S = 10.0
DETAILS_TABLE = "token_spend_ledger_details"
SENT_MODEL_COLUMNS = ("sent_model_name", "requested_model_name")
FAMILIES = ("haiku", "sonnet")
TOKEN_COLUMNS = ("uncached_input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")
OPTIONAL_COLUMNS = ("agent_name", "agent_id", "task_id", "started_time", "duration_ms", "component", "caller")
BY_MODEL_FIELDS = ("llmCalls", "uncachedInput", "cacheRead", "cacheWrite", "output", "peakPrompt", "costUsd")


def price_key(model_name: str) -> str | None:
    """The PRICES key for a ledger model name: exact, else a key inside the name, else the haiku/sonnet family."""
    name = (model_name or "").lower()
    if name in pricing.PRICES:
        return name
    for key in pricing.PRICES:
        if key in name:
            return key
    for family in FAMILIES:
        if family in name:
            return next((key for key in pricing.PRICES if family in key), None)
    return None


def call_cost(model_name: str, usage: CallUsage) -> float | None:
    key = price_key(model_name)
    return None if key is None else pricing.call_cost(key, usage)


def price_calls(calls: list[tuple[CallUsage, str]]) -> dict:
    """Total cost and per-model summary, each call priced at its own model's rates.

    A call whose model has no published rates makes costUsd None and is reported
    under its raw name (or "unknown") with costUsd None."""
    groups: dict[str, list[CallUsage]] = {}
    for usage, model_name in calls:
        groups.setdefault(price_key(model_name) or model_name or "unknown", []).append(usage)
    by_model = {key: {f: pricing.summarize(key, group)[f] for f in BY_MODEL_FIELDS} for key, group in groups.items()}
    costs = [call_cost(model_name, usage) for usage, model_name in calls]
    return {"costUsd": None if None in costs else round(sum(costs), 6), "byModel": by_model}


def ledger_detail(platform_db: pathlib.Path, trace_ids: list[str], fallback_model: str) -> list[dict]:
    """One dict per LLM call of the given traces, in completion order, read straight from the ledger.

    The model is the ledger's model_name, else the details table's resolved then sent/requested
    name, else `fallback_model`; `modelSource` says which. The details rows are filed by a
    background batch, so a call with no name is re-read for up to DETAIL_SETTLE_S."""
    if not trace_ids or not platform_db.exists():
        return []
    deadline = time.time() + DETAIL_SETTLE_S
    while True:
        rows = read_ledger(platform_db, trace_ids)
        can_resolve = bool(rows) and any(c in rows[0] for c in ("resolved_model_name", *SENT_MODEL_COLUMNS))
        if not can_resolve or all(pick_model(r) for r in rows) or time.time() >= deadline:
            break
        time.sleep(1)
    return [call_dict(r, fallback_model) for r in rows]


def read_ledger(platform_db: pathlib.Path, trace_ids: list[str]) -> list[dict]:
    try:
        return query_ledger(platform_db, trace_ids, with_details=True)
    except sqlite3.Error:
        return query_ledger(platform_db, trace_ids, with_details=False)


def query_ledger(platform_db: pathlib.Path, trace_ids: list[str], with_details: bool) -> list[dict]:
    db = sqlite3.connect(f"file:{platform_db}?mode=ro", uri=True, timeout=10)
    try:
        have = {row[1] for row in db.execute("PRAGMA table_info(token_spend_ledger)")}
        extra = [c for c in (*OPTIONAL_COLUMNS, "model_config_id") if c in have]
        select = [f"l.{c}" for c in (*TOKEN_COLUMNS, "model_name", "completed_time", *extra)]
        select += detail_columns(db) if with_details else []
        join = f"LEFT JOIN {DETAILS_TABLE} d ON d.id = l.id" if any(c.startswith("d.") for c in select) else ""
        cursor = db.execute(f"SELECT {', '.join(select)} FROM token_spend_ledger l {join} "
                            f"WHERE l.trace_id IN ({','.join('?' * len(trace_ids))}) ORDER BY l.completed_time",
                            trace_ids)
        names = [c[0] for c in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]
    finally:
        db.close()


def detail_columns(db: sqlite3.Connection) -> list[str]:
    """`d.<column>` for the details table's resolved and sent model names, when the table has them."""
    have = {row[1] for row in db.execute(f"PRAGMA table_info({DETAILS_TABLE})")}
    if "id" not in have:
        return []
    return [f"d.{c}" for c in ("resolved_model_name", *SENT_MODEL_COLUMNS) if c in have]


def pick_model(row: dict) -> tuple[str, str] | None:
    """(modelSource, name) from the ledger row, else its details row; None when neither names the model."""
    sent = next((row[c] for c in SENT_MODEL_COLUMNS if row.get(c)), None)
    candidates = [("ledger", row["model_name"]), ("resolved", row.get("resolved_model_name")), ("requested", sent)]
    return next(((s, n.strip()) for s, n in candidates if n and n.strip()), None)


def call_dict(row: dict, fallback_model: str) -> dict:
    source, name = pick_model(row) or ("arg", fallback_model)
    usage = CallUsage(uncached=row["uncached_input_tokens"] or 0, cache_read=row["cache_read_tokens"] or 0,
                      cache_write=row["cache_write_tokens"] or 0, output=row["output_tokens"] or 0)
    cost = call_cost(name, usage)
    kept = {c: row[c] for c in ("completed_time", *OPTIONAL_COLUMNS, "model_config_id") if c in row}
    return {"model": name, "modelSource": source, "prompt": usage.prompt, "uncached": usage.uncached,
            "cacheRead": usage.cache_read, "cacheWrite": usage.cache_write, "output": usage.output,
            "costUsd": None if cost is None else round(cost, 6), **kept}


def usage_of(call: dict) -> CallUsage:
    return CallUsage(uncached=call["uncached"], cache_read=call["cacheRead"], cache_write=call["cacheWrite"],
                     output=call["output"])


def cancel_task(client: SamClient, task_id: str) -> bool:
    """Ask the gateway to cancel a running task (202, fire and forget); never raises."""
    try:
        return client.http.post(f"/api/v1/tasks/{task_id}:cancel").status_code == 202
    except Exception:  # noqa: BLE001 - a failed cancel must not fail the attempt
        return False


def pattern_calls(tools: dict[str, int]) -> dict[str, int]:
    return {"peer": sum(n for name, n in tools.items() if name.startswith("peer_")),
            "subTask": tools.get("sub_task", 0)}


def run_attempt(client: SamClient, spec: dict, arm: str, model: str, repeat: int, turn_timeout: float) -> dict:
    t0 = time.time()
    turns, traces, finals, tools = [], [], [], {}
    status, error, session_id, cancelled = "ok", None, None, False
    try:
        sent = client.send(spec["turns"][0], None, [])
        session_id = sent["contextId"]
        traces.append(sent["traceId"])
        got = client.follow(sent["taskId"], turn_timeout)
        finals.append(got["final"])
        tools = dict(got["tools"])
        turns.append({"text": got["text"], "seconds": round(time.time() - t0, 2), "taskId": sent["taskId"]})
        if got["timedOut"]:
            status, cancelled = "timeout", cancel_task(client, sent["taskId"])
        elif got["final"] and got["final"].get("error"):
            status, error = "error", str(got["final"]["error"])[:2000]
    except Exception as e:
        status, error = "error", f"{type(e).__name__}: {e}"[:2000]
        traceback.print_exc()
    files = client.session_files(session_id) if session_id else {}
    ledger = client.ledger_calls([t for t in traces if t])
    detail: list[dict] = []
    if ledger:
        usage_calls = [c for c, _, _ in ledger]
        detail = ledger_detail(client.platform_db, [t for t in traces if t], model)
        named = [(usage_of(c), c["model"]) for c in detail] if len(detail) == len(ledger) \
            else [(c, m or model) for c, m, _ in ledger]
        priced = price_calls(named)
    else:
        usage_calls = usage_from_final(finals)
        priced = price_calls([(c, model) for c in usage_calls])
    return {
        "arm": arm, "model": model, "dataset": spec["dataset"], "taskId": spec["taskId"], "regime": spec["regime"],
        "k": spec["k"], "instance": spec.get("instance"), "repeat": repeat, "status": status, "error": error,
        "turns": turns, "startedAt": t0, "seconds": round(time.time() - t0, 2), "turnSeconds": turns[0]["seconds"] if turns else None,
        "usage": {**pricing.summarize(model, usage_calls), "costUsd": priced["costUsd"], "byModel": priced["byModel"]},
        "calls": detail, "toolCalls": sum(tools.values()), "toolCallsByName": tools,
        "patternCalls": pattern_calls(tools), "cancelled": cancelled,
        "observedModel": sorted({c["model"] for c in detail if c["modelSource"] != "arg"}),
        "unpricedFallbackCalls": sum(c["modelSource"] == "arg" for c in detail), "files": files,
        "extra": {"sessionId": session_id, "traceIds": traces,
                  "usageSource": "ledger" if ledger else "final_token_usage"},
        "grade": grade(spec, turns, files),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True)
    ap.add_argument("--set", required=True, help="<regimes>[:<kfilter>], e.g. all:k4 or lookup+notes")
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8800")
    ap.add_argument("--agent", default="BenchAgent")
    ap.add_argument("--platform-db", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--turn-timeout", type=float, default=TURN_TIMEOUT_S)
    ap.add_argument("--warmup", action="store_true",
                    help="run the first task once, unrecorded, so measured attempts start on a warm prompt cache")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    client = SamClient(args.base_url, args.agent, pathlib.Path(args.platform_db))
    out = pathlib.Path(args.out)
    done = records.done_keys(out)
    tasks = specs.load(args.set)
    jobs = [(s, r) for r in range(args.repeats) for s in tasks if (s["taskId"], r) not in done]
    if args.warmup and jobs:
        warm = run_attempt(client, jobs[0][0], args.arm, args.model, -1, args.turn_timeout)
        records.append(out.with_suffix(".warmup.jsonl"), warm)
        print(f"warm-up {warm['taskId']} {warm['status']} ${warm['usage']['costUsd'] or 0:.4f}", flush=True)
    print(f"{len(jobs)} attempts to run ({len(done)} already recorded)", flush=True)
    for spec, repeat in jobs:
        rec = run_attempt(client, spec, args.arm, args.model, repeat, args.turn_timeout)
        records.append(out, rec)
        u, g = rec["usage"], rec["grade"]
        print(f"{rec['taskId']} r{rec['repeat']} {rec['status']} pass={g['pass']} items={g['itemsPassed']}/{g['items']} "
              f"turn={rec['turnSeconds']}s calls={u['llmCalls']} ${u['costUsd'] or 0:.4f} {rec['seconds']}s "
              f"usage={rec['extra']['usageSource']}", flush=True)


if __name__ == "__main__":
    main()
