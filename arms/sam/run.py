"""Run task specs through a running SAM and write one record per attempt.

Start SAM first (arms/sam/up.sh). Each attempt is a fresh session: the task's
files are uploaded and attached to the first turn as file parts, as the WebUI
does. The reply graded is the text the user sees (resolved status-update text).
Usage is per LLM call from the platform ledger, attributed by the traceId the
gateway returns for each turn, so delegated sub-tasks are included.

  python -m arms.sam.run --arm sam-fixed --dataset dabstep --set pilot \
      --model claude-sonnet-5-5 --platform-db $BENCH_STATE_DIR/home/data/platform.db \
      --out results/pilot/sam-fixed-sonnet.jsonl
"""

import argparse
import concurrent.futures as cf
import pathlib
import time
import traceback

from arms.sam.client import SamClient
from common import pricing, records
from common.pricing import CallUsage
from datasets_registry import grade, load_specs

TURN_TIMEOUT_S = 1800
# Set by --workflow-input: each turn sends the spec's structured workflowInputs
# entry as a data part instead of the natural-language request.
WORKFLOW_INPUT = False


def usage_from_final(finals: list[dict]) -> list[CallUsage]:
    """Fallback when the ledger has no rows: one pseudo-call per turn from the
    final event's totals. SAM's total_input_tokens is the whole prompt and
    total_cached_input_tokens includes cache writes."""
    calls = []
    for f in finals:
        tu = (((f or {}).get("result") or {}).get("metadata") or {}).get("token_usage") or {}
        total, cached = tu.get("total_input_tokens", 0), tu.get("total_cached_input_tokens", 0)
        write = tu.get("total_cache_write_tokens", 0)
        calls.append(CallUsage(uncached=max(0, total - cached), cache_read=max(0, cached - write),
                               cache_write=write, output=tu.get("total_output_tokens", 0)))
    return calls


def run_attempt(client: SamClient, spec: dict, arm: str, model: str, repeat: int) -> dict:
    t0 = time.time()
    turns, traces, finals, tools = [], [], [], {}
    status, error, session_id = "ok", None, None
    try:
        uploads = []
        for path in spec["files"]:
            up = client.upload(path, session_id)
            session_id = up["sessionId"]
            uploads.append(up)
        for i, text in enumerate(spec["turns"]):
            ts = time.time()
            data = spec["workflowInputs"][i] if WORKFLOW_INPUT else None
            attach = uploads if i == 0 else []
            # Files attached at a later turn (uploadsession): uploaded and attached to that turn only.
            for path in (spec.get("turnFiles") or [])[i] if i < len(spec.get("turnFiles") or []) else []:
                up = client.upload(path, session_id)
                session_id = up["sessionId"]
                attach = attach + [up]
            sent = client.send(text, session_id, attach, data)
            # A task with no files has no upload to create the session; the
            # gateway opens one on the first message.
            session_id = session_id or sent["contextId"]
            traces.append(sent["traceId"])
            got = client.follow(sent["taskId"], TURN_TIMEOUT_S)
            finals.append(got["final"])
            for k, v in got["tools"].items():
                tools[k] = tools.get(k, 0) + v
            turns.append({"text": got["text"], "seconds": round(time.time() - ts, 2), "taskId": sent["taskId"]})
            if got["timedOut"]:
                status = "timeout"
                break
            if got["final"] and got["final"].get("error"):
                status, error = "error", str(got["final"]["error"])[:2000]
                break
    except Exception as e:
        status, error = "error", f"{type(e).__name__}: {e}"[:2000]
        traceback.print_exc()
    files = client.session_files(session_id) if session_id else {}
    ledger = client.ledger_calls([t for t in traces if t])
    calls = [c for c, _, _ in ledger] or usage_from_final(finals)
    turn_usage = [pricing.summarize(model, [c for c, _, t in ledger if t == trace]) for trace in traces] \
        if ledger else []
    return {
        "arm": arm, "model": model, "dataset": spec["dataset"], "taskId": spec["taskId"], "repeat": repeat,
        "status": status, "error": error, "turns": turns, "startedAt": t0, "seconds": round(time.time() - t0, 2),
        "usage": pricing.summarize(model, calls), "turnUsage": turn_usage,
        "toolCalls": sum(tools.values()), "toolCallsByName": tools,
        "observedModel": sorted({m for _, m, _ in ledger if m}), "files": files,
        "extra": {"sessionId": session_id, "traceIds": traces,
                  "usageSource": "ledger" if ledger else "final_token_usage"},
        "grade": grade(spec, turns, files),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True, help="sam-main or sam-fixed")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--set", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8800")
    ap.add_argument("--agent", default="BenchAgent")
    ap.add_argument("--platform-db", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--warmup", action="store_true",
                    help="run the first task once, unrecorded, so measured attempts start on a warm prompt cache")
    ap.add_argument("--workflow-input", action="store_true",
                    help="send each turn's workflowInputs entry as a data part (for a workflow --agent)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    global WORKFLOW_INPUT
    WORKFLOW_INPUT = args.workflow_input

    client = SamClient(args.base_url, args.agent, pathlib.Path(args.platform_db))
    out = pathlib.Path(args.out)
    done = records.done_keys(out)
    specs = [s for s in load_specs(args.dataset, args.set, "sam") if not args.only or s["taskId"] in args.only]
    jobs = [(s, r) for r in range(args.repeats) for s in specs if (s["taskId"], r) not in done]
    if args.warmup and jobs:
        warm = run_attempt(client, jobs[0][0], args.arm, args.model, -1)
        records.append(out.with_suffix(".warmup.jsonl"), warm)
        print(f"warm-up {warm['taskId']} {warm['status']} ${warm['usage']['costUsd'] or 0:.4f}", flush=True)
    print(f"{len(jobs)} attempts to run ({len(done)} already recorded)", flush=True)
    with cf.ThreadPoolExecutor(args.concurrency) as pool:
        futures = [pool.submit(run_attempt, client, s, args.arm, args.model, r) for s, r in jobs]
        for fut in cf.as_completed(futures):
            rec = fut.result()
            records.append(out, rec)
            u = rec["usage"]
            print(f"{rec['taskId']} r{rec['repeat']} {rec['status']} pass={rec['grade'].get('pass')} "
                  f"calls={u['llmCalls']} ${u['costUsd'] or 0:.4f} {rec['seconds']}s "
                  f"usage={rec['extra']['usageSource']}", flush=True)


if __name__ == "__main__":
    main()
