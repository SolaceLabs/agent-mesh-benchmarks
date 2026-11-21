import json
import subprocess
import sys

from analysis.compare import bootstrap_cost_ratio, sign_test


def _rec(arm, task, passed, cost, output=100):
    return {"arm": arm, "model": "claude-sonnet-5-5", "dataset": "deliverables", "taskId": task, "repeat": 0,
            "status": "ok", "seconds": 10.0, "toolCalls": 3, "observedModel": ["claude-sonnet-5-5"],
            "grade": {"pass": passed, "rowF1": 1.0 if passed else 0.5},
            "usage": {"costUsd": cost, "uncachedInput": 10, "cacheRead": 100, "cacheWrite": 20, "output": output,
                      "llmCalls": 4, "peakPrompt": 5000}}


def test_sign_test_counts_and_p():
    a = {f"t{i}": 1.0 for i in range(10)}
    b = {f"t{i}": 0.0 for i in range(10)}
    r = sign_test(a, b)
    assert (r["aBetter"], r["bBetter"], r["ties"]) == (10, 0, 0)
    assert r["p"] < 0.01
    assert sign_test(a, a)["p"] == 1.0


def test_cost_ratio_point_estimate():
    a = {"x": 1.0, "y": 1.0}
    b = {"x": 2.0, "y": 2.0}
    r = bootstrap_cost_ratio(a, b)
    assert r["ratio"] == 0.5 and r["ci95"] == [0.5, 0.5]


def test_cli_end_to_end(tmp_path):
    sam, da = tmp_path / "sam.jsonl", tmp_path / "da.jsonl"
    sam.write_text("\n".join(json.dumps(_rec("sam-newmain", f"deliv-orders-reply-{k}", True, 0.01, 150))
                             for k in (25, 100)))
    da.write_text("\n".join(json.dumps(_rec("da-stock", f"deliv-orders-reply-{k}", k == 25, 0.02, 3000))
                            for k in (25, 100)))
    out = subprocess.run([sys.executable, "-m", "analysis.compare", str(sam), str(da)],
                         capture_output=True, text=True, check=True).stdout
    report = json.loads(out)
    h2h = report["headToHead"]["deliverables|claude-sonnet-5-5|sam-newmain vs da-stock"]
    assert h2h["accuracy"]["aBetter"] == 1 and h2h["costRatio"]["ratio"] == 0.5
    assert report["deliverablesBySize"]["claude-sonnet-5-5|da-stock"]["reply-100"]["pass"] == 0
