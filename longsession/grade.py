"""Grade a long session turn by turn.

Tables and cross-references are graded like deliverables (every truth row, every
value within a cent, no extra rows); files by the named CSV in the arm's output;
scalars and recalls by the expected number appearing in the reply.
"""

import re

from deliverables.grade import grade_table

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def has_number(text: str, expected: float, tol: float) -> bool:
    flat = (text or "").replace(",", "").replace("$", "")
    return any(abs(float(n) - expected) <= tol + 1e-9 for n in _NUMBER.findall(flat))


def grade_turn(spec: dict, text: str, files: dict[str, str]) -> dict:
    kind = spec["type"]
    if kind in ("table", "crossref"):
        result = grade_table(text, spec["truth"], spec["key"])
    elif kind == "file":
        content = next((v for p, v in files.items() if p.rsplit("/", 1)[-1] == spec["file"]), "")
        fenced = f"```csv\n{content}\n```" if content else ""
        result = {**grade_table(fenced, spec["truth"], spec["key"]), "fileFound": bool(content)}
    else:
        result = {"pass": has_number(text, spec["expected"], spec["tol"])}
    return {"type": kind, "distance": spec.get("distance"), **result}


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    per_turn = [grade_turn(s, turns[i]["text"] if i < len(turns) else "", files)
                for i, s in enumerate(spec["turnSpecs"])]
    passed = sum(t["pass"] for t in per_turn)
    by_type: dict[str, list[int]] = {}
    for t in per_turn:
        by_type.setdefault(t["type"], [0, 0])
        by_type[t["type"]][0] += t["pass"]
        by_type[t["type"]][1] += 1
    return {"pass": passed == len(per_turn), "turnsPassed": passed, "turnAccuracy": round(passed / len(per_turn), 4),
            "byType": {k: {"passed": p, "total": n} for k, (p, n) in by_type.items()}, "turns": per_turn}
