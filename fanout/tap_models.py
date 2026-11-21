"""Accounting gate per model: compare each arm's recorded usage with its tap log, model by model.

  python -m fanout.tap_models results/fanout/run1

For every <arm>.jsonl (plus <arm>.warmup.jsonl and <arm>.infra-errors.jsonl) and its
tap-<arm>.jsonl in the directory: the records' calls[] (model normalised as pricing does) are
summed per model and compared with the tap lines that started inside an attempt's window,
summed per model from the provider's own usage block. Every field must agree within 1%, or the
arm's per-model cost is not trustworthy. A mixed arm shows its Haiku calls in the tap's column.
Exits 1 on any mismatch (a model seen on one side only counts as a mismatch).
"""

import collections
import pathlib
import sys

from common import records
from fanout import tap

TOLERANCE = 0.01
FIELDS = ("calls", "uncached", "read", "write", "output")
SUFFIXES = (".jsonl", ".warmup.jsonl", ".infra-errors.jsonl")


def arm_names(directory: pathlib.Path) -> list[str]:
    return sorted(p.name.removeprefix("tap-").removesuffix(".jsonl") for p in directory.glob("tap-*.jsonl"))


def record_totals(recs: list[dict]) -> dict[str, collections.Counter]:
    totals: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in recs:
        for c in r.get("calls") or []:
            totals[tap.model_key(c["model"])].update({"calls": 1, "uncached": c["uncached"], "read": c["cacheRead"],
                                                      "write": c["cacheWrite"], "output": c["output"]})
    return totals


def tap_totals(lines: list[dict], recs: list[dict]) -> dict[str, collections.Counter]:
    windows = [(r["startedAt"], r["seconds"]) for r in recs if "startedAt" in r]
    inside = [t for t in lines if any(lo <= t["ts"] <= lo + sec + tap.WINDOW_SLACK_S for lo, sec in windows)]
    totals: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for t in inside:
        if t.get("status") != 200:
            continue
        u = t.get("usage") or {}
        totals[tap.model_key(t.get("model"))].update({
            "calls": 1, "uncached": u.get("input_tokens", 0), "read": u.get("cache_read_input_tokens", 0),
            "write": u.get("cache_creation_input_tokens", 0), "output": u.get("output_tokens", 0)})
    return totals


def compare(arm: str, recs: list[dict], lines: list[dict]) -> bool:
    harness, provider = record_totals(recs), tap_totals(lines, recs)
    ok = True
    print(f"\n{arm}: {len(recs)} attempts, {len(lines)} tap lines")
    print(f"  {'model':<22}{'field':<9}{'records':>12}{'tap':>12}{'diff':>8}")
    for model in sorted(set(harness) | set(provider)):
        for field in FIELDS:
            a, b = harness[model][field], provider[model][field]
            rel = abs(a - b) / max(1, b, a)
            bad = rel > TOLERANCE
            ok &= not bad
            print(f"  {model:<22}{field:<9}{a:>12}{b:>12}{rel:>8.2%}{'  MISMATCH' if bad else ''}")
    haiku = sum(v["calls"] for m, v in provider.items() if "haiku" in m)
    print(f"  tap calls to haiku models: {haiku}; models in tap: {sorted(provider)}")
    return ok


def main() -> None:
    directory = pathlib.Path(sys.argv[1])
    ok = True
    for arm in arm_names(directory):
        recs = [r for suffix in SUFFIXES if (directory / f"{arm}{suffix}").exists()
                for r in records.load(directory / f"{arm}{suffix}")]
        ok &= compare(arm, recs, tap.load(directory / f"tap-{arm}.jsonl"))
    print("\nPER-MODEL ACCOUNTING GATE:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
