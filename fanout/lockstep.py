"""Run fan-out tasks on several arms in lockstep: the same task, started at the same moment.

Wall-clock is compared across arms, so every arm runs the SAME task at the SAME time (one thread
per arm, a barrier at the start, a join at the end) and each arm runs one attempt at a time. The
schedule is the union of the arms' task lists, shuffled once per repeat with --order-seed + repeat.
Each record also carries what the provider did during the attempt, taken from the arm's own tap log
(requests whose start falls in the attempt's window): call count, non-200 statuses, provider seconds,
time to first byte, usage per model. An attempt that errored, timed out or met a 429/529 is written
to <arm>.infra-errors.jsonl and re-run after the repeat (up to --max-reruns), again in lockstep.

PLAN.json is a list of {arm, model, set, baseUrl, platformDb, tapLog, agent}. Files in --out-dir:
<arm>.jsonl (ok attempts only), <arm>.warmup.jsonl, <arm>.infra-errors.jsonl, dropped-arms.json.
Exit codes: 0 done, 2 some attempt never produced an ok record, 3 spend guard, 4 every arm dropped.

  python -m fanout.lockstep --plan plan.json --out-dir results/fanout/run1 --max-spend 60 \
      --repeats 3 --warmup
"""

import argparse
import concurrent.futures as cf
import json
import pathlib
import random
import sys
import threading
import time
import traceback

from arms.sam.client import SamClient
from common import records
from fanout import specs, tap
from fanout.run import TURN_TIMEOUT_S, pattern_calls, run_attempt

RATE_LIMIT_STATUSES = ("429", "529")
PEER_TOOL = "peer_Investigator"
PEER_ARM_PREFIX = "peers-"
WARMUP_RETRY_WAIT_S = 20.0
EXIT_UNFINISHED, EXIT_SPEND, EXIT_NO_ARMS = 2, 3, 4


class Arm:
    def __init__(self, cfg: dict, out_dir: pathlib.Path, make_client) -> None:
        self.cfg, self.name, self.model = cfg, cfg["arm"], cfg["model"]
        self.tap_log = cfg.get("tapLog")
        self.tasks = specs.load(cfg["set"])
        self.client = make_client(cfg)
        self.ok_path = out_dir / f"{self.name}.jsonl"
        self.warmup_path = out_dir / f"{self.name}.warmup.jsonl"
        self.infra_path = out_dir / f"{self.name}.infra-errors.jsonl"

    def spec(self, task_id: str) -> dict | None:
        return next((t for t in self.tasks if t["taskId"] == task_id), None)

    def pending(self, task_id: str, repeat: int) -> bool:
        return self.spec(task_id) is not None and (task_id, repeat) not in records.done_keys(self.ok_path)


def default_client(cfg: dict) -> SamClient:
    return SamClient(cfg["baseUrl"], cfg.get("agent", "BenchAgent"), pathlib.Path(cfg["platformDb"]))


def schedule(arms: list[Arm], repeat: int, order_seed: int) -> list[str]:
    """Union of the arms' task ids, in a shuffle fixed by the seed and the repeat."""
    ids = list(dict.fromkeys(t["taskId"] for arm in arms for t in arm.tasks))
    random.Random(order_seed + repeat).shuffle(ids)
    return ids


def rate_limited(rec: dict) -> bool:
    return any(s in (rec.get("tap") or {}).get("non200", {}) for s in RATE_LIMIT_STATUSES)


def is_measurable(rec: dict) -> bool:
    return rec["status"] == "ok" and not rate_limited(rec)


def attempt_safely(arm: Arm, spec: dict, repeat: int, turn_timeout: float) -> dict:
    try:
        rec = run_attempt(arm.client, spec, arm.name, arm.model, repeat, turn_timeout)
    except Exception as e:  # noqa: BLE001 - one arm's crash must not stop the others
        traceback.print_exc()
        now = time.time()
        rec = {"arm": arm.name, "model": arm.model, "dataset": spec["dataset"], "taskId": spec["taskId"],
               "regime": spec["regime"], "k": spec["k"], "instance": spec.get("instance"), "repeat": repeat,
               "status": "error", "error": f"{type(e).__name__}: {e}"[:2000], "turns": [], "startedAt": now,
               "seconds": 0.0, "turnSeconds": None, "usage": {"llmCalls": 0, "costUsd": 0.0}, "calls": [],
               "toolCalls": 0, "toolCallsByName": {}, "patternCalls": {"peer": 0, "subTask": 0}, "cancelled": False,
               "observedModel": [], "files": {}, "extra": {}, "grade": {"pass": False, "itemsPassed": 0,
                                                                         "items": spec["k"]}}
    rec["patternCalls"] = pattern_calls(rec.get("toolCallsByName") or {})
    return rec


def run_together(group: list[Arm], task_of, repeat: int, turn_timeout: float) -> dict[str, dict]:
    """One attempt per arm in the group (the task is `task_of(arm)`), all released by the same barrier."""
    barrier = threading.Barrier(len(group))

    def one(arm: Arm) -> dict:
        barrier.wait()
        return attempt_safely(arm, arm.spec(task_of(arm)), repeat, turn_timeout)

    with cf.ThreadPoolExecutor(len(group)) as pool:
        return dict(zip((a.name for a in group), pool.map(one, group)))


def describe(rec: dict) -> str:
    g, u, t = rec.get("grade") or {}, rec.get("usage") or {}, rec.get("tap") or {}
    return (f"{rec['arm']} {rec['taskId']} r{rec['repeat']}{' rerun' if rec.get('rerun') else ''} {rec['status']} "
            f"pass={g.get('pass')} items={g.get('itemsPassed')}/{g.get('items')} turn={rec.get('turnSeconds')}s "
            f"provider={t.get('providerSecondsSum')}s calls={u.get('llmCalls')} ${u.get('costUsd') or 0:.4f} "
            f"non200={t.get('non200')}")


class Run:
    def __init__(self, arms: list[Arm], out_dir: pathlib.Path, turn_timeout: float, max_spend: float) -> None:
        self.arms, self.out_dir, self.turn_timeout, self.max_spend = arms, out_dir, turn_timeout, max_spend
        self.spend, self.position = 0.0, 0

    def attempt_group(self, group: list[Arm], task_of, repeat: int, *, rerun: bool, index: int,
                      warmup: bool = False) -> dict[str, dict]:
        recs = run_together(group, task_of, repeat, self.turn_timeout)
        for arm in group:
            rec = recs[arm.name]
            rec.update({"rerun": rerun, "lockstepIndex": index, "concurrentArms": [a.name for a in group],
                        "tap": tap.attempt_tap(arm.tap_log, rec)})
            self.spend += (rec.get("usage") or {}).get("costUsd") or 0.0
            path = arm.warmup_path if warmup else arm.ok_path if is_measurable(rec) else arm.infra_path
            records.append(path, rec)
            print(("warm-up " if warmup else "") + describe(rec), flush=True)
        return recs

    def over_budget(self) -> bool:
        print(f"spend ${self.spend:.4f} of ${self.max_spend:.4f}", flush=True)
        if self.spend > self.max_spend:
            print(f"STOP: spend ${self.spend:.4f} exceeds --max-spend ${self.max_spend:.4f}; resume by re-running "
                  "the same command", file=sys.stderr, flush=True)
            return True
        return False


def warm_up(run: Run, retry_wait_s: float) -> None:
    """Each arm runs the first task of its own list once, unmeasured. A peers- arm must call the peer tool."""
    first = {a.name: a.tasks[0]["taskId"] for a in run.arms}
    warm = lambda arms: run.attempt_group(arms, lambda a: first[a.name], -1, rerun=False, index=-1,  # noqa: E731
                                          warmup=True)
    recs = warm(list(run.arms))
    cold = [a for a in run.arms if a.name.startswith(PEER_ARM_PREFIX) and not peer_called(recs[a.name])]
    if not cold:
        return
    print(f"warm-up: no {PEER_TOOL} call on {[a.name for a in cold]}; retrying in {retry_wait_s:.0f}s", flush=True)
    time.sleep(retry_wait_s)
    retry = warm(cold)
    dropped = {a.name: f"no {PEER_TOOL} tool call in two warm-ups" for a in cold if not peer_called(retry[a.name])}
    for arm in [a for a in cold if a.name in dropped]:
        run.arms.remove(arm)
    if dropped:
        (run.out_dir / "dropped-arms.json").write_text(json.dumps(dropped, indent=1))
        print(f"DROPPED arms: {dropped}", flush=True)


def peer_called(rec: dict) -> bool:
    return (rec.get("toolCallsByName") or {}).get(PEER_TOOL, 0) >= 1


def execute(plan: list[dict], out_dir: pathlib.Path, *, max_spend: float, repeats: int = 1, order_seed: int = 20261117,
            warmup: bool = False, turn_timeout: float = TURN_TIMEOUT_S, max_reruns: int = 1,
            make_client=default_client, warmup_retry_wait_s: float = WARMUP_RETRY_WAIT_S) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    run = Run([Arm(cfg, out_dir, make_client) for cfg in plan], out_dir, turn_timeout, max_spend)
    if warmup and any(a.pending(t["taskId"], r) for a in run.arms for t in a.tasks for r in range(repeats)):
        warm_up(run, warmup_retry_wait_s)
        if not run.arms:
            print("every arm was dropped at warm-up", file=sys.stderr)
            return EXIT_NO_ARMS
        if run.over_budget():
            return EXIT_SPEND
    unfinished = 0
    for repeat in range(repeats):
        order = schedule(run.arms, repeat, order_seed)
        failed: dict[str, set[str]] = {}
        for task_id in order:
            group = [a for a in run.arms if a.pending(task_id, repeat)]
            if not group:
                continue
            index = run.position + order.index(task_id)
            recs = run.attempt_group(group, lambda a: task_id, repeat, rerun=False, index=index)
            for arm in group:
                if not is_measurable(recs[arm.name]):
                    failed.setdefault(task_id, set()).add(arm.name)
            if run.over_budget():
                return EXIT_SPEND
        for _ in range(max_reruns):
            for task_id in [t for t in order if failed.get(t)]:
                group = [a for a in run.arms if a.name in failed[task_id] and a.pending(task_id, repeat)]
                if not group:
                    failed.pop(task_id, None)
                    continue
                recs = run.attempt_group(group, lambda a: task_id, repeat, rerun=True,
                                         index=run.position + order.index(task_id))
                failed[task_id] = {a.name for a in group if not is_measurable(recs[a.name])}
                if run.over_budget():
                    return EXIT_SPEND
        unfinished += sum(len(arms) for arms in failed.values())
        run.position += len(order)
    if unfinished:
        print(f"{unfinished} attempts never produced an ok record; see the .infra-errors.jsonl files", file=sys.stderr)
        return EXIT_UNFINISHED
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--order-seed", type=int, default=20261117)
    ap.add_argument("--warmup", action="store_true")
    ap.add_argument("--turn-timeout", type=float, default=TURN_TIMEOUT_S)
    ap.add_argument("--max-reruns", type=int, default=1)
    ap.add_argument("--max-spend", type=float, required=True, help="stop (exit 3) once records so far cost more, USD")
    args = ap.parse_args(argv)
    plan = json.loads(pathlib.Path(args.plan).read_text())
    return execute(plan, pathlib.Path(args.out_dir), max_spend=args.max_spend, repeats=args.repeats,
                   order_seed=args.order_seed, warmup=args.warmup, turn_timeout=args.turn_timeout,
                   max_reruns=args.max_reruns)


if __name__ == "__main__":
    sys.exit(main())
