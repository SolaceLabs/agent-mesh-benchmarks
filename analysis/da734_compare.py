"""Deep Agents 0.7.32 vs 0.7.34 on the families the 0.7.33/0.7.34 fixes touch.

  python -m analysis.da734_compare

Per family and model: Deep Agents cost, turns correct, grep calls, peak prompt and calls
over 100k tokens on each version, and the Agent Mesh / Deep Agents cost ratio (mean cost
per run, the same as total over total when the run counts match) against each. Agent Mesh records are the ones the published ratios use.
"""

import json
import pathlib

R = pathlib.Path(__file__).resolve().parent.parent / "results"
SONNET, HAIKU = "claude-sonnet-5-5", "claude-haiku-5-5"

FAMILIES = [
    # family, model, Agent Mesh record, Deep Agents 0.7.32 record, Deep Agents 0.7.34 record
    ("uploads", SONNET, "uploadsession/{m}/sam-all", "uploadsession-norg/{m}/da-stock-all", "da734-uploadsession/{m}/da-stock-all"),
    ("uploads", HAIKU, "uploadsession/{m}/sam-all", "uploadsession-norg/{m}/da-stock-all", "da734-uploadsession/{m}/da-stock-all"),
    ("logs", SONNET, "logsession/{m}/sam-log-all", "logsession-norg/{m}/da-stock-all", "da734-logsession/{m}/da-stock-all"),
    ("logs", HAIKU, "logsession/{m}/sam-log-all", "logsession-norg/{m}/da-stock-all", "da734-logsession/{m}/da-stock-all"),
    ("incident", SONNET, "overflow/{m}/sam-all", "overflow/{m}/da-stock-all", "da734-overflow/{m}/da-stock-all"),
    ("incident", HAIKU, "overflow/{m}/sam-all", "overflow/{m}/da-stock-all", "da734-overflow/{m}/da-stock-all"),
    ("long 40-turn", SONNET, "m1104-longsession/{m}/sam-all", "longsession/{m}/da-stock-all", "da734-longsession/{m}/da-stock-all"),
    ("long 40-turn", HAIKU, "m1104-haiku-long/{m}/sam-all", "haiku-long/{m}/da-stock-all", "da734-longsession/{m}/da-stock-all"),
]


def load(rel: str, model: str) -> list[dict]:
    p = R / (rel.format(m=model) + ".jsonl")
    return [json.loads(line) for line in p.open()] if p.exists() else []


def calls_over_100k(rel: str, model: str) -> int | None:
    tap = R / rel.format(m=model)
    tap = tap.parent / f"tap-{tap.name.rsplit('-', 1)[0]}.jsonl"
    if not tap.exists():
        return None
    n = 0
    for line in tap.open():
        u = json.loads(line).get("usage") or {}
        if u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0) > 100_000:
            n += 1
    return n


def stats(recs: list[dict]) -> dict:
    turns = [t for r in recs for t in (r.get("grade") or {}).get("turns", [])]
    return {
        "n": len(recs),
        "cost": sum(r["usage"]["costUsd"] or 0 for r in recs),
        "ok": f"{sum(bool(t.get('pass')) for t in turns)}/{len(turns)}",
        "grep": sum(r.get("toolCallsByName", {}).get("grep", 0) for r in recs),
        "peak": max((r["usage"]["peakPrompt"] for r in recs), default=0),
        "errors": sum(r.get("status") != "ok" for r in recs),
    }


def main() -> None:
    hdr = f"{'family':13} {'model':6} | {'AM $':>7} | {'DA .32 $':>8} {'ok':>8} {'grep':>4} {'>100k':>5} {'ratio':>6} | {'DA .34 $':>8} {'ok':>8} {'grep':>4} {'>100k':>5} {'ratio':>6} {'n/err':>5}"
    print(hdr)
    print("-" * len(hdr))
    for fam, model, sam, old, new in FAMILIES:
        s, o, n = stats(load(sam, model)), stats(load(old, model)), stats(load(new, model))
        short = "Sonnet" if model == SONNET else "Haiku"
        ro = (s["cost"] / s["n"]) / (o["cost"] / o["n"]) if o["n"] else float("nan")
        rn = (s["cost"] / s["n"]) / (n["cost"] / n["n"]) if n["n"] else float("nan")
        print(f"{fam:13} {short:6} | {s['cost']:7.3f} | {o['cost']:8.3f} {o['ok']:>8} {o['grep']:4} {str(calls_over_100k(old, model)):>5} {ro:6.3f} | "
              f"{n['cost']:8.3f} {n['ok']:>8} {n['grep']:4} {str(calls_over_100k(new, model)):>5} {rn:6.3f} {n['n']}/{n['errors']}")


if __name__ == "__main__":
    main()
