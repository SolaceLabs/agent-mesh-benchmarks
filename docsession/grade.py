"""Grade a document session.

The final file must match the expected runbook section by section and bullet by
bullet (whitespace normalized). recall turns need the expected bullet quoted in
the reply; show_section turns need every current bullet of the section, in order.
"""

import re
from collections import Counter

_WS = re.compile(r"\s+")


def norm(text: str) -> str:
    return _WS.sub(" ", text.replace("“", '"').replace("”", '"').replace("’", "'")).strip().strip('"').strip()


def parse(doc: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    for line in (doc or "").splitlines():
        s = line.strip()
        if s.startswith("## "):
            sections.append((norm(s[3:]), []))
        elif (s.startswith("- ") or s.startswith("* ")) and sections:
            sections[-1][1].append(norm(s[2:]))
    return sections


def grade_doc(content: str, expected: str) -> dict:
    got, want = parse(content), parse(expected)
    got_bullets = Counter(b for _, bs in got for b in bs)
    want_bullets = Counter(b for _, bs in want for b in bs)
    common = sum((got_bullets & want_bullets).values())
    precision = common / max(1, sum(got_bullets.values()))
    recall = common / max(1, sum(want_bullets.values()))
    return {"fileFound": bool(content), "exact": got == want,
            "sectionsOk": [t for t, _ in got] == [t for t, _ in want],
            "sectionsExpected": len(want), "bulletsExpected": sum(want_bullets.values()),
            "bulletsCorrect": common, "bulletF1": round(2 * precision * recall / max(1e-9, precision + recall), 4)}


def in_order(reply: str, items: list[str]) -> bool:
    flat, pos = norm(reply), 0
    for item in items:
        i = flat.find(norm(item), pos)
        if i < 0:
            return False
        pos = i + len(norm(item))
    return True


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    per_turn = []
    for i, s in enumerate(spec["turnSpecs"]):
        reply = turns[i]["text"] if i < len(turns) else ""
        if s["type"] == "recall":
            per_turn.append({"type": "recall", "pass": norm(s["expected"]) in norm(reply)})
        elif s["type"] == "show_section":
            per_turn.append({"type": "show_section", "pass": in_order(reply, s["expectedBullets"])})
    content = next((v for p, v in files.items() if p.rsplit("/", 1)[-1] == spec["file"]), "")
    final = grade_doc(content, spec["turnSpecs"][-1].get("expectedDoc", spec["expectedFinal"]))
    answered = sum(t["pass"] for t in per_turn)
    return {"pass": final["exact"] and answered == len(per_turn), "final": final,
            "answersPassed": answered, "answersTotal": len(per_turn), "turns": per_turn,
            "completedTurns": len(turns)}
