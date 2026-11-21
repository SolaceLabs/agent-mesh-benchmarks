"""Grade a session turn by turn on the reply's final `Answer:` line.

Every turn asks for a final line `Answer: <value>`; the grade reads that line
(the last one if there are several, else the reply's last non-empty line), so a
reply that discusses distractors in its reasoning is not penalised and one that
lists several candidates as its answer is. A turn passes when every expected
string appears in the answer as a whole token, no reject string does, and every
expected number is present within tolerance. Shared with uploadsession.
"""

import re

from longsession.grade import has_number

_ANSWER = re.compile(r"^\W*answer\W*:\s*(.*)$", re.IGNORECASE)
_DECOR = re.compile(r"[*`_]")


def answer_text(reply: str) -> tuple[str, bool]:
    """The answer the reply commits to, and whether it came from an `Answer:` line."""
    lines = [l.strip() for l in (reply or "").splitlines() if l.strip()]
    for line in reversed(lines):
        m = _ANSWER.match(_DECOR.sub("", line))
        if m:
            return m.group(1).strip(), True
    return (_DECOR.sub("", lines[-1]) if lines else ""), False


def has_token(text: str, value: str) -> bool:
    """value appears with no letter, digit or underscore on either side; a version may carry a leading v."""
    if re.fullmatch(r"\d+(\.\d+)+", value):
        text = re.sub(r"(?<![A-Za-z])[vV](?=\d)", "", text)
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(value)}(?![A-Za-z0-9_])", text, re.IGNORECASE) is not None


def grade_turn(spec: dict, reply: str) -> dict:
    answer, explicit = answer_text(reply)
    ok = (all(has_token(answer, s) for s in spec.get("expectStrings", []))
          and not any(has_token(answer, s) for s in spec.get("rejectStrings", []))
          and all(has_number(answer, value, tol) for value, tol in spec.get("expectNumbers", [])))
    return {"type": spec["type"], "pass": bool(answer) and ok, "answerLine": explicit, "answer": answer[:200]}


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    per_turn = [grade_turn(s, turns[i]["text"] if i < len(turns) else "") for i, s in enumerate(spec["turnSpecs"])]
    passed = sum(t["pass"] for t in per_turn)
    by_type: dict[str, list[int]] = {}
    for t in per_turn:
        by_type.setdefault(t["type"], [0, 0])
        by_type[t["type"]][0] += t["pass"]
        by_type[t["type"]][1] += 1
    return {"pass": passed == len(per_turn), "turnsPassed": passed,
            "turnAccuracy": round(passed / len(per_turn), 4),
            "byType": {k: f"{p}/{n}" for k, (p, n) in sorted(by_type.items())}, "turns": per_turn}
