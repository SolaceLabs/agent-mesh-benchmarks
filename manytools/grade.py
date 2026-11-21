"""Grade the many-tools tasks.

grade()       - the answer: every expected string (case-insensitive) and number
                must be in the reply. Write tasks expect the confirmation id, which
                the tool derives from its key arguments, so a right id means the
                right call. This is the accuracy figure.
grade_trace() - the route, from the attempt's tap calls: whether each required
                call was made with its key arguments, calls to domain tools outside
                the task's required and allowed set (wrong-tool calls), domain calls
                the tool rejected, and calls to framework tools (load_skill,
                read_file, write_todos, ...).
"""

import json
import re

from longsession.grade import has_number
from manytools.world import BY_NAME

# world.call's error object; SAM re-wraps MCP results as {"mcp_tool_output": {"content": [{"text": {...}}]}}.
TOOL_ERROR = re.compile(r'"error"\s*:\s*"')


MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_MDY = re.compile(_MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", re.IGNORECASE)
_DMY = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH + r",?\s+(\d{4})", re.IGNORECASE)
NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"]
_AMPM = re.compile(r"\b(\d{1,2}):(\d{2})(?::\d{2})?\s*([ap])\.?m\b", re.IGNORECASE)
_WORD = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", re.IGNORECASE)


def _iso(month: str, day: str, year: str) -> str:
    m = next(i for i, name in enumerate(MONTHS) if name.startswith(month.lower()[:3])) + 1
    return f"{year}-{m:02d}-{int(day):02d}"


def normalized(reply: str) -> str:
    """The reply plus ISO forms of the dates it writes out ("August 17, 2027") and digits
    for the small numbers it spells ("Three"), so a correct answer in prose still matches."""
    extra = [_iso(m.group(1), m.group(2), m.group(3)) for m in _MDY.finditer(reply)]
    extra += [_iso(m.group(2), m.group(1), m.group(3)) for m in _DMY.finditer(reply)]
    extra += [str(NUMBER_WORDS.index(m.group(1).lower())) for m in _WORD.finditer(reply)]
    extra += [f"{int(h) % 12 + (12 if ap.lower() == 'p' else 0):02d}:{mm}" for h, mm, ap in _AMPM.findall(reply)]
    return reply + ("\n" + " ".join(extra) if extra else "")


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    reply = normalized(turns[-1]["text"]) if turns else ""
    low = reply.lower()
    strings_ok = all(s.lower() in low for s in spec["expectStrings"])
    numbers_ok = all(has_number(reply, v, tol) for v, tol in spec["expectNumbers"])
    return {"pass": bool(reply.strip()) and strings_ok and numbers_ok, "type": spec["type"]}


def _same(want, got) -> bool:
    if isinstance(want, (int, float)) and not isinstance(want, bool):
        try:
            return abs(float(got) - float(want)) < 1e-6
        except (TypeError, ValueError):
            return False
    return str(got).strip().lower() == str(want).strip().lower()


def matches(required: dict, call: dict) -> bool:
    return call["name"] == required["tool"] and all(_same(v, call["args"].get(k)) for k, v in required["args"].items())


def tool_uses(calls: list[dict]) -> list[dict]:
    """Every client-side tool call in order, with parsed arguments and whether it failed."""
    uses = []
    for i, call in enumerate(calls):
        response = call.get("response") or {}
        names = response.get("toolCalls") or []
        inputs = response.get("toolInputs") or [""] * len(names)
        results = (calls[i + 1].get("toolResults") or []) if i + 1 < len(calls) else []
        for j, name in enumerate(names):
            try:
                args = json.loads(inputs[j]) if j < len(inputs) and inputs[j] else {}
            except ValueError:
                args = {}
            text = (results[j] if j < len(results) else {}).get("text", "")
            failed = (results[j] if j < len(results) else {}).get("isError", False) or bool(TOOL_ERROR.search(text))
            uses.append({"name": name, "args": args if isinstance(args, dict) else {}, "failed": bool(failed)})
    return uses


def grade_trace(spec: dict, calls: list[dict]) -> dict:
    uses = tool_uses(calls)
    domain = [u for u in uses if u["name"] in BY_NAME]
    ok_names = {r["tool"] for r in spec["required"]} | set(spec["allowed"])
    required_met = [any(matches(r, u) for u in domain) for r in spec["required"]]
    return {
        "requiredCallsMet": all(required_met),
        "requiredMet": sum(required_met), "requiredTotal": len(required_met),
        "domainCalls": len(domain),
        "wrongToolCalls": sum(1 for u in domain if u["name"] not in ok_names),
        "wrongTools": sorted({u["name"] for u in domain if u["name"] not in ok_names}),
        "failedDomainCalls": sum(1 for u in domain if u["failed"]),
        "frameworkCalls": sum(1 for u in uses if u["name"] not in BY_NAME),
        "frameworkTools": sorted({u["name"] for u in uses if u["name"] not in BY_NAME}),
    }
