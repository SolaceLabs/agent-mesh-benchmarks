"""Grade a fan-out attempt: one reply holding `A1:`..`A<k>:` lines (and `S:` for lookup/notes).

An answer line passes when every expected string is a whole token of it, no reject string is, and
the FIRST number on the line equals the expected number (tolerance as given). Clock times, `5xx`
tokens, ISO dates/timestamps and thousands separators are removed first, so "4 (the 14:27 window
had more 5xx responses)" reads as 4 and "9 (vs 14:27 window)" as 9. On the synthesis `S:` line
the comparison is on absolute values, because the question asks for a difference. Reject strings
apply to the answer line only. In the notes regime each question also needs an artifact
`note-<n>.md` of at least 350 words whose last explicit `Answer:` line passes the same check (the
note body is not graded: it quotes log lines that carry the distractors). The run passes only when
every item, the synthesis and every note pass.
"""

import re

from logsession.grade import answer_text, has_token

MIN_NOTE_WORDS = 350
_DECOR = re.compile(r"[*`_]")
_NOT_A_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+Z?)?|\b\d{1,2}:\d{2}(?::\d{2})?\b|\b\d[xX]{2}\b")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?")


def answer_line(reply: str, label: str) -> str | None:
    """Text after the LAST line `<label>:`, ignoring markdown decoration and case."""
    pattern = re.compile(rf"^\W*{label}\W*:\s*(.*)$", re.IGNORECASE)
    found = None
    for line in (reply or "").splitlines():
        m = pattern.match(_DECOR.sub("", line))
        if m:
            found = m.group(1).strip()
    return found


def first_number(text: str) -> float | None:
    """The first number of an answer once clock times, `5xx`, dates and thousands separators are removed."""
    m = _NUMBER.search(_NOT_A_VALUE.sub(" ", _THOUSANDS.sub("", (text or "").replace("$", ""))))
    return float(m.group()) if m else None


def matches(spec: dict, text: str, *, absolute: bool = False) -> bool:
    if not all(has_token(text, s) for s in spec.get("expectStrings", [])):
        return False
    if any(has_token(text, s) for s in spec.get("rejectStrings", [])):
        return False
    for value, tol in spec.get("expectNumbers", []):
        got = first_number(text)
        if got is None or abs((abs(got) if absolute else got) - value) > tol + 1e-9:
            return False
    return True


def find_note(files: dict[str, str], n: int) -> str | None:
    """Content of the artifact named note-<n>.md (zero padding, case and a directory prefix allowed)."""
    name = re.compile(rf"note-0*{n}\.md", re.IGNORECASE)
    found = [text for path, text in files.items() if name.fullmatch(path.rsplit("/", 1)[-1])]
    return max(found, key=lambda t: len(t.split()), default=None)


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    reply = turns[0]["text"] if turns else ""
    notes = spec["regime"] == "notes"
    detail, words = [], []
    for n, item in enumerate(spec["items"], 1):
        answer = answer_line(reply, f"A{n}") or ""
        row = {"n": n, "type": item["type"], "pass": bool(answer) and matches(item, answer), "answer": answer[:120],
               "notePass": None, "noteAnswer": None}
        if notes:
            note = find_note(files, n)
            words.append(len(note.split()) if note is not None else 0)
            note_answer, explicit = answer_text(note or "")
            row["noteAnswer"] = note_answer[:120] if explicit else ""
            row["notePass"] = explicit and words[-1] >= MIN_NOTE_WORDS and matches(item, note_answer)
        detail.append(row)
    synth_pass = None
    if spec.get("synth"):
        synth = answer_line(reply, "S") or ""
        synth_pass = bool(synth) and matches(spec["synth"], synth, absolute=True)
    items_passed = sum(d["pass"] for d in detail)
    notes_passed = sum(d["notePass"] for d in detail) if notes else None
    return {"pass": items_passed == len(detail) and synth_pass is not False and (not notes or notes_passed == len(detail)),
            "itemsPassed": items_passed, "items": len(detail), "synthPass": synth_pass,
            "notesPassed": notes_passed, "noteWords": words if notes else None, "detail": detail}
