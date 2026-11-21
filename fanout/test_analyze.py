"""Offline checks for fanout.analyze on synthetic records with known ratios (no SAM, no network).

  python -m fanout.test_analyze
"""

import contextlib
import io
import json
import math
import pathlib
import tempfile

from common import pricing
from fanout import analyze

INSTANCES = range(1, 7)
LOG_SPREAD = [0.10, -0.10, 0.20, -0.20, 0.05, -0.05]
SPREAD_BIG = [0.9, -0.9, 0.6, -0.6, 0.3, -0.3]
BASE_SECONDS, BASE_COST = 20.0, 0.10
TRUE_TIME_RATIO, TRUE_COST_RATIO, K8_FACTOR = 2.0, 0.5, 3.0


def record(arm: str, regime: str, k: int, inst: int, cost: float, seconds: float, *, rerun: bool = False, repeat: int = 0,
           peers: int = 0, passed: bool = True, files: dict | None = None, non200: dict | None = None, tap_calls: int = 5,
           peak: int = 5000, output: int | None = None, extra_calls: list[dict] | None = None) -> dict:
    task_id = f"fan-{regime}-k{k}-i{inst}"
    calls = [{"model": "anthropic/claude-sonnet-5-5", "prompt": 1000, "output": 100, "costUsd": cost * 0.4, "agent_name": "Orch", "task_id": "t0"}]
    calls += [{"model": "anthropic/claude-haiku-5-5", "prompt": 2000 + 10 * i, "output": 200, "costUsd": cost * 0.6 / max(peers, 1),
               "agent_name": "Investigator", "task_id": f"p{i}"} for i in range(peers)]
    calls += extra_calls or []
    return {"arm": arm, "model": "claude-sonnet-5-5", "taskId": task_id, "regime": regime, "k": k, "instance": inst, "repeat": repeat,
            "status": "ok", "rerun": rerun, "turnSeconds": seconds, "turns": [{"text": "A1: 30\nS: 3"}],
            "usage": {"llmCalls": len(calls), "output": 100 + 200 * peers if output is None else output, "peakPrompt": peak, "cacheRead": 4000, "cacheWrite": 1000,
                      "costUsd": cost, "byModel": {"claude-sonnet-5-5": {"llmCalls": 1, "costUsd": cost * 0.4},
                                                   "claude-haiku-5-5": {"llmCalls": peers, "costUsd": cost * 0.6}}},
            "calls": calls, "toolCallsByName": {}, "patternCalls": {"peer": peers, "subTask": 0}, "files": files or {},
            "tap": {"calls": tap_calls, "non200": non200 or {}, "providerSecondsMaxOverlapEstimate": seconds * 0.75,
                    "byModel": {"claude-sonnet-5-5": {"calls": 1, "output": 100}, "claude-haiku-5-5": {"calls": peers, "output": 200 * peers}}},
            "grade": {"pass": passed, "itemsPassed": k if passed else k - 1, "items": k, "synthPass": True, "notesPassed": None, "noteWords": None,
                      "detail": [{"n": 1, "type": "count_5xx", "pass": passed, "answer": "30", "notePass": None, "noteAnswer": None}]}}


def base_values(k: int, inst: int) -> tuple[float, float]:
    factor = K8_FACTOR / 2 if k == 8 else 1.0
    return BASE_COST * (1 + inst / 10) * factor, BASE_SECONDS * (1 + inst / 10) * factor


def synthetic_run(cells=((4,), (8,)), spreads=LOG_SPREAD) -> dict[str, list[dict]]:
    """single (baseline); fast_ratio = 2x time, 0.5x cost, k8 3x slower than k4 on top; coin = cost ratio spans 1.0, time 0.5x."""
    out: dict = {"single": [], "arm-a": [], "arm-b": []}
    for (k,) in cells:
        for inst, d in zip(INSTANCES, spreads):
            cost, secs = base_values(k, inst)
            out["single"].append(record("single", "lookup", k, inst, cost, secs))
            scale_t = K8_FACTOR if k == 8 else 1.0
            out["arm-a"].append(record("arm-a", "lookup", k, inst, cost * TRUE_COST_RATIO * math.exp(d), secs * TRUE_TIME_RATIO * scale_t * math.exp(-d),
                                       peers=k))
            out["arm-b"].append(record("arm-b", "lookup", k, inst, cost * math.exp(SPREAD_BIG[inst - 1]), secs * 0.5 * math.exp(d)))
    return out


def write_dir(root: pathlib.Path, records: dict[str, list[dict]], extra: dict[str, list[dict]] | None = None) -> pathlib.Path:
    root.mkdir(parents=True, exist_ok=True)
    for arm, recs in records.items():
        (root / f"{arm}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
    for name, recs in (extra or {}).items():
        (root / name).write_text("".join(json.dumps(r) + "\n" for r in recs))
    return root


def tmp() -> pathlib.Path:
    return pathlib.Path(tempfile.mkdtemp(prefix="fanout-analyze-test-"))


def test_paired_geometric_means_and_interval() -> None:
    report = analyze.analyze(write_dir(tmp(), synthetic_run()))
    for cell in ("lookup k4", "lookup k8"):
        row = report["paired"]["cells"][cell]["arm-a"]
        time_truth = TRUE_TIME_RATIO * (K8_FACTOR if cell.endswith("k8") else 1.0)
        for metric, truth in (("time", time_truth), ("cost", TRUE_COST_RATIO)):
            s = row[metric]
            assert s["n"] == 6, s
            assert abs(s["gm"] - truth) < 1e-9, (cell, metric, s["gm"])
            assert s["ci"][0] <= truth <= s["ci"][1], (cell, metric, s["ci"])
        assert row["time"]["verdict"] == analyze.HIGHER and row["cost"]["verdict"] == analyze.LOWER
        assert row["time"]["below1"] == 0 and row["cost"]["below1"] == 6
        assert row["time"]["min"] < time_truth < row["time"]["max"]
    print("ok paired: geometric means equal the constructed ratios, intervals contain them, verdicts follow the interval")


def test_bootstrap_deterministic() -> None:
    logs = [math.log(r) for r in (1.1, 0.8, 1.9, 1.2, 0.7, 1.4)]
    assert analyze.bootstrap_interval(logs) == analyze.bootstrap_interval(list(logs))
    root = write_dir(tmp(), synthetic_run())
    first = json.dumps(analyze.analyze(root), sort_keys=True, default=str)
    assert first == json.dumps(analyze.analyze(root), sort_keys=True, default=str)
    lo, hi = analyze.bootstrap_interval([math.log(2.0)] * 6)
    assert abs(math.exp(lo) - 2.0) < 1e-12 and abs(math.exp(hi) - 2.0) < 1e-12
    print("ok bootstrap: identical output on repeated runs, degenerate sample gives a point interval")


def test_reruns_excluded_from_timing_only() -> None:
    records = synthetic_run(cells=((4,),))
    victim = records["arm-a"][0]
    victim["rerun"], victim["turnSeconds"] = True, 9999.0
    report = analyze.analyze(write_dir(tmp(), records))
    s = report["paired"]["cells"]["lookup k4"]["arm-a"]
    assert s["time"]["n"] == 5 and s["cost"]["n"] == 6, (s["time"]["n"], s["cost"]["n"])
    ratios = [r["turnSeconds"] / b["turnSeconds"] for r, b in zip(records["arm-a"][1:], records["single"][1:])]
    expected = math.exp(sum(math.log(r) for r in ratios) / 5)
    assert abs(s["time"]["gm"] - expected) < 1e-9
    assert abs(s["cost"]["gm"] - TRUE_COST_RATIO) < 1e-9
    stats = report["cells"]["lookup k4"]["arm-a"]
    assert stats["turnSeconds"]["n"] == 5 and stats["turnSeconds"]["max"] < 9999 and stats["costUsd"]["n"] == 6
    assert stats["rerunsExcludedFromTiming"] == 1 and report["health"]["arms"]["arm-a"]["reruns"] == 1
    assert stats["accuracy"]["tasks"] == 6
    assert "Total rerun records excluded from timing statistics: 1." in analyze.render(report)
    print("ok reruns: dropped from timing pairs and cell timing, kept for cost and accuracy, counted in the report")


def test_scaling() -> None:
    report = analyze.analyze(write_dir(tmp(), synthetic_run()))
    a = report["scaling"]["rows"]["arm-a|lookup|k8/k4"]
    base = report["scaling"]["rows"]["single|lookup|k8/k4"]
    assert abs(base["time"]["gm"] - K8_FACTOR / 2) < 1e-9 and abs(base["cost"]["gm"] - K8_FACTOR / 2) < 1e-9
    expected_a = K8_FACTOR * K8_FACTOR / 2
    assert abs(a["time"]["gm"] - expected_a) < 1e-9 and a["time"]["n"] == 6
    assert a["time"]["ci"][0] - 1e-9 <= expected_a <= a["time"]["ci"][1] + 1e-9
    assert abs(a["cost"]["gm"] - K8_FACTOR / 2) < 1e-9
    print("ok scaling: k8/k4 paired per instance, geometric mean equals the constructed factor")


def test_missing_data_does_not_crash() -> None:
    records = synthetic_run()
    records["arm-a"] = [r for r in records["arm-a"] if r["k"] == 4]
    records["arm-b"] = records["arm-b"][:3]
    report = analyze.analyze(write_dir(tmp(), records))
    assert "arm-a|lookup" not in report["scaling"]["rows"]
    three = report["paired"]["cells"]["lookup k4"]["arm-b"]
    assert three["time"]["n"] == 3 and three["time"]["ci"] is None and three["time"]["verdict"] == analyze.SMALL_N
    assert "lookup k8" in report["paired"]["cells"] and "arm-a" not in report["paired"]["cells"]["lookup k8"]
    analyze.render(report)

    no_base = {arm: recs for arm, recs in synthetic_run().items() if arm != "single"}
    report = analyze.analyze(write_dir(tmp(), no_base))
    assert report["paired"]["cells"] == {} and report["paired"]["baselineMissingCells"]
    assert "Baseline has no records in" in analyze.render(report)

    empty = analyze.analyze(tmp())
    text = analyze.render(empty)
    assert "## What can be claimed" in text and empty["cells"] == {}

    only_warmup = write_dir(tmp(), {}, {"single.warmup.jsonl": [record("single", "lookup", 4, 1, 0.1, 5.0)]})
    assert analyze.analyze(only_warmup)["health"]["spend"]["usd"] == 0.1

    torn = write_dir(tmp(), {"single": synthetic_run()["single"]})
    with (torn / "single.jsonl").open("a") as f:
        f.write('{"arm": "single", "taskId": "fan-lo')
    assert analyze.analyze(torn)["cells"]["lookup k4"]["single"]["attempts"] == 6
    with contextlib.redirect_stderr(io.StringIO()):
        assert analyze.main([str(tmp() / "nope")]) == 1
    print("ok partial: missing arms, cells, baseline, empty dir, warm-up only and a torn last line all render")


def test_interval_spanning_one_is_flagged() -> None:
    root = write_dir(tmp(), synthetic_run())
    report = analyze.analyze(root)
    cost_b = report["paired"]["cells"]["lookup k4"]["arm-b"]["cost"]
    assert cost_b["ci"][0] < 1.0 < cost_b["ci"][1] and cost_b["verdict"] == analyze.NOT_DISTINGUISHABLE
    assert report["paired"]["cells"]["lookup k4"]["arm-b"]["time"]["verdict"] == analyze.LOWER
    text = analyze.render(report)
    assert any("arm-b" in line and analyze.NOT_DISTINGUISHABLE in line for line in text.splitlines())
    claims = report["claims"]
    assert claims["verdictCounts"][f"cost|{analyze.NOT_DISTINGUISHABLE}"] == 2
    assert not any(c["scope"].startswith("arm-b") and c["metric"] == "cost" for c in claims["distinguishable"])
    assert any(c["scope"].startswith("arm-a") and c["metric"] == "wall-clock" for c in claims["distinguishable"])
    print("ok flag: an interval that includes 1.0 is 'not distinguishable' in table, claims count and claim list")


def test_mixed_model_shares() -> None:
    recs = {"single": synthetic_run(cells=((4,),))["single"],
            "peers-mixed": [record("peers-mixed", "lookup", 4, i, 0.1, 9.0, peers=4) for i in INSTANCES]}
    mixed = analyze.analyze(write_dir(tmp(), recs))["mixed"]["cells"]["lookup k4"]
    assert mixed["n"] == 6 and mixed["recordCalls"] == {"sonnet": 6, "haiku": 24}
    assert abs(mixed["recordCostShare"]["haiku"] - 0.6) < 1e-9 and abs(mixed["tapCallShare"]["haiku"] - 0.8) < 1e-9
    assert mixed["agentCallsByFamily"]["Investigator"] == {"haiku": 24} and mixed["agentCallsByFamily"]["Orch"] == {"sonnet": 6}
    print("ok mixed: call and cost share by model from records and from the tap, agent by model")


def time_single(k: int) -> float:
    return 10.0 + 2.0 * k


def time_ref(k: int) -> float:
    return 30.0 + 0.5 * k


def cost_single(k: int) -> float:
    return 0.02 + 0.01 * k


def cost_ref(k: int) -> float:
    return 0.10 + 0.005 * k


def three_k_run() -> dict[str, list[dict]]:
    """notes at k4, k8 (6 instances) and k16 (3 instances); lookup at k4, k8; exact lines, identical across instances."""
    out: dict = {"single": [], "peers-ref": []}
    layout = [("notes", 4, 6), ("notes", 8, 6), ("notes", 16, 3), ("lookup", 4, 6), ("lookup", 8, 6)]
    for regime, k, n in layout:
        for inst in range(1, n + 1):
            out["single"].append(record("single", regime, k, inst, cost_single(k), time_single(k), output=100 * k))
            out["peers-ref"].append(record("peers-ref", regime, k, inst, cost_ref(k), time_ref(k), peers=k))
    return out


def test_scaling_three_k_and_by_k() -> None:
    report = analyze.analyze(write_dir(tmp(), three_k_run()))
    rows = report["scaling"]["rows"]
    low, high = rows["single|notes|k8/k4"], rows["single|notes|k16/k8"]
    assert low["time"]["n"] == 6 and abs(low["time"]["gm"] - time_single(8) / time_single(4)) < 1e-9
    assert high["time"]["n"] == 3 and high["time"]["verdict"] == analyze.SMALL_N and high["time"]["ci"] is None
    assert all(abs(r - time_single(16) / time_single(8)) < 1e-9 for r in high["time"]["ratios"]) and len(high["time"]["ratios"]) == 3
    assert abs(high["cost"]["gm"] - cost_single(16) / cost_single(8)) < 1e-9
    assert "single|lookup|k16/k8" not in rows and "single|lookup|k8/k4" in rows
    by_k = report["scaling"]["byK"]["peers-ref|notes|k16"]
    assert by_k["n"] == 3 and by_k["time"]["median"] == time_ref(16) and abs(by_k["cost"]["median"] - cost_ref(16)) < 1e-12
    text = analyze.render(report)
    assert "### Time and cost by k" in text and "k16/k8" in text and "n too small: " in text
    print("ok scaling k: every adjacent pair, k16 pairs listed as n too small, time and cost by k")


def test_thresholds_lines_and_crossing() -> None:
    t = analyze.analyze(write_dir(tmp(), three_k_run()))["thresholds"]
    notes = t["fits"]["notes"]
    fit = notes["time"]["single"]
    assert fit["points"] == 3 and not fit["twoPointLine"] and abs(fit["slope"] - 2.0) < 1e-9 and abs(fit["intercept"] - 10.0) < 1e-9
    assert abs(notes["time"]["peers-ref"]["slope"] - 0.5) < 1e-9
    crossing = notes["time"]["crossing"]
    assert abs(crossing["k"] - 20.0 / 1.5) < 1e-9 and crossing["insideObservedRange"]
    assert abs(notes["cost"]["crossing"]["k"] - 16.0) < 1e-9
    two = t["fits"]["lookup"]["time"]
    assert two["single"]["twoPointLine"] and abs(two["single"]["slope"] - 2.0) < 1e-9
    assert abs(two["crossing"]["k"] - 20.0 / 1.5) < 1e-9 and not two["crossing"]["insideObservedRange"]
    single = t["notesSingle"]
    assert abs(single["k4"]["outputPerSecondMedian"]["median"] - 400 / time_single(4)) < 1e-9
    assert single["k16"]["n"] == 3 and single["k8"]["outputMedian"]["median"] == 800
    assert abs(t["notesOutputAtTimeCrossing"] - 100 * 20.0 / 1.5) < 1e-6
    parallel = analyze.line_crossing(analyze.linear_fit([(4, 1), (8, 2)]), analyze.linear_fit([(4, 3), (8, 4)]))
    assert parallel["k"] is None
    text = "\n".join(analyze.render_thresholds(t))
    assert "two-point line" in text and "k = 13.3" in text and "### d." in text
    print("ok thresholds: exact line fits on three k and two k, crossing, parallel lines, notes output rate")


def test_haiku_over_100k_priced_both_ways() -> None:
    usage = pricing.CallUsage(uncached=10, cache_read=100_000, cache_write=20_000, output=1_000)
    long_call = {"model": "anthropic/claude-haiku-5-5", "prompt": usage.prompt, "uncached": 10, "cacheRead": 100_000, "cacheWrite": 20_000,
                 "output": 1_000, "costUsd": pricing.call_cost("claude-haiku-5-5", usage), "agent_name": "Orch", "task_id": "t0"}
    records = {"single-haiku": [record("single-haiku", "notes", k, inst, 0.01, 10.0, peak=20_000 + 10_000 * k,
                                       extra_calls=[long_call] if (k, inst) == (8, 1) else None)
                                for k in (4, 8) for inst in INSTANCES]}
    t = analyze.analyze(write_dir(tmp(), records))["thresholds"]
    row = t["haikuPrompt"]["single-haiku|notes k8"]
    base = (10 * 0.10 + 20_000 * 0.125 + 100_000 * 0.01 + 1_000 * 0.50) / 1e6
    assert row["callsOverThreshold"] == 1 and row["attemptsWithLongCall"] == 1 and row["maxCallPrompt"] == usage.prompt
    assert abs(row["longCallsBilledUsd"] - pricing.call_cost("claude-haiku-5-5", usage)) < 1e-12
    assert abs(row["longCallsAtBaseTierUsd"] - base) < 1e-12 and abs(row["longCallsPriceMultiple"] - 5.0) < 1e-6
    assert t["haikuPrompt"]["single-haiku|notes k4"]["callsOverThreshold"] == 0
    fit = t["haikuPeakFits"]["single-haiku"]["byRegime"]["notes"]
    assert abs(fit["slope"] - 10_000) < 1e-6 and abs(fit["intercept"] - 20_000) < 1e-6 and abs(fit["reaches"]["k"] - 8.0) < 1e-9
    assert row["peakPromptMedian"] == 100_000 and "100,000" in "\n".join(analyze.render_thresholds(t))
    print("ok haiku tier: over-100k call counted, billed at the long tier and recomputed at base (5x), peak prompt line reaches 100,000 at k8")


def test_arm_vs_arm_and_figures() -> None:
    records = {"peers-ref": [], "peers-text": [], "single": [], "peers-mixed": []}
    for inst, d in zip(INSTANCES, LOG_SPREAD):
        records["peers-ref"].append(record("peers-ref", "notes", 4, inst, 0.4, 50.0, peers=4))
        records["peers-text"].append(record("peers-text", "notes", 4, inst, 0.6 * math.exp(d), 150.0 * math.exp(-d), peers=4))
        records["single"].append(record("single", "notes", 4, inst, 0.2, 60.0))
        records["peers-mixed"].append(record("peers-mixed", "notes", 4, inst, 0.1, 55.0, peers=4))
    report = analyze.analyze(write_dir(tmp(), records))
    cell = report["armVsArm"]["cells"]["notes k4"]
    assert set(cell) == {"peers-text vs peers-ref", "peers-mixed vs peers-ref"}
    row = cell["peers-text vs peers-ref"]
    assert abs(row["cost"]["gm"] - 1.5) < 1e-9 and abs(row["time"]["gm"] - 3.0) < 1e-9 and row["cost"]["n"] == 6
    assert row["time"]["ci"][0] <= 3.0 <= row["time"]["ci"][1] and row["cost"]["verdict"] == analyze.HIGHER
    figures = report["figures"]
    assert figures["notesTimeByK"]["peers-ref"]["k4"] == {"n": 6, "median": 50.0, "min": 50.0, "max": 50.0}
    assert set(figures["costRatioVsBaseline"]["notes k4"]) == {"peers-ref", "peers-mixed"}
    assert set(figures["timeRatioVsBaseline"]["notes k4"]) == {"peers-ref", "peers-mixed", "peers-text"}
    assert abs(figures["costRatioVsBaseline"]["notes k4"]["peers-ref"]["gm"] - 2.0) < 1e-9
    assert figures["notesAbsoluteByK"] == {} and figures["chainK4Absolute"] == {}
    text = analyze.render(report)
    assert "## 9. Arm versus arm" in text and "## 10. Thresholds (derived)" in text
    json.dumps(report, default=str)
    print("ok arm vs arm: constructed ratios, absent pairs left out, figures object keys and values")


def test_health_pattern_failures_and_cli() -> None:
    records = synthetic_run(cells=((4,),))
    records["arm-a"][1] = record("arm-a", "lookup", 4, 2, 0.1, 5.0, peers=2, non200={"429": 1}, tap_calls=0, passed=False,
                                 files={"/board.md": "x"})
    records["arm-a"][2]["patternCalls"] = {"peer": 0, "subTask": 0}
    infra = {"arm-a.infra-errors.jsonl": [{**record("arm-a", "lookup", 4, 3, 0.25, 5.0), "status": "error"}],
             "arm-a.warmup.jsonl": [record("arm-a", "lookup", 4, 1, 0.05, 5.0)]}
    root = write_dir(tmp(), records, infra)
    report = analyze.analyze(root)
    h = report["health"]["arms"]["arm-a"]
    assert h["ok"] == 6 and h["infraErrors"] == 1 and h["warmups"] == 1
    assert len(h["non200Records"]) == 1 and len(h["tapZeroCalls"]) == 1
    assert abs(h["spend"]["total"]["usd"] - (sum(r["usage"]["costUsd"] for r in records["arm-a"]) + 0.30)) < 1e-9
    assert abs(report["health"]["spend"]["usd"] - sum(a["spend"]["total"]["usd"] for a in report["health"]["arms"].values())) < 1e-9
    pattern = report["pattern"]["arm-a|lookup k4"]
    assert pattern["peerAtLeast1"] == 5 and pattern["peerDistribution"] == {"0": 1, "2": 1, "4": 4} and pattern["boardMd"] == 1
    assert pattern["peerEqualsK"] == 4 and pattern["peerBelowK"] == 1
    assert report["pattern"]["single|lookup k4"]["didWhatItsNameSays"] == 6
    anatomy = report["anatomy"]["cells"]["arm-a|lookup k4"]["agents"]
    assert anatomy["Investigator"]["loopsPerAttemptMedian"]["median"] == 4 and anatomy["Orch"]["loopsPerAttemptMedian"]["median"] == 1
    assert anatomy["Investigator"]["loopMethods"] == {"task_id": 6}
    failed = [f for f in report["failures"] if f["arm"] == "arm-a"]
    assert len(failed) == 1 and failed[0]["taskId"] == "fan-lookup-k4-i2" and failed[0]["given"] == "30"
    first_item = analyze.load_tasks()["fan-lookup-k4-i2"]["items"][0]
    assert f"number {first_item['expectNumbers'][0][0]:g}" in failed[0]["expected"], failed[0]["expected"]
    out_json, out_md = root / "out.json", root / "out.md"
    with contextlib.redirect_stdout(io.StringIO()):
        assert analyze.main([str(root), "--json", str(out_json), "--md", str(out_md), "--baseline", "single"]) == 0
    assert json.loads(out_json.read_text())["paired"]["baseline"] == "single" and "## 8." in out_md.read_text()
    print("ok health, pattern, cost anatomy, failures list, spend totals, CLI --json/--md")


def main() -> None:
    for test in (test_paired_geometric_means_and_interval, test_bootstrap_deterministic, test_reruns_excluded_from_timing_only,
                 test_scaling, test_missing_data_does_not_crash, test_interval_spanning_one_is_flagged, test_mixed_model_shares, test_scaling_three_k_and_by_k, test_thresholds_lines_and_crossing,
                 test_haiku_over_100k_priced_both_ways, test_arm_vs_arm_and_figures,
                 test_health_pattern_failures_and_cli):
        test()
    print("all analyze tests passed")


if __name__ == "__main__":
    main()
