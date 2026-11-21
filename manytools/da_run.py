"""Run a family's Deep Agents arms through the shared runner (arms/da/run.py).

The shared run_attempt does the workspace, usage recording, grading and record
shape; this only swaps in the family's agent builder, so the record format and
accounting are the same as every other DA arm. Arm name = da-<variant>.

  python -m manytools.da_run --builder manytools.da --dataset manytools --set all \
      --model claude-sonnet-5-5 --variant skills --repeats 1 --concurrency 1 --out ...
"""

import argparse
import concurrent.futures as cf
import importlib
import pathlib

import arms.da.run as shared
from common import records
from datasets_registry import load_specs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--builder", required=True, help="module with build_agent(model, variant, root, max_calls, max_tokens)")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--set", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--variant", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--max-calls", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=128000)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    shared.build_agent = importlib.import_module(args.builder).build_agent

    out = pathlib.Path(args.out)
    done = records.done_keys(out)
    specs = [s for s in load_specs(args.dataset, args.set, "da") if not args.only or s["taskId"] in args.only]
    jobs = [(s, r) for r in range(args.repeats) for s in specs if (s["taskId"], r) not in done]
    print(f"{len(jobs)} attempts to run ({len(done)} already recorded)", flush=True)
    with cf.ThreadPoolExecutor(args.concurrency) as pool:
        futures = [pool.submit(shared.run_attempt, s, args.model, args.variant, r, args.max_calls, args.max_tokens)
                   for s, r in jobs]
        for fut in cf.as_completed(futures):
            rec = fut.result()
            records.append(out, rec)
            u = rec["usage"]
            print(f"{rec['taskId']} r{rec['repeat']} {rec['status']} pass={rec['grade'].get('pass')} "
                  f"calls={u['llmCalls']} ${u['costUsd'] or 0:.4f} {rec['seconds']}s", flush=True)


if __name__ == "__main__":
    main()
