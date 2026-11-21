"""Runner shared by the framework arms that are not LangGraph-based (ADK, MAF).

Mirrors arms/da/run.py: a fresh workspace per attempt with the task's files
hard-linked into <workspace>/data, one conversation across the task's turns,
one record per attempt in the same shape, resumable through records.done_keys.

Every request an attempt makes carries an `x-bench-tag` header naming the
attempt, so the tap's lines join to attempts exactly. The record's `usage` is
what the framework reported per model call; `extra.tapTag` lets
analysis.fw_tap_usage price the attempt from the tap instead, which also counts
calls the framework makes outside the agent (a compaction summariser).

A framework module provides `ARM` (the record prefix, e.g. "adk") and
`async open_session(model, variant, root, max_calls, max_tokens, tag)`
returning an object with `async turn(text) -> (reply, capped)`, `calls`
(list[pricing.CallUsage]), `models` (set[str]), `tool_counts` (dict) and
`async close()`.
"""

import argparse
import asyncio
import concurrent.futures as cf
import os
import pathlib
import shutil
import tempfile
import time
import traceback
import uuid

from common import pricing, records
from datasets_registry import grade, load_specs

ARM_FAMILY = "da"  # the workspace-path wording of the task text, the same as the Deep Agents arm


def workspace_files(root: pathlib.Path, inputs: set[pathlib.Path]) -> dict[str, str]:
    out = {}
    for p in root.rglob("*"):
        if p.is_file() and p not in inputs:
            try:
                out["/" + str(p.relative_to(root))] = p.read_text(errors="replace")[:2_000_000]
            except OSError:
                pass
    return out


def stage(spec: dict) -> pathlib.Path:
    root = pathlib.Path(tempfile.mkdtemp(prefix="fw_ws_"))
    (root / "data").mkdir()
    for f in spec["files"]:
        dest = root / "data" / pathlib.Path(f).name
        try:
            os.link(f, dest)
        except OSError:
            shutil.copyfile(f, dest)
    return root


async def _run_turns(fw, spec, model, variant, root, max_calls, max_tokens, tag):
    session = await fw.open_session(model, variant, root, max_calls, max_tokens, tag)
    turns, status, error, turn_starts = [], "ok", None, []
    try:
        for i, text in enumerate(spec["turns"]):
            for f in (spec.get("turnFiles") or [])[i] if i < len(spec.get("turnFiles") or []) else []:
                shutil.copyfile(f, root / "data" / pathlib.Path(f).name)
            text = text.replace("{DATA_DIR}", str(root / "data"))
            ts = time.time()
            turn_starts.append(len(session.calls))
            reply, capped = await session.turn(text)
            turns.append({"text": reply, "seconds": round(time.time() - ts, 2), "capped": capped})
            if capped:
                status = "cap"
    except Exception as e:  # recorded, never averaged in silently
        status, error = "error", f"{type(e).__name__}: {e}"[:2000]
        traceback.print_exc()
    finally:
        await session.close()
    return session, turns, status, error, turn_starts


def run_attempt(fw, spec: dict, model: str, variant: str, repeat: int, max_calls: int, max_tokens: int) -> dict:
    arm = f"{fw.ARM}-{variant}"
    tag = f"{arm}:{spec['taskId']}:r{repeat}:{uuid.uuid4().hex[:8]}"
    root = stage(spec)
    t0 = time.time()
    session, turns, status, error, turn_starts = asyncio.run(
        _run_turns(fw, spec, model, variant, root, max_calls, max_tokens, tag))
    staged = [*spec["files"], *(f for fs in spec.get("turnFiles") or [] for f in fs)]
    files = workspace_files(root, {root / "data" / pathlib.Path(f).name for f in staged})
    shutil.rmtree(root, ignore_errors=True)
    bounds = turn_starts + [len(session.calls)]
    return {
        "arm": arm, "model": model, "dataset": spec["dataset"], "taskId": spec["taskId"],
        "repeat": repeat, "status": status, "error": error, "turns": turns, "startedAt": t0,
        "seconds": round(time.time() - t0, 2), "usage": pricing.summarize(model, session.calls),
        "turnUsage": [pricing.summarize(model, session.calls[a:b]) for a, b in zip(bounds, bounds[1:])],
        "toolCalls": sum(session.tool_counts.values()), "toolCallsByName": dict(session.tool_counts),
        "observedModel": sorted(session.models), "files": files,
        "extra": {"tapTag": tag, "usageSource": "framework", **getattr(session, "extra", {})},
        "grade": grade(spec, turns, files),
    }


def main(fw, variants: list[str]) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--set", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--variant", choices=variants, required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--max-calls", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=128000)
    ap.add_argument("--only", nargs="*", help="task ids to run")
    ap.add_argument("--warmup", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = records.done_keys(out)
    specs = [s for s in load_specs(args.dataset, args.set, ARM_FAMILY) if not args.only or s["taskId"] in args.only]
    jobs = [(s, r) for r in range(args.repeats) for s in specs if (s["taskId"], r) not in done]
    run = lambda s, r: run_attempt(fw, s, args.model, args.variant, r, args.max_calls, args.max_tokens)  # noqa: E731
    if args.warmup and jobs:
        warm = run(jobs[0][0], -1)
        records.append(out.with_suffix(".warmup.jsonl"), warm)
        print(f"warm-up {warm['taskId']} {warm['status']} ${warm['usage']['costUsd'] or 0:.4f}", flush=True)
    print(f"{len(jobs)} attempts to run ({len(done)} already recorded)", flush=True)
    with cf.ThreadPoolExecutor(args.concurrency) as pool:
        futures = {pool.submit(run, s, r): (s, r) for s, r in jobs}
        for fut in cf.as_completed(futures):
            rec = fut.result()
            records.append(out, rec)
            u = rec["usage"]
            print(f"{rec['taskId']} r{rec['repeat']} {rec['status']} pass={rec['grade'].get('pass')} "
                  f"calls={u['llmCalls']} ${u['costUsd'] or 0:.4f} {rec['seconds']}s", flush=True)
