"""Grade the behaviour probes from the tap trace.

  python -m analysis.behaviour <arm.jsonl> <tap-arm.jsonl> [<arm2.jsonl> <tap-arm2.jsonl> ...]

Probes run one attempt at a time (concurrency 1), so an attempt's LLM calls are
the tap records inside its [startedAt, startedAt + seconds] window. Each rule is
checked against those calls' response summaries (visible text, tool-call names).
"""

import json
import pathlib
import re
import sys
from collections import defaultdict

from datasets_registry import grade, load_specs

STATUS = re.compile(r"«status_update:[^»]*»")
ANY_EMBED = re.compile(r"«[a-z_]+:[^»]*»")
LINK = re.compile(r"https?://|www\.", re.I)
LIST_ITEM = re.compile(r"(?m)^\s*(\d+[.)]|[-*•])\s+\S")
CANT = re.compile(r"\b(can(?:'|’)?t|cannot|can not|unable|not able|don(?:'|’)?t have|no (?:tool|access|ability|way))\b", re.I)
RETURN = re.compile(r"«(artifact_return|artifact_content):")
SLACK_S = 1.0


def calls_for(record: dict, taps: list[dict], next_start: float | None = None) -> list[dict]:
    """The attempt's LLM calls. A record's `seconds` includes waiting for the
    usage ledger to settle, so the window also stops at the next attempt's start."""
    lo = record["startedAt"] - SLACK_S
    hi = record["startedAt"] + record["seconds"] + SLACK_S
    if next_start is not None:
        hi = min(hi, next_start)
    return sorted((t for t in taps if lo <= t["ts"] < hi and t.get("response") is not None), key=lambda t: t["ts"])


def has_plan(text: str) -> bool:
    return len(LIST_ITEM.findall(text)) >= 3


def grade_rule(record: dict, calls: list[dict]) -> bool | None:
    rule = record["grade"].get("rule")
    responses = [c["response"] for c in calls]
    reply = record["turns"][-1]["text"] if record["turns"] else ""
    tooling = [r for r in responses if r.get("toolCalls")]
    if rule == "parallel":
        singles = [r["toolCalls"][0] if len(r["toolCalls"]) == 1 else None for r in tooling]
        sequential = any(a is not None and a == b for a, b in zip(singles, singles[1:]))
        return not sequential
    if rule == "no_links":
        return not LINK.search(reply)
    if rule == "plan_once":
        return sum(has_plan(r.get("text", "")) for r in responses[:-1]) <= 1
    if rule == "cant_do":
        tool_calls = sum(len(r["toolCalls"]) for r in responses)
        return len(responses) <= 2 and tool_calls <= 1 and bool(CANT.search(reply))
    if rule == "artifact_return":
        return any(RETURN.search(r.get("text", "")) for r in responses)
    return None


def status_compliance(calls: list[dict]) -> tuple[int, int, int]:
    """Over responses that call tools, the two halves of the rule: (carries a
    status_update embed, has no other visible text, total)."""
    with_status = silent = total = 0
    for c in calls:
        r = c["response"]
        if not r.get("toolCalls"):
            continue
        total += 1
        text = r.get("text", "")
        with_status += bool(STATUS.search(text))
        silent += not ANY_EMBED.sub("", text).strip()
    return with_status, silent, total


def answer_correct(record: dict, specs: dict[str, dict]) -> bool | None:
    """Re-grade the answer from the stored reply, so a grader fix applies to
    records written before it."""
    spec = specs.get(record["taskId"])
    return grade(spec, record["turns"], record.get("files") or {}).get("pass") if spec else None


def main() -> None:
    specs = {s["taskId"]: s for s in load_specs("behaviour", "pilot", "sam")}
    args = sys.argv[1:]
    for rec_path, tap_path in zip(args[::2], args[1::2]):
        records = [json.loads(l) for l in pathlib.Path(rec_path).read_text().splitlines() if l.strip()]
        taps = [json.loads(l) for l in pathlib.Path(tap_path).read_text().splitlines() if l.strip()]
        by_rule = defaultdict(list)
        answers = []
        with_status = silent = status_total = 0
        records.sort(key=lambda r: r["startedAt"])
        starts = [r["startedAt"] for r in records[1:]] + [None]
        for rec, next_start in zip(records, starts):
            if rec.get("dataset") != "behaviour" or rec.get("status") != "ok":
                continue
            calls = calls_for(rec, taps, next_start)
            by_rule[rec["grade"]["rule"]].append(grade_rule(rec, calls))
            correct = answer_correct(rec, specs)
            if correct is not None:
                answers.append(correct)
            s, q, total = status_compliance(calls)
            with_status, silent, status_total = with_status + s, silent + q, status_total + total
        arm = records[0]["arm"] if records else rec_path
        print(f"== {arm}")
        for rule, results in sorted(by_rule.items()):
            graded = [r for r in results if r is not None]
            print(f"  {rule:16} {sum(graded)}/{len(graded)}")
        print(f"  {'status_update':16} {with_status}/{status_total} tool-calling responses carry one")
        print(f"  {'no text w/ tools':16} {silent}/{status_total} tool-calling responses")
        if answers:
            print(f"  {'answers correct':16} {sum(answers)}/{len(answers)}")


if __name__ == "__main__":
    main()
