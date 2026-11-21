"""Accounting gate: compare an arm's recorded usage with its tap log.

  python -m analysis.tap_check results/.../da-stock.jsonl results/.../tap-da-stock.jsonl

Every request the tap saw carries the provider's own usage block. Summed over
the run, those totals must match the harness records within 1% on every field,
or the arm's cost numbers are not trustworthy. Also reports what each arm sent
(thinking, temperature, max_tokens) so a configuration mismatch is visible.
"""

import collections
import json
import pathlib
import sys

from common import records


def main() -> None:
    recs = records.load(pathlib.Path(sys.argv[1]))
    warmup = pathlib.Path(sys.argv[1]).with_suffix(".warmup.jsonl")
    if warmup.exists():
        recs += records.load(warmup)
    taps = [json.loads(l) for l in pathlib.Path(sys.argv[2]).read_text().splitlines() if l.strip()]
    windows = [(r["startedAt"], r["startedAt"] + r["seconds"] + 1) for r in recs if "startedAt" in r]
    if windows:
        taps = [t for t in taps if any(lo <= t["ts"] <= hi for lo, hi in windows)]
    harness = collections.Counter()
    for r in recs:
        u = r["usage"]
        harness.update({"calls": u["llmCalls"], "uncached": u["uncachedInput"], "read": u["cacheRead"],
                        "write": u["cacheWrite"], "output": u["output"]})
    tap = collections.Counter()
    sent = collections.Counter()
    for t in taps:
        if t.get("status") != 200:
            sent[f"status={t.get('status')}"] += 1
            continue
        u = t.get("usage") or {}
        tap.update({"calls": 1, "uncached": u.get("input_tokens", 0), "read": u.get("cache_read_input_tokens", 0),
                    "write": u.get("cache_creation_input_tokens", 0), "output": u.get("output_tokens", 0)})
        sent[f"thinking={json.dumps(t.get('thinking'))}"] += 1
        sent[f"temperature_sent={t.get('hasTemperature')}"] += 1
        sent[f"max_tokens={t.get('maxTokens')}"] += 1
        sent[f"model={t.get('model')}"] += 1
    ok = True
    for k in ("calls", "uncached", "read", "write", "output"):
        a, b = harness[k], tap[k]
        rel = abs(a - b) / max(1, b)
        ok &= rel <= 0.01
        print(f"{k:9} harness={a:>10} tap={b:>10} diff={rel:.2%}")
    print("requests as sent:", dict(sent))
    print("ACCOUNTING GATE:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
