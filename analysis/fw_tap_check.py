"""Accounting gate for the ADK and MAF arms, joined by the x-bench-tag header.

Each attempt's requests carry its tag (records' extra.tapTag); a compaction
summariser's requests carry the tag plus ":sum". For every record this compares
the usage the framework reported with the tap's lines for the agent's own tag,
field by field, and reports any summariser usage the framework did not see.
Passes when every field of the total agrees within 1%.

  python -m analysis.fw_tap_check <records.jsonl> <tap.jsonl>
"""

import collections
import json
import pathlib
import sys

from common import pricing, records

FIELDS = (("llmCalls", None), ("uncachedInput", "input_tokens"), ("cacheRead", "cache_read_input_tokens"),
          ("cacheWrite", "cache_creation_input_tokens"), ("output", "output_tokens"))


def tap_usage(lines: list[dict]) -> dict:
    out = {"llmCalls": len(lines)}
    for name, key in FIELDS[1:]:
        out[name] = sum((t.get("usage") or {}).get(key) or 0 for t in lines)
    return out


def tap_calls(lines: list[dict]) -> list[pricing.CallUsage]:
    return [pricing.CallUsage(uncached=(t.get("usage") or {}).get("input_tokens") or 0,
                              cache_read=(t.get("usage") or {}).get("cache_read_input_tokens") or 0,
                              cache_write=(t.get("usage") or {}).get("cache_creation_input_tokens") or 0,
                              output=(t.get("usage") or {}).get("output_tokens") or 0) for t in lines]


def by_tag(tap_path: pathlib.Path) -> dict[str, list[dict]]:
    groups = collections.defaultdict(list)
    for line in tap_path.read_text().splitlines():
        t = json.loads(line)
        if t.get("status") == 200 and t.get("tag"):
            groups[t["tag"]].append(t)
    return groups


def main() -> None:
    recs_path, tap_path = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    recs = records.load(recs_path)
    warm = recs_path.with_suffix(".warmup.jsonl")
    if warm.exists():
        recs += records.load(warm)
    groups = by_tag(tap_path)
    harness = collections.Counter()
    tapped = collections.Counter()
    summariser = collections.Counter()
    missing = 0
    for r in recs:
        tag = r["extra"]["tapTag"]
        if tag not in groups:
            missing += 1
        for name, _ in FIELDS:
            harness[name] += r["usage"][name]
        tapped.update(tap_usage(groups.get(tag, [])))
        summariser.update(tap_usage(groups.get(tag + ":sum", [])))
    worst = 0.0
    for name, _ in FIELDS:
        a, b = harness[name], tapped[name]
        diff = abs(a - b) / max(b, 1)
        worst = max(worst, diff)
        print(f"{name:14} framework={a:>12,} tap={b:>12,} diff={diff:.2%}")
    if summariser["llmCalls"]:
        print("summariser calls seen only by the tap:", dict(summariser))
    print(f"records={len(recs)} without tap lines={missing}")
    print("PASS" if worst <= 0.01 and not missing else "FAIL")
    sys.exit(0 if worst <= 0.01 and not missing else 1)


if __name__ == "__main__":
    main()
