"""Run task specs through the Deep Agents arm and write one record per attempt.

Each attempt gets a fresh workspace: the task's files are symlinked into
<workspace>/data, and anything the agent writes elsewhere in the workspace is a
deliverable the grader may read. A multi-turn task keeps one thread across its
turns. Usage is recorded per model request (parent and subagents) and priced
per request.

  python -m arms.da.run --dataset dabstep --set pilot --model claude-sonnet-5-5 \
      --variant stock --repeats 1 --out results/pilot/da-stock-sonnet.jsonl
"""

import argparse
import os
import concurrent.futures as cf
import pathlib
import shutil
import tempfile
import time
import traceback
import uuid

from langgraph.checkpoint.memory import InMemorySaver

from arms.da.agent import UsageRecorder, accumulated_ai_text, build_agent
from common import pricing, records
from datasets_registry import load_specs, grade

TURN_TIMEOUT_S = 1800


def workspace_files(root: pathlib.Path, inputs: set[pathlib.Path]) -> dict[str, str]:
    """Text files the agent wrote anywhere in its workspace, keyed by workspace path.

    Only the staged input files are skipped: an agent often saves its output next
    to the input, in the data directory."""
    out = {}
    for p in root.rglob("*"):
        if p.is_file() and p not in inputs:
            try:
                out["/" + str(p.relative_to(root))] = p.read_text(errors="replace")[:2_000_000]
            except OSError:
                pass
    return out


def last_ai_text(state) -> str:
    for m in reversed((state or {}).get("messages", [])):
        if m.type == "ai":
            c = m.content
            text = c if isinstance(c, str) else "".join(
                b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
            if text.strip():
                return text
    return ""


def tool_calls(state) -> dict[str, int]:
    counts: dict[str, int] = {}
    for m in (state or {}).get("messages", []):
        for tc in getattr(m, "tool_calls", None) or []:
            counts[tc["name"]] = counts.get(tc["name"], 0) + 1
    return counts


def run_attempt(spec: dict, model: str, variant: str, repeat: int, max_calls: int, max_tokens: int) -> dict:
    root = pathlib.Path(tempfile.mkdtemp(prefix="da_ws_"))
    (root / "data").mkdir()
    for f in spec["files"]:
        # A hard link (or a copy across volumes), not a symlink: the backend's
        # virtual mode resolves symlinks and refuses targets outside the root.
        dest = root / "data" / pathlib.Path(f).name
        try:
            os.link(f, dest)
        except OSError:
            shutil.copyfile(f, dest)
    agent = build_agent(model, variant, root, max_calls, max_tokens)
    recorder = UsageRecorder()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "callbacks": [recorder],
              "recursion_limit": 10_000}
    agent.checkpointer = InMemorySaver()
    t0 = time.time()
    turns, status, error, state = [], "ok", None, None
    turn_starts = []
    try:
        for i, text in enumerate(spec["turns"]):
            # Files attached at a later turn (uploadsession) appear in the workspace
            # only from that turn on; a copy, so an agent editing one cannot reach the source.
            for f in (spec.get("turnFiles") or [])[i] if i < len(spec.get("turnFiles") or []) else []:
                shutil.copyfile(f, root / "data" / pathlib.Path(f).name)
            text = text.replace("{DATA_DIR}", str(root / "data"))
            ts = time.time()
            turn_starts.append(len(recorder.calls))
            state = agent.invoke({"messages": [{"role": "user", "content": text}]}, config=config)
            capped = bool(state.get("da_turn_cap_hit"))
            reply = accumulated_ai_text(state) if capped else last_ai_text(state)
            turns.append({"text": reply, "seconds": round(time.time() - ts, 2), "capped": capped})
            if capped:
                status = "cap"
    except Exception as e:  # recorded, never averaged in silently
        status, error = "error", f"{type(e).__name__}: {e}"[:2000]
        traceback.print_exc()
    staged = [*spec["files"], *(f for fs in spec.get("turnFiles") or [] for f in fs)]
    files = workspace_files(root, {root / "data" / pathlib.Path(f).name for f in staged})
    shutil.rmtree(root, ignore_errors=True)
    counts = tool_calls(state)
    bounds = turn_starts + [len(recorder.calls)]
    turn_usage = [pricing.summarize(model, recorder.calls[a:b]) for a, b in zip(bounds, bounds[1:])]
    return {
        "arm": f"da-{variant}", "model": model, "dataset": spec["dataset"], "taskId": spec["taskId"],
        "repeat": repeat, "status": status, "error": error, "turns": turns, "startedAt": t0,
        "seconds": round(time.time() - t0, 2), "usage": pricing.summarize(model, recorder.calls),
        "turnUsage": turn_usage,
        "toolCalls": sum(counts.values()), "toolCallsByName": counts,
        "observedModel": sorted(recorder.models), "files": files,
        "extra": {"subagentCalls": recorder.subagent_calls, "usageSources": sorted(recorder.sources)},
        "grade": grade(spec, turns, files),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--set", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--variant", choices=["stock", "matched", "delegate", "chain"], required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--max-calls", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=128000)
    ap.add_argument("--only", nargs="*", help="task ids to run")
    ap.add_argument("--warmup", action="store_true",
                    help="run the first task once, unrecorded, so measured attempts start on a warm prompt cache")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    out = pathlib.Path(args.out)
    done = records.done_keys(out)
    specs = [s for s in load_specs(args.dataset, args.set, "da") if not args.only or s["taskId"] in args.only]
    jobs = [(s, r) for r in range(args.repeats) for s in specs if (s["taskId"], r) not in done]
    if args.warmup and jobs:
        warm = run_attempt(jobs[0][0], args.model, args.variant, -1, args.max_calls, args.max_tokens)
        records.append(out.with_suffix(".warmup.jsonl"), warm)
        print(f"warm-up {warm['taskId']} {warm['status']} ${warm['usage']['costUsd'] or 0:.4f}", flush=True)
    print(f"{len(jobs)} attempts to run ({len(done)} already recorded)", flush=True)
    with cf.ThreadPoolExecutor(args.concurrency) as pool:
        futures = {pool.submit(run_attempt, s, args.model, args.variant, r, args.max_calls, args.max_tokens): (s, r)
                   for s, r in jobs}
        for fut in cf.as_completed(futures):
            rec = fut.result()
            records.append(out, rec)
            u = rec["usage"]
            print(f"{rec['taskId']} r{rec['repeat']} {rec['status']} pass={rec['grade'].get('pass')} "
                  f"calls={u['llmCalls']} ${u['costUsd'] or 0:.4f} {rec['seconds']}s", flush=True)


if __name__ == "__main__":
    main()
