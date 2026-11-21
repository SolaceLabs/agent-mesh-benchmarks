"""Grade a monitor's heartbeat replies against the expected notifications.

An agent replies {"notifications": [{"event_id", "rule", "message"}]}. A workflow
or pipeline replies {"notifications": [...], "escalations": [event_id, ...]},
the rule rows from its SQL step and the complaints its model step flagged.
Scoring is on event ids: a reported id that is expected is a hit, anything else
is a false alarm (an id from another window included), an id reported again in a later
heartbeat is a duplicate, and an expected id never reported is a miss. An id listed
twice in one reply (a workflow whose SQL rule and judge both flag one complaint) is
one notification, counted apart as sameReplyRepeats.
"""

import json
import re

_EVENT_ID = re.compile(r"EV\d{6}")


def _json_objects(text: str) -> list:
    """Every top-level JSON object in the text, last first."""
    found, depth, start = [], 0, None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                try:
                    found.append(json.loads(text[start:i + 1]))
                except json.JSONDecodeError:
                    pass
    return found[::-1]


def reported_ids(text: str) -> tuple[list[str], bool]:
    """The event ids a reply reports, and whether the reply parsed as the expected JSON."""
    for obj in _json_objects(text or ""):
        if not isinstance(obj, dict) or "notifications" not in obj:
            continue
        ids = []
        for n in obj.get("notifications") or []:
            eid = n.get("event_id") if isinstance(n, dict) else None
            if isinstance(eid, str):
                ids.append(eid)
        escalations = obj.get("escalations")
        if isinstance(escalations, list):
            ids += [e for e in escalations if isinstance(e, str) and _EVENT_ID.fullmatch(e)]
        ids += _decided(obj.get("complaints"), obj.get("judgments"))
        return ids, True
    return _EVENT_ID.findall(text or ""), False


def _decided(complaints, judgments) -> list[str]:
    """The complaints a decision-node map answered yes for, pairing items by position."""
    if not isinstance(complaints, list) or not isinstance(judgments, list):
        return []
    out = []
    for c, j in zip(complaints, judgments):
        answer = ((j or {}).get("answers") or {}).get("threat") if isinstance(j, dict) else None
        if isinstance(c, dict) and isinstance(answer, dict) and answer.get("value") is True:
            out.append(c.get("event_id"))
    return [e for e in out if isinstance(e, str)]


def grade_turns(turn_specs: list[dict], turns: list[dict]) -> dict:
    seen: set[str] = set()
    per_turn, hits, false_alarms, dups, misses, repeats = [], 0, 0, 0, 0, 0
    quiet, quiet_ok, unparsed = 0, 0, 0
    for spec, turn in zip(turn_specs, turns):
        expected = set(spec["expected"])
        ids, parsed = reported_ids(turn.get("text", ""))
        unparsed += not parsed
        unique = list(dict.fromkeys(ids))
        t_dup = sum(1 for e in unique if e in seen)
        repeats += len(ids) - len(unique)
        fresh = [e for e in unique if e not in seen]
        seen.update(unique)
        t_hit = sum(1 for e in fresh if e in expected)
        t_fa = sum(1 for e in fresh if e not in expected)
        t_miss = len(expected - set(unique))
        hits, false_alarms, dups, misses = hits + t_hit, false_alarms + t_fa, dups + t_dup, misses + t_miss
        if not expected:
            quiet += 1
            quiet_ok += not unique
        per_turn.append({"hits": t_hit, "falseAlarms": t_fa, "duplicates": t_dup, "misses": t_miss,
                         "parsed": parsed, "reported": unique})
    expected_total = sum(len(s["expected"]) for s in turn_specs[:len(turns)])
    precision = hits / (hits + false_alarms) if hits + false_alarms else (1.0 if not expected_total else 0.0)
    recall = hits / expected_total if expected_total else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"pass": misses == 0 and false_alarms == 0 and dups == 0 and len(turns) == len(turn_specs),
            "hits": hits, "falseAlarms": false_alarms, "duplicates": dups, "sameReplyRepeats": repeats, "misses": misses,
            "expected": expected_total, "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(f1, 4), "quietHeartbeats": quiet, "quietCorrect": quiet_ok, "unparsed": unparsed,
            "turnsGraded": len(turns), "perTurn": per_turn}


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:  # noqa: ARG001
    return grade_turns(spec["turnSpecs"], turns)
