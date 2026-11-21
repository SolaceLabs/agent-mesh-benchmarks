"""Shared answer extraction, applied identically to both arms."""

import re

_FINAL = re.compile(r"FINAL ANSWER\s*:\s*(.+)", re.IGNORECASE)
_WRAPPERS = re.compile(r"^[\s*_`\"']+|[\s*_`\"']+$")


def final_answer(text: str) -> str | None:
    """The answer on the last `FINAL ANSWER:` line, without markdown wrapping.

    The last marker wins: an earlier one is usually the agent quoting the
    instruction back. None when the response has no marker.
    """
    matches = _FINAL.findall(text or "")
    if not matches:
        return None
    return _WRAPPERS.sub("", matches[-1]).strip()
