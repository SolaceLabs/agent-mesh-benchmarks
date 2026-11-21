"""How big Deep Agents' grep results were, from the tap: for every grep call, the
growth of the next request body (the grep result, JSON-escaped, plus the call
itself). Used to compare DA as installed (Python grep fallback) with DA given
ripgrep.

  python -m overflow.grep_sensitivity <tap-da-*.jsonl> [...]
"""

import json
import pathlib
import statistics
import sys


def main() -> None:
    for path in sys.argv[1:]:
        taps = sorted((json.loads(l) for l in pathlib.Path(path).read_text().splitlines() if l.strip()),
                      key=lambda t: t["ts"])
        taps = [t for t in taps if t.get("status") == 200]
        growth = []
        for a, b in zip(taps, taps[1:]):
            names = (a.get("response") or {}).get("toolCalls") or []
            if "grep" in names and b.get("requestBytes") and a.get("requestBytes"):
                growth.append(b["requestBytes"] - a["requestBytes"])
        evicted = sum(1 for t in taps for r in t.get("toolResults") or [] if r["text"].startswith("Tool result too large"))
        print(f"{path}: grep calls {len(growth)}, next-request growth median "
              f"{statistics.median(growth) if growth else 0:,.0f} B, max {max(growth, default=0):,} B, "
              f"total {sum(growth):,} B; evicted tool results {evicted}")


if __name__ == "__main__":
    main()
