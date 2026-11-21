"""Read an Anthropic tap log (common/anthropic_tap.py) and attribute its lines to attempts.

A tap line's `ts` is when the request STARTED (the proxy stamps it before forwarding) and `seconds`
is how long the provider took to finish the response, so a request belongs to an attempt when its
`ts` falls inside the attempt's [startedAt, startedAt + seconds] window. That is unambiguous because
an arm never runs two attempts at once.
"""

import json
import pathlib
import statistics

from fanout.run import price_key

WINDOW_SLACK_S = 1.0
TOKEN_FIELDS = {"input": "input_tokens", "cacheRead": "cache_read_input_tokens",
                "cacheWrite": "cache_creation_input_tokens", "output": "output_tokens"}


def load(path: pathlib.Path | str | None) -> list[dict]:
    """The log's lines; a missing file or a torn last line yields what could be read."""
    if not path or not pathlib.Path(path).exists():
        return []
    lines = []
    for text in pathlib.Path(path).read_text().splitlines():
        try:
            lines.append(json.loads(text))
        except ValueError:
            continue
    return lines


def in_window(lines: list[dict], started_at: float, seconds: float) -> list[dict]:
    return [t for t in lines if started_at <= t["ts"] <= started_at + seconds + WINDOW_SLACK_S]


def model_key(name: str | None) -> str:
    """The pricing key of a tap model name, else the raw name."""
    return price_key(name or "") or name or "unknown"


def busy_seconds(lines: list[dict]) -> float:
    """Seconds with at least one provider request in flight: the union of [ts, ts + seconds]."""
    total, end = 0.0, float("-inf")
    for lo, hi in sorted((t["ts"], t["ts"] + (t.get("seconds") or 0.0)) for t in lines):
        total += max(0.0, hi - max(lo, end))
        end = max(end, hi)
    return total


def summarize(lines: list[dict]) -> dict:
    """What the provider saw for one attempt's tap lines."""
    non200: dict[str, int] = {}
    by_model: dict[str, dict[str, int]] = {}
    for t in lines:
        if t.get("status") != 200:
            non200[str(t.get("status"))] = non200.get(str(t.get("status")), 0) + 1
            continue
        usage = t.get("usage") or {}
        row = by_model.setdefault(t.get("model") or "unknown", {"calls": 0, **{f: 0 for f in TOKEN_FIELDS}})
        row["calls"] += 1
        for field, key in TOKEN_FIELDS.items():
            row[field] += usage.get(key) or 0
    ttfbs = [t["ttfb"] for t in lines if t.get("ttfb") is not None]
    return {"calls": len(lines), "non200": non200,
            "providerSecondsSum": round(sum(t.get("seconds") or 0.0 for t in lines), 3),
            "providerSecondsMaxOverlapEstimate": round(busy_seconds(lines), 3),
            "ttfbMedian": round(statistics.median(ttfbs), 3) if ttfbs else None, "byModel": by_model}


def attempt_tap(path: pathlib.Path | str | None, record: dict) -> dict:
    return summarize(in_window(load(path), record["startedAt"], record["seconds"]))
