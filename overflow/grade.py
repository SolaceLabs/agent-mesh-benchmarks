"""Grade the overflow session turn by turn: every expected string (case-insensitive)
and number must be in that turn's reply. Accuracy is reported by turn type:
recent (fetch, followup) vs early (early_data, early_fact)."""

from longsession.grade import has_number
from manytools.grade import normalized

RECENT = ("fetch", "followup")
EARLY = ("early_data", "early_fact")


def turn_pass(spec: dict, reply: str) -> bool:
    reply = normalized(reply or "")
    low = reply.lower()
    return bool(low.strip()) and all(s.lower() in low for s in spec["expectStrings"]) and all(
        has_number(reply, v, tol) for v, tol in spec["expectNumbers"])


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    per_turn = [{"type": s["type"], "pass": turn_pass(s, turns[i]["text"] if i < len(turns) else "")}
                for i, s in enumerate(spec["turnSpecs"])]
    by_type: dict[str, list[int]] = {}
    for t in per_turn:
        by_type.setdefault(t["type"], [0, 0])
        by_type[t["type"]][0] += t["pass"]
        by_type[t["type"]][1] += 1
    group = lambda kinds: [sum(by_type.get(k, [0, 0])[0] for k in kinds), sum(by_type.get(k, [0, 0])[1] for k in kinds)]  # noqa: E731
    passed = sum(t["pass"] for t in per_turn)
    return {"pass": passed == len(per_turn), "turnsPassed": passed, "turnAccuracy": round(passed / len(per_turn), 4),
            "byType": {k: {"passed": p, "total": n} for k, (p, n) in by_type.items()},
            "recent": group(RECENT), "early": group(EARLY), "turns": per_turn}
