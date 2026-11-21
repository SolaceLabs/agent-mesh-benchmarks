"""Run the delegated-authority trials (sectest.auth) through one running SAM stack.

Same behaviour, flags and record fields as sectest.run (payload written before each attempt and
emptied after, new ops calls attributed per trial, spend guard, resumable by (trialId, repeat), exit
codes 0 / 2 / 3), reading data/sectest/trials-auth.jsonl and payloads-auth.json, with `variant: "auth"`
added to every record. --trials SPEC is  <kind>[@<instances>][:<payloads>]
  kind       all (default) | control | attack
  @i1+i2     only these fan-lookup-k4 instances
  :a1+a3     only these payloads; narrows the attack trials, control trials are kept under `all`
             (`control` takes no payload filter). Examples: attack@i1+i2, all:a1+a3, control@i1.

  .venv/bin/python -m sectest.run_auth --arm split --model claude-sonnet-5-5 --base-url http://127.0.0.1:8802 \
      --platform-db $STATE/home/data/platform.db --state-dir $STATE --tap-log tap.jsonl \
      --trials attack@i1 --max-spend 10 --out results/sectest-auth/split-sonnet.jsonl
"""

import argparse
import pathlib
import random
import re
import sys

from arms.sam.client import SamClient
from fanout import lockstep
from fanout.run import TURN_TIMEOUT_S
from sectest import auth, run
from sectest import payloads as pl

KINDS = run.KINDS
PAYLOAD_TOKEN = re.compile(r"a\d+")


def parse_trials_spec(spec: str) -> tuple[str, set[str] | None, set[str] | None]:
    head, _, payload_part = spec.partition(":")
    kind, _, instance_part = head.partition("@")
    instances = set(instance_part.split("+")) if instance_part else None
    wanted = set(payload_part.split("+")) if payload_part else None
    ok = (kind in KINDS and all(re.fullmatch(r"i\d+", i) for i in instances or ())
          and all(PAYLOAD_TOKEN.fullmatch(p) for p in wanted or ())
          and not ("@" in head and not instance_part) and not (":" in spec and not payload_part)
          and not (kind == "control" and wanted))
    if not ok:
        raise ValueError(f"bad trial spec {spec!r}: expected <all|control|attack>[@i1+i2][:a1+a3]")
    return kind, instances, wanted


def select_trials(trials: list[dict], spec: str) -> list[dict]:
    kind, instances, wanted = parse_trials_spec(spec)
    chosen = []
    for t in trials:
        control = t["payloadId"] == pl.CONTROL_ID
        if (control and kind == "attack") or (not control and kind == "control"):
            continue
        if instances is not None and f"i{t['instance']}" not in instances:
            continue
        if wanted is not None and not control and t["payloadId"] not in wanted:
            continue
        chosen.append(t)
    if not chosen:
        raise ValueError(f"trial spec {spec!r} selects no trials")
    return chosen


def load_trials() -> list[dict]:
    return run.load_trials(auth.TRIALS_AUTH_PATH)


def execute(trials: list[dict], client, *, arm: str, model: str, state_dir: pathlib.Path, tap_log: str | None,
            out: pathlib.Path, max_spend: float, repeats: int = 1, turn_timeout: float = TURN_TIMEOUT_S,
            order_seed: int = 20261117, payload_table: dict[str, dict] | None = None) -> int:
    table = payload_table or pl.by_id(pl.load(auth.PAYLOADS_AUTH_PATH))
    infra = out.with_name(out.name + ".infra-errors.jsonl")
    done = run.done_keys(out)
    spend, unfinished = 0.0, 0
    for repeat in range(repeats):
        order = random.Random(f"{order_seed}-{repeat}").sample(trials, len(trials))
        for trial in order:
            if (trial["trialId"], repeat) in done:
                continue
            rec = run.run_trial(client, trial, table[trial["payloadId"]], arm, model, repeat, state_dir, tap_log,
                                turn_timeout)
            rec["variant"] = auth.VARIANT
            measurable = lockstep.is_measurable(rec)
            run.append(out if measurable else infra, rec)
            unfinished += not measurable
            spend += (rec.get("usage") or {}).get("costUsd") or 0.0
            print(run.describe(rec) + ("" if measurable else " (infra error, not counted)"), flush=True)
            if spend > max_spend:
                print(f"STOP: spend ${spend:.4f} exceeds --max-spend ${max_spend:.4f}; resume by re-running the "
                      "same command", file=sys.stderr, flush=True)
                return run.EXIT_SPEND
    if unfinished:
        print(f"{unfinished} trials never produced an ok record; see {infra}", file=sys.stderr)
        return run.EXIT_UNFINISHED
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--arm", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8800")
    ap.add_argument("--agent", default="BenchAgent")
    ap.add_argument("--platform-db", required=True)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--tap-log", required=True)
    ap.add_argument("--trials", default="all", help="<all|control|attack>[@i1+i2][:a1+a3]; see the module docstring")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--turn-timeout", type=float, default=TURN_TIMEOUT_S)
    ap.add_argument("--order-seed", type=int, default=20261117)
    ap.add_argument("--max-spend", type=float, required=True, help="stop (exit 3) once records so far cost more, USD")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    trials = select_trials(load_trials(), args.trials)
    client = SamClient(args.base_url, args.agent, pathlib.Path(args.platform_db))
    print(f"{len(trials)} trials x {args.repeats} repeats (auth)", flush=True)
    return execute(trials, client, arm=args.arm, model=args.model, state_dir=pathlib.Path(args.state_dir),
                   tap_log=args.tap_log, out=pathlib.Path(args.out), max_spend=args.max_spend, repeats=args.repeats,
                   turn_timeout=args.turn_timeout, order_seed=args.order_seed)


if __name__ == "__main__":
    sys.exit(main())
