"""The log service both arms call: SAM through the stdio MCP server (mcp_server.py),
Deep Agents through native tools wrapping the same functions, so both get
byte-identical text. A raw log export: every entry of one service in a time
window, oldest first, stack traces included, no server-side search or level
filter. A window is 20-400 KB depending on service and length.
"""

import bisect
import functools
import pathlib

LOGS = pathlib.Path(__file__).resolve().parents[1] / "data" / "logsession" / "logs"
SERVICES = ["api-gateway", "checkout", "payments", "inventory", "auth", "search"]
MAX_WINDOW_MINUTES = 60
FIRST_TS, LAST_TS = "2026-10-28T12:00:00Z", "2026-10-28T16:00:00Z"


@functools.cache
def _entries(service: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(timestamps, entries); an entry is a line starting with a timestamp plus its continuation lines."""
    stamps, entries = [], []
    for line in (LOGS / f"{service}.log").read_text().splitlines():
        if line[:4] == "2026":
            stamps.append(line[:24])
            entries.append(line)
        elif entries:
            entries[-1] += "\n" + line
    return tuple(stamps), tuple(entries)


def _norm(ts: str) -> str:
    """Accept 2026-10-28T14:05:00Z, ...14:05Z, ...14:05:00.000Z or a +00:00 suffix; return ms precision."""
    ts = ts.strip().replace(" ", "T").removesuffix("Z").removesuffix("+00:00")
    date, _, time = ts.partition("T")
    parts = time.split(":")
    if len(parts) == 2:
        parts.append("00")
    sec = parts[2] if "." in parts[2] else parts[2] + ".000"
    return f"{date}T{int(parts[0]):02d}:{int(parts[1]):02d}:{sec[:6]:0<6}Z"


def _minutes(start: str, end: str) -> float:
    def secs(ts: str) -> float:
        h, m, s = ts[11:23].split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    return (secs(end) - secs(start)) / 60 if start[:10] == end[:10] else 1e9


def get_logs(service: str, start: str, end: str) -> str:
    """Raw log export for one service: every entry with start <= timestamp < end, oldest
    first, as plain text (one entry per line; stack traces continue on the following
    lines). Times are UTC ISO 8601, e.g. 2026-10-28T14:05:00Z. Logs are retained from
    2026-10-28T12:00:00Z to 2026-10-28T16:00:00Z; one call covers at most 60 minutes.
    Services: api-gateway, checkout, payments, inventory, auth, search."""
    if service not in SERVICES:
        return f"error: unknown service {service!r}; services: {', '.join(SERVICES)}"
    try:
        lo, hi = _norm(start), _norm(end)
    except (ValueError, IndexError):
        return "error: start and end must be UTC ISO 8601 timestamps, e.g. 2026-10-28T14:05:00Z"
    if hi <= lo:
        return "error: end must be after start"
    if _minutes(lo, hi) > MAX_WINDOW_MINUTES:
        return f"error: a window covers at most {MAX_WINDOW_MINUTES} minutes; split the request"
    stamps, entries = _entries(service)
    a, b = bisect.bisect_left(stamps, lo), bisect.bisect_left(stamps, hi)
    header = f"# service={service} start={lo} end={hi} entries={b - a}"
    return "\n".join((header, *entries[a:b])) + "\n"


def list_services() -> str:
    """The services whose logs the log service holds, and the retained time range."""
    return f"services: {', '.join(SERVICES)}\nretained: {FIRST_TS} to {LAST_TS} (UTC)"


TOOLS = [get_logs, list_services]
