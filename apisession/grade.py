"""Grade an API session turn by turn: every expected string and number must appear in the reply."""

from longsession.grade import has_number


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    per_turn = []
    for i, s in enumerate(spec["turnSpecs"]):
        reply = turns[i]["text"] if i < len(turns) else ""
        ok = all(x in reply for x in s.get("expectStrings", [])) and all(
            has_number(reply, value, tol) for value, tol in s["expectNumbers"])
        per_turn.append({"type": s["type"], "pass": ok})
    passed = sum(t["pass"] for t in per_turn)
    return {"pass": passed == len(per_turn), "turnsPassed": passed,
            "turnAccuracy": round(passed / len(per_turn), 4), "turns": per_turn}
