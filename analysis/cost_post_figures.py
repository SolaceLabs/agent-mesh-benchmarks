"""Every figure the cost post quotes, from one result set's raw records and proxy logs.

  python -m analysis.cost_post_figures --set published --base <published results dir>
  python -m analysis.cost_post_figures --set reproduced [--base results]

`published` reads the records of the original runs (not published as raw data);
`reproduced` reads this repository's results (release 2.588.1 and Deep Agents 0.7.34, straight to
the Anthropic API; uploads from the ten-run set). Every cost is the provider's own usage priced at
Anthropic list prices. Ratios are Agent Mesh over Deep Agents, mean cost per run, unless a line
says otherwise. Run it on both sets to see which figures moved.
"""

import argparse
import json
import pathlib
import random
import statistics as st
import sys

from analysis import feed as feedmod
from common.pricing import HAIKU_TIER_THRESHOLD, CallUsage, call_cost

S, H = "claude-sonnet-5-5", "claude-haiku-5-5"
JEV_PER_DECISION = feedmod.JEV_PER_DECISION

# family -> (Agent Mesh records, Deep Agents records), relative to the set's base, {m} = model
SETS = {
    "published": {
        "tables": ("m1104-sample/{m}/sam-main1104.jsonl", "sample/{m}/da-stock.jsonl"),
        "teams": ("m1104-multi/{m}/sam-mesh.jsonl", "multi-pathfix/{m}/da-delegate.jsonl"),
        "hop": ("m1104-hop/{m}/sam-chain-all.jsonl",
                "hopsession/{m}/da-chain-all.jsonl|hopfix/{m}/da-chain-all.jsonl|hopfix2/{m}/da-chain-all.jsonl"),
        "long": ("m1104-longsession/{m}/sam-all.jsonl", "da734-longsession/{m}/da-stock-all.jsonl"),
        "long-haiku": ("m1104-haiku-long/{m}/sam-all.jsonl", "da734-longsession/{m}/da-stock-all.jsonl"),
        "api": ("m1104-api/{m}/sam-api-all.jsonl", "apisession/{m}/da-stock-all.jsonl"),
        "log": ("logsession/{m}/sam-log-all.jsonl", "da734-logsession/{m}/da-stock-all.jsonl"),
        "upload": ("uploadsession/{m}/sam-all.jsonl", "da734-uploadsession/{m}/da-stock-all.jsonl"),
        "incident": ("overflow/{m}/sam-all.jsonl", "da734-overflow/{m}/da-stock-all.jsonl"),
        "tools": ("manytools/{m}/sam-all-all.jsonl", "manytools/{m}/da-stock-all.jsonl"),
        "tools-skills": ("manytools/{m}/sam-skills-all.jsonl", "manytools/{m}/da-skills-all.jsonl"),
        "dabstep": ("m1104-dabstep/{m}/sam-main1104.jsonl", "da734-dabstep/{m}/da-stock.jsonl"),
        "dabstep-haiku": ("m1104-haiku-pilot/{m}/sam-main1104.jsonl", "da734-dabstep-pilot/{m}/da-stock.jsonl"),
        "triage": ("triage/{m}", "triage/{m}"),
        "feed": {"sam-main": "m1104-feed/{m}", "sam-wf": "m1104-feed/{m}", "sam-main-fresh": "m1104-feed-fresh/{m}",
                 "sam-wf-jev": "feed/{m}", "lg-pipeline": "feed/{m}", "da-stock": "feed/{m}",
                 "da-stock-fresh": "feed/{m}"},
    },
    "reproduced": {
        "tables": ("repro-tables/{m}/sam-2588.jsonl", "repro-tables/{m}/da-stock.jsonl"),
        "teams": ("repro-multi/{m}/sam-mesh.jsonl", "repro-multi/{m}/da-delegate.jsonl"),
        "hop": ("repro-hop/{m}/sam-chain-all.jsonl", "repro-hop/{m}/da-chain-all.jsonl"),
        "long": ("repro-longsession/{m}/sam-all.jsonl", "repro-longsession/{m}/da-stock-all.jsonl"),
        "long-haiku": ("repro-longsession/{m}/sam-all.jsonl", "repro-longsession/{m}/da-stock-all.jsonl"),
        "api": ("repro-api/{m}/sam-api-all.jsonl", "repro-api/{m}/da-stock-all.jsonl"),
        "log": ("repro-logsession/{m}/sam-log-all.jsonl", "repro-logsession/{m}/da-stock-all.jsonl"),
        "upload": ("rerunB-uploads/{m}/sam-all.jsonl", "rerunB-uploads/{m}/da-stock-all.jsonl"),
        "incident": ("repro-overflow/{m}/sam-all.jsonl", "repro-overflow/{m}/da-stock-all.jsonl"),
        "tools": ("repro-manytools/{m}/sam-all-all.jsonl", "repro-manytools/{m}/da-stock-all.jsonl"),
        "tools-skills": ("repro-manytools/{m}/sam-skills-all.jsonl", "repro-manytools/{m}/da-skills-all.jsonl"),
        "dabstep": ("repro-dabstep/{m}/sam-2588.jsonl", "repro-dabstep/{m}/da-stock.jsonl"),
        "dabstep-haiku": ("repro-dabstep-pilot/{m}/sam-2588.jsonl", "repro-dabstep-pilot/{m}/da-stock.jsonl"),
        "triage": ("repro-triage/{m}", "repro-triage/{m}"),
        "feed": {arm: "repro-feed/{m}" for arm in
                 ("sam-main", "sam-wf", "sam-main-fresh", "sam-wf-jev", "lg-pipeline", "da-stock", "da-stock-fresh")},
    },
}
DATASET = {"tables": "deliverables", "dabstep": "dabstep", "dabstep-haiku": "dabstep"}


def records(path: pathlib.Path, dataset=None) -> list[dict]:
    rs = [json.loads(x) for x in path.open() if x.strip()]
    rs = [r for r in rs if r.get("repeat", 0) >= 0]
    return [r for r in rs if r.get("dataset") == dataset] if dataset else rs


def tap_calls(record_path: pathlib.Path, rs: list[dict], model: str) -> list[CallUsage]:
    """The proxy log's calls for this record file's arm (tap-<arm>.jsonl beside it)."""
    arm = rs[0]["arm"]
    for name in (f"tap-{arm}.jsonl", f"window-{arm}.jsonl"):
        p = record_path.parent / name
        if p.is_file():
            out = []
            for line in p.open():
                u = json.loads(line).get("usage") or {}
                if "input_tokens" in u:
                    out.append(CallUsage(u["input_tokens"], u.get("cache_read_input_tokens", 0),
                                         u.get("cache_creation_input_tokens", 0), u["output_tokens"]))
            return out
    return []


def passed(r):
    g = r.get("grade")
    return bool(g.get("pass")) if isinstance(g, dict) else bool(g)


def turns_right(rs):
    return sum(r["grade"].get("turnsPassed", 0) for r in rs), sum(len(r["grade"].get("turns", [])) for r in rs)


def cost(rs):
    return [r["usage"]["costUsd"] for r in rs]


def per_task(rs, key=lambda r: r["usage"]["costUsd"]):
    acc = {}
    for r in rs:
        acc.setdefault(r["taskId"], []).append(key(r))
    return {t: st.mean(v) for t, v in acc.items()}


def boot_ci(a, b, iters=5000):
    common = sorted(set(a) & set(b))
    rng = random.Random(0)
    ratios = sorted(sum(a[t] for t in s) / sum(b[t] for t in s)
                    for s in ([rng.choice(common) for _ in common] for _ in range(iters)))
    return ratios[int(0.025 * iters)], ratios[int(0.975 * iters) - 1]

UPLOAD_FALLBACK = {"rerunB-uploads/": "repro-uploadsession/"}


class Fig:
    def __init__(self, base: pathlib.Path, spec: dict):
        self.base, self.spec = base, spec

    def path(self, rel):
        """The record file under base; a run of reproduce_cost.sh has no follow-up reruns, so
        uploads fall back to its own three-session set."""
        p = self.base / rel
        for missing, own in UPLOAD_FALLBACK.items():
            if not p.exists() and rel.startswith(missing):
                return self.base / (own + rel[len(missing):])
        return p

    def pair(self, fam, model):
        """Each side may pool several record files, joined with '|'; the first names the proxy log."""
        ds = DATASET.get(fam)
        out = []
        for spec in self.spec[fam]:
            paths = [self.path(p.format(m=model)) for p in spec.split("|")]
            out += [paths[0], [r for p in paths for r in records(p, ds)]]
        return tuple(out)


def k(n):
    return f"{n / 1000:.0f}k"


def section(title):
    print(f"\n== {title}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=list(SETS), required=True)
    ap.add_argument("--base", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parent.parent / "results")
    a = ap.parse_args()
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
    f = Fig(a.base, SETS[a.set])

    section("Tables, 28 tasks x 3, Sonnet")
    am_p, am, da_p, da = f.pair("tables", S)
    print(f"  runs right AM {sum(map(passed, am))} of {len(am)}, DA {sum(map(passed, da))} of {len(da)}")
    print(f"  total cost AM ${sum(cost(am)):.2f}, DA ${sum(cost(da)):.2f}, ratio {sum(cost(am)) / sum(cost(da)):.2f}x  "
          f"95% CI {'%.2f-%.2f' % boot_ci(per_task(am), per_task(da))}")
    print(f"  output tokens AM {k(sum(r['usage']['output'] for r in am))}, DA {k(sum(r['usage']['output'] for r in da))}")
    big = lambda rs: [r["usage"]["output"] for r in rs if r["taskId"].endswith("-reply-1000")]  # noqa: E731
    print(f"  1,000-row reply output, median of {len(big(am))}: AM {st.median(big(am)):,.0f}, DA {st.median(big(da)):,.0f}")
    print(f"  median seconds AM {st.median(r['seconds'] for r in am):.1f}, DA {st.median(r['seconds'] for r in da):.1f} (not side by side)")
    cold = {}
    for side, p, rs in (("AM", am_p, am), ("DA", da_p, da)):
        calls = tap_calls(p, rs, S)
        fixed = min(c.cache_read + c.cache_write for c in calls if c.cache_read + c.cache_write > 0)
        extra = fixed * (2.50 - 0.10) / 1e6
        cold[side] = sum(cost(rs)) + extra * len(rs)
        print(f"  {side} fixed cached prefix ~{fixed:,} tokens (smallest cached prefix on the proxy)")
    print(f"  cold first call every task: ratio {cold['AM'] / cold['DA']:.2f}x")

    section("Teams: orchestrator + data specialist, 10 tasks x 3, Sonnet")
    am_p, am, da_p, da = f.pair("teams", S)
    print(f"  tasks right AM {sum(map(passed, am))}/{len(am)}, DA {sum(map(passed, da))}/{len(da)}")
    print(f"  total cost AM ${sum(cost(am)):.2f}, DA ${sum(cost(da)):.2f}, ratio {sum(cost(am)) / sum(cost(da)):.2f}x")
    print(f"  output AM {k(sum(r['usage']['output'] for r in am))}, DA {k(sum(r['usage']['output'] for r in da))}")
    print(f"  median seconds AM {st.median(r['seconds'] for r in am):.0f}, DA {st.median(r['seconds'] for r in da):.0f}")
    am_p, am, da_p, da = f.pair("hop", S)
    print(f"  two-level delegation: median session AM ${st.median(cost(am)):.3f}, DA ${st.median(cost(da)):.3f}, "
          f"ratio {st.median(cost(am)) / st.median(cost(da)):.2f}x (mean {st.mean(cost(am)) / st.mean(cost(da)):.2f}x); "
          f"right AM {sum(map(passed, am))}/{len(am)}, DA {sum(map(passed, da))}/{len(da)}")

    section("40-turn sessions, Sonnet")
    am_p, am, da_p, da = f.pair("long", S)
    ta, td = turns_right(am), turns_right(da)
    print(f"  both table sizes: turns right AM {ta[0]}/{ta[1]}, DA {td[0]}/{td[1]}")
    for size in ("std", "wide"):
        a_, d_ = [r for r in am if size in r["taskId"]], [r for r in da if size in r["taskId"]]
        pa, pd = max(r["usage"]["peakPrompt"] for r in a_), max(r["usage"]["peakPrompt"] for r in d_)
        print(f"  {size}: turns right AM {turns_right(a_)}, DA {turns_right(d_)}; per session AM ${st.mean(cost(a_)):.2f}, "
              f"DA ${st.mean(cost(d_)):.2f}, ratio {st.mean(cost(a_)) / st.mean(cost(d_)):.2f}x; largest prompt AM {k(pa)}, "
              f"DA {k(pd)} (1/{pd / pa:.1f}); median seconds AM {st.median(r['seconds'] for r in a_):.0f}, "
              f"DA {st.median(r['seconds'] for r in d_):.0f} (not side by side)")

    section("40-turn sessions, Haiku")
    am_p, am, da_p, da = f.pair("long-haiku", H)
    for side, p, rs in (("AM", am_p, am), ("DA", da_p, da)):
        calls = tap_calls(p, rs, H)
        over = sum(c.prompt > HAIKU_TIER_THRESHOLD for c in calls)
        print(f"  {side}: calls {len(calls)}, over 100k {over}; per session ${st.mean(cost(rs)):.3f}; turns right {turns_right(rs)}")
    print(f"  DA / AM {st.mean(cost(da)) / st.mean(cost(am)):.1f}x")

    section("Large results")
    peaks = {"AM": [], "DA": []}
    for fam in ("api", "log", "upload", "incident"):
        for model in (S, H):
            try:
                am_p, am, da_p, da = f.pair(fam, model)
            except FileNotFoundError:
                continue
            tag = "Sonnet" if model == S else "Haiku"
            pa, pd = max(r["usage"]["peakPrompt"] for r in am), max(r["usage"]["peakPrompt"] for r in da)
            line = (f"  {fam:8} {tag:6}: n {len(am)}/{len(da)}; turns right AM {turns_right(am)}, DA {turns_right(da)}; "
                    f"per session AM ${st.mean(cost(am)):.2f}, DA ${st.mean(cost(da)):.2f}, ratio "
                    f"{st.mean(cost(am)) / st.mean(cost(da)):.3f}x; largest prompt AM {k(pa)}, DA {k(pd)}")
            if model == H:
                calls = tap_calls(da_p, da, H)
                line += f"; DA calls over 100k {sum(c.prompt > HAIKU_TIER_THRESHOLD for c in calls)}/{len(calls)}"
                calls = tap_calls(am_p, am, H)
                line += f", AM {sum(c.prompt > HAIKU_TIER_THRESHOLD for c in calls)}/{len(calls)}"
            else:
                peaks["AM"].append(pa)
                peaks["DA"].append(pd)
            print(line)
    print(f"  Sonnet largest prompts: AM {k(min(peaks['AM']))}-{k(max(peaks['AM']))}, DA {k(min(peaks['DA']))}-{k(max(peaks['DA']))}")

    section("Hourly event monitor, cost per day")
    for model in (S, H):
        summ = {}
        for arm, d in f.spec["feed"].items():
            p = f.base / d.format(m=model)
            if (p / f"{arm}.jsonl").is_file():
                summ[arm] = feedmod.summarize(p).get(arm)
        tag = "Sonnet" if model == S else "Haiku"
        for arm, s in summ.items():
            if s:
                print(f"  {tag:6} {arm:15} ${s['costPerDay']:.4f}/day  recall {s['recall']}  precision {s['precision']}  days {s['days']}")
        if "sam-main-fresh" in summ and "da-stock-fresh" in summ:
            print(f"  {tag}: fresh AM/DA {summ['sam-main-fresh']['costPerDay'] / summ['da-stock-fresh']['costPerDay']:.2f}x; "
                  f"one session AM/DA {summ['sam-main']['costPerDay'] / summ['da-stock']['costPerDay']:.2f}x")
        if model == S:
            print(f"  LangGraph / decision node {summ['lg-pipeline']['costPerDay'] / summ['sam-wf-jev']['costPerDay']:.1f}x; "
                  f"agent / workflow {summ['sam-main-fresh']['costPerDay'] / summ['sam-wf']['costPerDay']:.0f}x")

    section("Ticket routing, 121 tickets, Sonnet")
    d = f.base / f.spec["triage"][0].format(m=S)
    da = records(d / "da-stock.jsonl")
    da_cost = sum(cost(da))
    print(f"  DA: accuracy {sum(map(passed, da)) / len(da):.1%}, ${da_cost:.4f}")
    for arm in ("sam-decision", "sam-decision-escalate", "sam-lean"):
        rs = records(d / f"{arm}.jsonl")
        if arm == "sam-lean":
            c, alone = sum(cost(rs)), 0
        else:
            calls = tap_calls(d / f"{arm}.jsonl", rs, S)
            c = sum(call_cost(S, x) for x in calls) + len(rs) * JEV_PER_DECISION
            alone = len(rs) - len(calls) if arm.endswith("escalate") else len(rs)
        print(f"  {arm}: accuracy {sum(map(passed, rs)) / len(rs):.1%}, ${c:.4f}, AM/DA {c / da_cost:.2f}x, "
              f"handled by the decision node alone {alone}/{len(rs)} ({alone / len(rs):.0%})")

    section("80 tools, 25 short tasks")
    for model in (S, H):
        am_p, am, da_p, da = f.pair("tools", model)
        sk_p, sk, dsk_p, dsk = f.pair("tools-skills", model)
        tag = "Sonnet" if model == S else "Haiku"
        fa = min(c.prompt for c in tap_calls(am_p, am, model))
        fd = min(c.prompt for c in tap_calls(da_p, da, model))
        print(f"  {tag}: AM/DA {st.mean(cost(am)) / st.mean(cost(da)):.2f}x, right AM {sum(map(passed, am))}/{len(am)} "
              f"DA {sum(map(passed, da))}/{len(da)}; first prompt AM {fa:,} DA {fd:,}; skills on both "
              f"{st.mean(cost(sk)) / st.mean(cost(dsk)):.2f}x; AM skills / AM all 80 {st.mean(cost(sk)) / st.mean(cost(am)):.1f}x")

    section("DABstep, 100 hard")
    for fam, model in (("dabstep", S), ("dabstep-haiku", H)):
        am_p, am, da_p, da = f.pair(fam, model)
        by_rep = {}
        for r in da:
            by_rep.setdefault(r["repeat"], []).append(passed(r))
        scores = sorted(sum(v) / len(v) for v in by_rep.values())
        lo, hi = boot_ci(per_task(am), per_task(da))
        print(f"  {model}: AM score {sum(map(passed, am)) / len(am):.2f} (n {len(am)}), DA per pass "
              f"{', '.join(f'{s:.2f}' for s in scores)}; ratio {st.mean(cost(am)) / st.mean(cost(da)):.2f}x CI {lo:.2f}-{hi:.2f}; "
              f"$/question AM {st.mean(cost(am)):.3f} DA {st.mean(cost(da)):.3f}, medians {st.median(cost(am)):.3f} / {st.median(cost(da)):.3f}")


if __name__ == "__main__":
    main()
