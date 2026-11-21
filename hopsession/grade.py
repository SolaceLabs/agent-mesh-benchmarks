"""Grade a multi-hop session turn by turn: tables like deliverables (every truth
row, every value within a cent, no extra rows), everything else like the API
session (every expected string and number in the reply)."""

import pathlib

from deliverables.grade import grade_table
from longsession.grade import has_number

ROOT = pathlib.Path(__file__).resolve().parents[1]


def grade_turn(spec: dict, reply: str) -> dict:
    if spec["type"] == "table":
        return {"type": "table", "k": spec["k"], **grade_table(reply, str(ROOT / spec["truth"]), spec["key"])}
    ok = all(x in reply for x in spec.get("expectStrings", [])) and all(
        has_number(reply, value, tol) for value, tol in spec["expectNumbers"])
    return {"type": spec["type"], "pass": ok}


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    per_turn = [grade_turn(s, turns[i]["text"] if i < len(turns) else "") for i, s in enumerate(spec["turnSpecs"])]
    passed = sum(t["pass"] for t in per_turn)
    tables = [t for t in per_turn if t["type"] == "table"]
    return {"pass": passed == len(per_turn), "turnsPassed": passed, "turnAccuracy": round(passed / len(per_turn), 4),
            "tablesPassed": sum(t["pass"] for t in tables), "tables": len(tables), "turns": per_turn}
