"""Spend so far from the proxy logs: every tap-*.jsonl under the given folders, priced per call.

  python -m scripts.tap_spend results/gpt6-*

Prints one line per model and a total; the sum covers warm-ups and set-aside attempts too, so it is
what the provider bills, not what the records report.
"""

import collections
import json
import pathlib
import sys

from common.pricing import PRICES, CallUsage, call_cost


def main() -> None:
    spend = collections.Counter()
    for folder in sys.argv[1:]:
        for tap in pathlib.Path(folder).rglob("tap-*.jsonl"):
            for line in tap.open():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                u, model = r.get("usage") or {}, r.get("model") or ""
                model = model.removeprefix("openai/")
                if model in PRICES and "input_tokens" in u:
                    spend[model] += call_cost(model, CallUsage(u["input_tokens"], u.get("cache_read_input_tokens") or 0,
                                                               u.get("cache_creation_input_tokens") or 0,
                                                               u.get("output_tokens") or 0))
    for model, usd in sorted(spend.items()):
        print(f"{model} ${usd:.2f}")
    print(f"total ${sum(spend.values()):.2f}")


if __name__ == "__main__":
    main()
