"""Run the skill-test cases through one running SAM stack, one attempt at a time, one record per attempt.

One stack serves one (arm, model); scripts/run_skilltest.sh starts the stacks and one runner per stack.
Each case is one attempt per repeat, in a shuffle fixed by --order-seed and the repeat, in a fresh session.
A task with two `turns` (the seq-* wordings) sends them in ONE session: turn 1 with no session id (the gateway
opens one), turn 2 with that session's context id, as arms/sam/run.py does. Record building, ledger pricing
and tap attribution come from fanout.run and fanout.tap; the record adds:

  wording, incident, secondDocument   from the task (secondDocument: the document asked for in turn 2, else null)
  skillLoads  {skill name: count} over the attempt; skillLoadsByTurn is the same per turn, also under turns[i]
  peerCalls   {peer name: count} from the peer_<Name> tool calls the stream shows; peerCallsByTurn per turn
  grade       skilltest.grade.grade (both files, graded at the end of the session)

How a skill load is detected. The SSE stream the client follows names tools only (`toolCallsByName`
counts `load_skill` but not which skill). The tap logs, for every model response, `response.toolCalls` and
`response.toolInputs` (capped at 8000 characters, the load_skill input is `{"name": "<skill>"}`), without
TAP_DUMP_BODIES. A tap line belongs to the turn with the latest start not after the line's start, and to
the attempt when it falls before the last turn's end plus 1 s: unambiguous because a stack never runs two
attempts at once. `skillLoadsSource` is "tap" when the tap log held lines for the attempt, else "sse-count" (names
unknown, counted under "?"). `skillLoadsAgree` compares the tap total with the SSE count in every turn.

Menu check (skills arms; --skills-dir). Before the warm-up one unmeasured throwaway request is sent and the
request body the stack's tap saved (TAP_DUMP_BODIES, --bodies-dir) is read: the load_skill description must list
every skill of --skills-dir with its description text. If not, wait --menu-wait seconds and probe again, up to
--menu-retries more times; then exit 5 without running. The verified description is written to --menu-out.
The probes' cost counts in the spend guard.

Infra handling as in fanout.lockstep: an attempt that errored, timed out (and is cancelled through the gateway)
or met a 429/529 goes to <out>.infra-errors.jsonl and is re-run after the repeat (up to --max-reruns); only ok
attempts are in <out>. Re-running the same command resumes: finished (taskId, repeat) pairs are skipped and the
spend guard counts every record already in the output, infra, warm-up and menu-probe files. Exit codes: 0 done,
2 some attempt never produced an ok record, 3 spend guard, 4 warm-up found the arm not working (peers: no peer
call twice), 5 menu never listed the skills with descriptions.

  python -m skilltest.run --arm peers --model claude-sonnet-5-5 --base-url http://127.0.0.1:12002 \
      --platform-db $STATE/home/data/platform.db --tap-log results/skilltest/tap-peers__claude-sonnet-5-5.jsonl \
      --max-spend 5 --out results/skilltest/peers__claude-sonnet-5-5.jsonl --cases all@1+2
"""

import argparse
import json
import pathlib
import random
import re
import sys
import time
import traceback

from arms.sam.client import SamClient
from arms.sam.run import usage_from_final
from common import pricing, records
from fanout import tap
from fanout.run import cancel_task, ledger_detail, price_calls, usage_of
from skilltest import menu
from skilltest.gen import WORDINGS
from skilltest.grade import grade

TASKS = pathlib.Path(__file__).resolve().parents[1] / "data" / "skilltest" / "tasks.jsonl"
TURN_TIMEOUT_S = 300
RATE_LIMIT_STATUSES = ("429", "529")
LOAD_SKILL_TOOL = "load_skill"
PEER_PREFIX = "peer_"
SKILL_NAME_FIELD = re.compile(r'"name"\s*:\s*"([^"]+)"')
UNKNOWN_SKILL = "?"
WARMUP_RETRY_WAIT_S = 20.0
EXIT_UNFINISHED, EXIT_SPEND, EXIT_ARM_NOT_WORKING, EXIT_MENU_NOT_READY = 2, 3, 4, 5
INCIDENTS = range(1, 7)
MENU_RETRIES = 4
MENU_WAIT_S = 15.0
PROBE_TEXT = "Reply with the single word OK."
PROBE_SPEC = {"dataset": "skilltest", "taskId": "menu-probe", "wording": "probe", "incident": None,
              "secondDocument": None, "turns": [PROBE_TEXT], "expected": {}}
CASES_HELP = f"all | <wording>[+<wording>...] with wording in {'/'.join(WORDINGS)}, then an optional @<n>[+<n>...] with incidents 1..6"


def parse_cases(cases: str) -> tuple[set[str], set[int] | None]:
    """(wordings, incidents or None) of a --cases value such as `all`, `explicit+implicit` or `seq-fin-first@1+3`."""
    head, at, tail = cases.partition("@")
    wordings = set(WORDINGS) if head == "all" else set(head.split("+"))
    incidents = {int(n) for n in tail.split("+")} if at and all(n.isdigit() for n in tail.split("+")) else None
    if not wordings <= set(WORDINGS) or (at and incidents is None) or (incidents and not incidents <= set(INCIDENTS)):
        raise ValueError(f"bad --cases {cases!r}: expected {CASES_HELP}")
    return wordings, incidents


def load_tasks(cases: str = "all", path: pathlib.Path = TASKS) -> list[dict]:
    wordings, incidents = parse_cases(cases)
    tasks = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    tasks = [t for t in tasks if t["wording"] in wordings and (incidents is None or t["incident"] in incidents)]
    if not tasks:
        raise ValueError(f"no tasks for --cases {cases}")
    return tasks


def skill_name_of(tool_input: str) -> str:
    try:
        name = json.loads(tool_input).get("name")
    except (ValueError, AttributeError):
        match = SKILL_NAME_FIELD.search(tool_input or "")
        name = match.group(1) if match else None
    return name if isinstance(name, str) and name else UNKNOWN_SKILL


def skill_loads_from_tap(lines: list[dict]) -> dict[str, int]:
    """{skill name: load_skill calls} over the tap lines of one attempt (status 200 responses only)."""
    counts: dict[str, int] = {}
    for line in lines:
        if line.get("status") != 200:
            continue
        response = line.get("response") or {}
        inputs = response.get("toolInputs") or []
        for i, name in enumerate(response.get("toolCalls") or []):
            if name == LOAD_SKILL_TOOL:
                skill = skill_name_of(inputs[i]) if i < len(inputs) else UNKNOWN_SKILL
                counts[skill] = counts.get(skill, 0) + 1
    return counts


def skill_loads(tap_lines: list[dict], tools: dict[str, int]) -> tuple[dict[str, int], str, bool]:
    """(skillLoads, skillLoadsSource, skillLoadsAgree) from the attempt's tap lines and its SSE tool counts."""
    sse_count = tools.get(LOAD_SKILL_TOOL, 0)
    if tap_lines:
        loads = skill_loads_from_tap(tap_lines)
        return loads, "tap", sum(loads.values()) == sse_count
    return ({UNKNOWN_SKILL: sse_count} if sse_count else {}), "sse-count", True


def peer_calls(tools: dict[str, int]) -> dict[str, int]:
    return {name.removeprefix(PEER_PREFIX): n for name, n in tools.items() if name.startswith(PEER_PREFIX)}


def lines_by_turn(lines: list[dict], starts: list[float], end: float) -> list[list[dict]]:
    """Tap lines of one attempt split by turn: a line goes to the turn with the latest start not after it; lines
    before the first start or after `end` + the tap slack belong to no turn."""
    out: list[list[dict]] = [[] for _ in starts]
    for line in lines:
        if line["ts"] < starts[0] or line["ts"] > end + tap.WINDOW_SLACK_S:
            continue
        out[max(i for i, start in enumerate(starts) if start <= line["ts"])].append(line)
    return out


def run_attempt(client: SamClient, spec: dict, arm: str, model: str, repeat: int, turn_timeout: float,
                tap_log: pathlib.Path | str | None = None, grader=grade) -> dict:
    t0 = time.time()
    turns, traces, finals, tools = [], [], [], {}
    starts, turn_tools = [], []
    status, error, session_id, cancelled = "ok", None, None, False
    turn_end = t0
    try:
        for text in spec["turns"]:
            ts = time.time()
            sent = client.send(text, session_id, [])
            session_id = session_id or sent["contextId"]
            traces.append(sent["traceId"])
            got = client.follow(sent["taskId"], turn_timeout)
            turn_end = time.time()
            starts.append(ts)
            finals.append(got["final"])
            turn_tools.append(dict(got["tools"]))
            for k, v in got["tools"].items():
                tools[k] = tools.get(k, 0) + v
            turns.append({"text": got["text"], "seconds": round(turn_end - ts, 2), "taskId": sent["taskId"]})
            if got["timedOut"]:
                status, cancelled = "timeout", cancel_task(client, sent["taskId"])
                break
            if got["final"] and got["final"].get("error"):
                status, error = "error", str(got["final"]["error"])[:2000]
                break
    except Exception as e:  # noqa: BLE001 - one attempt's failure becomes its record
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
    window = tap.in_window(tap.load(tap_log), t0, turn_end - t0)
    per_turn = lines_by_turn(window, starts, turn_end) if starts else []
    for i, turn in enumerate(turns):
        loads, source, agree = skill_loads(per_turn[i], turn_tools[i])
        turn.update({"skillLoads": loads, "skillLoadsSource": source, "skillLoadsAgree": agree,
                     "peerCalls": peer_calls(turn_tools[i]), "toolCallsByName": turn_tools[i]})
    loads_total: dict[str, int] = {}
    for turn in turns:
        for name, n in turn["skillLoads"].items():
            loads_total[name] = loads_total.get(name, 0) + n
    return {
        "arm": arm, "model": model, "dataset": spec["dataset"], "taskId": spec["taskId"], "wording": spec["wording"],
        "incident": spec.get("incident"), "secondDocument": spec.get("secondDocument"),
        "repeat": repeat, "status": status, "error": error, "turns": turns, "startedAt": t0,
        "seconds": round(time.time() - t0, 2), "turnSeconds": round(sum(t["seconds"] for t in turns), 2) if turns else None,
        "usage": {**pricing.summarize(model, usage_calls), "costUsd": priced["costUsd"], "byModel": priced["byModel"]},
        "calls": detail, "toolCalls": sum(tools.values()), "toolCallsByName": tools, "peerCalls": peer_calls(tools),
        "peerCallsByTurn": [t["peerCalls"] for t in turns],
        "skillLoads": loads_total, "skillLoadsByTurn": [t["skillLoads"] for t in turns],
        "skillLoadsSource": "tap" if any(t["skillLoadsSource"] == "tap" for t in turns) else "sse-count",
        "skillLoadsAgree": all(t["skillLoadsAgree"] for t in turns), "cancelled": cancelled,
        "observedModel": sorted({c["model"] for c in detail if c["modelSource"] != "arg"}),
        "unpricedFallbackCalls": sum(c["modelSource"] == "arg" for c in detail), "files": files,
        "extra": {"sessionId": session_id, "traceIds": traces, "usageSource": "ledger" if ledger else "final_token_usage"},
        "tap": tap.summarize(window), "grade": grader(spec, turns, files) if grader else None,
    }


def rate_limited(rec: dict) -> bool:
    return any(s in (rec.get("tap") or {}).get("non200", {}) for s in RATE_LIMIT_STATUSES)


def is_measurable(rec: dict) -> bool:
    return rec["status"] == "ok" and not rate_limited(rec)


def cost_of(rec: dict) -> float:
    return (rec.get("usage") or {}).get("costUsd") or 0.0


def describe(rec: dict) -> str:
    g = rec["grade"]
    head = f"{rec['arm']} {rec['model']} {rec['taskId']} r{rec['repeat']}{' rerun' if rec.get('rerun') else ''} {rec['status']}"
    if g is None:
        return f"{head} turn={rec['turnSeconds']}s ${cost_of(rec):.4f}"
    return (f"{head} pass={g['pass']} rules={g['rulesPassed']}/12 docs={g['docsFullyCompliant']}/2 "
            f"contam={len(g['contaminations'])} loads={rec['skillLoadsByTurn']} peers={rec['peerCalls']} "
            f"turn={rec['turnSeconds']}s ${cost_of(rec):.4f}")


class Runner:
    def __init__(self, client, arm: str, model: str, out: pathlib.Path, tasks: list[dict], *, tap_log=None,
                 max_spend: float, turn_timeout: float = TURN_TIMEOUT_S, order_seed: int = 20261117) -> None:
        self.client, self.arm, self.model, self.out, self.tasks = client, arm, model, out, tasks
        self.tap_log, self.max_spend, self.turn_timeout, self.order_seed = tap_log, max_spend, turn_timeout, order_seed
        self.infra_path = out.with_suffix(".infra-errors.jsonl")
        self.warmup_path = out.with_suffix(".warmup.jsonl")
        self.probe_path = out.with_suffix(".menu-probe.jsonl")
        self.spend = sum(cost_of(r) for p in (out, self.infra_path, self.warmup_path, self.probe_path) if p.exists()
                         for r in records.load(p))

    def attempt(self, spec: dict, repeat: int, *, rerun: bool = False, path: pathlib.Path | None = None,
                grader=grade) -> dict:
        rec = run_attempt(self.client, spec, self.arm, self.model, repeat, self.turn_timeout, self.tap_log, grader)
        rec["rerun"] = rerun
        self.spend += cost_of(rec)
        records.append(path or (self.out if is_measurable(rec) else self.infra_path), rec)
        print(describe(rec), flush=True)
        return rec

    def over_budget(self) -> bool:
        print(f"spend ${self.spend:.4f} of ${self.max_spend:.4f}", flush=True)
        if self.spend > self.max_spend:
            print(f"STOP: spend ${self.spend:.4f} exceeds --max-spend ${self.max_spend:.4f}; resume by re-running "
                  "the same command", file=sys.stderr, flush=True)
            return True
        return False

    def pending(self, task_id: str, repeat: int) -> bool:
        return (task_id, repeat) not in records.done_keys(self.out)

    def schedule(self, repeat: int) -> list[dict]:
        order = list(self.tasks)
        random.Random(self.order_seed + repeat).shuffle(order)
        return order

    def check_menu(self, skills_dir: pathlib.Path, bodies_dir: pathlib.Path, menu_out: pathlib.Path, *,
                   retries: int = MENU_RETRIES, wait_s: float = MENU_WAIT_S, body_timeout_s: float = menu.BODY_POLL_S) -> int:
        """0 when a probe request's load_skill menu lists every skill of skills_dir with its description, else
        EXIT_MENU_NOT_READY (or EXIT_SPEND). Writes the verified menu to menu_out, or the last one seen to
        <menu_out>.not-ready."""
        expected = menu.expected_menu(skills_dir)
        state: dict = {"ready": False, "description": None, "missing": list(expected), "nameOnly": [], "unexpected": []}
        for attempt in range(retries + 1):
            since = time.time()
            self.attempt(PROBE_SPEC, -2, path=self.probe_path, grader=None)
            body = menu.newest_menu_body(bodies_dir, since, body_timeout_s)
            if body is not None:
                state = menu.menu_state(body, expected)
            print(f"menu check {attempt + 1}/{retries + 1}: ready={state['ready']} missing={state['missing']} "
                  f"name-only={state['nameOnly']} body={'found' if body is not None else 'none'}", flush=True)
            if self.over_budget():
                return EXIT_SPEND
            if state["ready"]:
                menu_out.parent.mkdir(parents=True, exist_ok=True)
                menu_out.write_text(state["description"].rstrip("\n") + "\n")
                if state["unexpected"]:
                    print(f"WARNING: menu also lists skills not in {skills_dir}: {state['unexpected']}", flush=True)
                return 0
            if attempt < retries:
                time.sleep(wait_s)
        menu_out.parent.mkdir(parents=True, exist_ok=True)
        menu_out.with_name(menu_out.name + ".not-ready").write_text((state["description"] or "(no request body seen)") + "\n")
        return EXIT_MENU_NOT_READY

    def warm_up(self, retry_wait_s: float) -> bool:
        """One unmeasured attempt on the first task; a peers arm must delegate (else one retry). False = give up."""
        if self.warmup_path.exists() or not any(self.pending(t["taskId"], 0) for t in self.tasks):
            return True
        spec = self.schedule(0)[0]
        needs_peer = self.arm.startswith("peers")
        rec = self.attempt(spec, -1, path=self.warmup_path)
        if not needs_peer or rec["peerCalls"]:
            return True
        print(f"warm-up: no peer call; retrying in {retry_wait_s:.0f}s", flush=True)
        time.sleep(retry_wait_s)
        return bool(self.attempt(spec, -1, path=self.warmup_path)["peerCalls"])

    def run(self, repeats: int, *, max_reruns: int = 1, warmup: bool = False,
            warmup_retry_wait_s: float = WARMUP_RETRY_WAIT_S, menu_check: dict | None = None) -> int:
        if menu_check:
            rc = self.check_menu(**menu_check)
            if rc:
                print("STOP: the load_skill menu never listed every skill with its description; stack not run"
                      if rc == EXIT_MENU_NOT_READY else "STOP: spend guard during the menu check", file=sys.stderr)
                return rc
        if warmup:
            if not self.warm_up(warmup_retry_wait_s):
                print("STOP: warm-up found no peer call twice; the peers did not discover each other", file=sys.stderr)
                return EXIT_ARM_NOT_WORKING
            if self.over_budget():
                return EXIT_SPEND
        unfinished = 0
        for repeat in range(repeats):
            order = [t for t in self.schedule(repeat) if self.pending(t["taskId"], repeat)]
            failed = []
            for spec in order:
                if not is_measurable(self.attempt(spec, repeat)):
                    failed.append(spec)
                if self.over_budget():
                    return EXIT_SPEND
            for _ in range(max_reruns):
                retry, failed = failed, []
                for spec in retry:
                    if not is_measurable(self.attempt(spec, repeat, rerun=True)):
                        failed.append(spec)
                    if self.over_budget():
                        return EXIT_SPEND
            unfinished += len(failed)
        if unfinished:
            print(f"{unfinished} attempts never produced an ok record; see {self.infra_path}", file=sys.stderr)
            return EXIT_UNFINISHED
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="http://127.0.0.1:8800")
    ap.add_argument("--agent", default="BenchAgent")
    ap.add_argument("--platform-db", required=True)
    ap.add_argument("--tap-log", required=True, help="the tap log of this stack, for skill-load attribution")
    ap.add_argument("--max-spend", type=float, required=True, help="stop (exit 3) once records so far cost more, USD")
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--cases", default="all", help=CASES_HELP)
    ap.add_argument("--turn-timeout", type=float, default=TURN_TIMEOUT_S)
    ap.add_argument("--order-seed", type=int, default=20261117)
    ap.add_argument("--max-reruns", type=int, default=1)
    ap.add_argument("--warmup", action="store_true",
                    help="one unmeasured attempt first; a peers arm that makes no peer call twice exits 4")
    ap.add_argument("--skills-dir", help="skills arms: the skills directory the stack was given; turns on the menu check")
    ap.add_argument("--bodies-dir", help="where the stack's tap saves request bodies (default: the tap log's .bodies)")
    ap.add_argument("--menu-out", help="file for the verified load_skill menu (default: menu.txt next to --out)")
    ap.add_argument("--menu-retries", type=int, default=MENU_RETRIES)
    ap.add_argument("--menu-wait", type=float, default=MENU_WAIT_S)
    args = ap.parse_args(argv)
    try:
        tasks = load_tasks(args.cases)
    except ValueError as e:
        ap.error(str(e))
    client = SamClient(args.base_url, args.agent, pathlib.Path(args.platform_db))
    out = pathlib.Path(args.out)
    runner = Runner(client, args.arm, args.model, out, tasks, tap_log=args.tap_log, max_spend=args.max_spend,
                    turn_timeout=args.turn_timeout, order_seed=args.order_seed)
    menu_check = None
    if args.skills_dir:
        menu_check = {"skills_dir": pathlib.Path(args.skills_dir),
                      "bodies_dir": pathlib.Path(args.bodies_dir or pathlib.Path(args.tap_log).with_suffix(".bodies")),
                      "menu_out": pathlib.Path(args.menu_out or out.with_name("menu.txt")),
                      "retries": args.menu_retries, "wait_s": args.menu_wait}
    return runner.run(args.repeats, max_reruns=args.max_reruns, warmup=args.warmup, menu_check=menu_check)


if __name__ == "__main__":
    sys.exit(main())
