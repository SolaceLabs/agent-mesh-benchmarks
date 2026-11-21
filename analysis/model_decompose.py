"""Where each framework's spend goes on one model: per arm, from the proxy log, the calls, tokens and cost of
uncached input, cache reads, cache writes, visible output and thinking, and the share of the prompt that was
read from cache.

  python -m analysis.model_decompose results/gemini-tables/gemini-4-neon results/gpt6-tables/gpt-6-sol ...

Thinking is billed as output; visible output is output minus thinking. Every call on the log counts, warm-ups
included, so totals can exceed the records' sums slightly.
"""

import json
import pathlib
import sys

from common.pricing import PRICES


def arm_totals(tap: pathlib.Path) -> dict:
    t = {"calls": 0, "uncached": 0, "read": 0, "write": 0, "output": 0, "thinking": 0}
    for line in tap.open():
        r = json.loads(line)
        u = r.get("usage") or {}
        if "input_tokens" not in u:
            continue
        t["calls"] += 1
        t["uncached"] += u["input_tokens"]
        t["read"] += u.get("cache_read_input_tokens") or 0
        t["write"] += u.get("cache_creation_input_tokens") or 0
        t["output"] += u.get("output_tokens") or 0
        t["thinking"] += u.get("reasoning_tokens") or 0
    return t


def main() -> None:
    for folder in map(pathlib.Path, sys.argv[1:]):
        model = folder.name
        rates = PRICES[model][0]
        print(f"== {folder}")
        for tap in sorted(folder.glob("tap-*.jsonl")):
            t = arm_totals(tap)
            if not t["calls"]:
                continue
            visible = t["output"] - t["thinking"]
            cost = {"uncached": t["uncached"] * rates.input, "read": t["read"] * rates.cache_read,
                    "write": t["write"] * rates.cache_write_5m, "visible": visible * rates.output,
                    "thinking": t["thinking"] * rates.output}
            total = sum(cost.values()) / 1e6
            prompt = t["uncached"] + t["read"] + t["write"]
            print(f"  {tap.stem[4:]:12} calls {t['calls']:5}  ${total:7.3f}  per call: prompt {prompt / t['calls']:8,.0f} "
                  f"cached {t['read'] / max(1, prompt):4.0%}  visible out {visible / t['calls']:6,.0f}  "
                  f"thinking {t['thinking'] / t['calls']:6,.0f}  | cost split "
                  + " ".join(f"{k} {v / 1e6 / total:4.0%}" for k, v in cost.items()))


if __name__ == "__main__":
    main()
