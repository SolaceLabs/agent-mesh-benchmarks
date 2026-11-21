import json
import pathlib

import pandas as pd

from datasets_registry import load_specs
from longsession import grade as lg

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _table_md(frame: pd.DataFrame) -> str:
    head = "| " + " | ".join(frame.columns) + " |\n|" + "---|" * len(frame.columns) + "\n"
    return head + "\n".join("| " + " | ".join(str(v) for v in r) + " |" for r in frame.itertuples(index=False))


def test_tasks_have_one_spec_per_turn_and_back_references_reach_far():
    for line in (ROOT / "data" / "longsession" / "tasks.jsonl").read_text().splitlines():
        t = json.loads(line)
        assert len(t["turns"]) == len(t["turnSpecs"]) == 40
        for s in t["turnSpecs"]:
            if s["type"] in ("recall", "crossref"):
                assert s["distance"] >= 8


def test_truth_table_passes_and_a_wrong_value_fails(tmp_path):
    truth = pd.DataFrame({"customer_id": ["CUST-00001", "CUST-00002"], "orders": [3, 2],
                          "revenue": [100.0, 50.5]})
    path = tmp_path / "t.csv"
    truth.to_csv(path, index=False)
    spec = {"type": "table", "truth": str(path), "key": "customer_id"}
    assert lg.grade_turn(spec, _table_md(truth), {})["pass"]
    wrong = truth.assign(revenue=[100.0, 51.5])
    assert not lg.grade_turn(spec, _table_md(wrong), {})["pass"]


def test_file_turn_reads_the_named_file(tmp_path):
    truth = pd.DataFrame({"customer_id": ["CUST-00001"], "orders": [3], "revenue": [100.0]})
    path = tmp_path / "t.csv"
    truth.to_csv(path, index=False)
    spec = {"type": "file", "truth": str(path), "key": "customer_id", "file": "top1.csv"}
    assert lg.grade_turn(spec, "saved", {"/out/top1.csv": truth.to_csv(index=False)})["pass"]
    assert not lg.grade_turn(spec, "saved", {})["pass"]


def test_scalar_needs_the_number_within_tolerance():
    spec = {"type": "recall", "expected": 12345.67, "tol": 0.01}
    assert lg.grade_turn(spec, "It showed $12,345.67 for that customer.", {})["pass"]
    assert lg.grade_turn(spec, "It showed 12,345.68.", {})["pass"]
    assert not lg.grade_turn(spec, "It showed 12,345.69.", {})["pass"]
    count = {"type": "scalar", "expected": 412, "tol": 0.0}
    assert lg.grade_turn(count, "There were 412 orders.", {})["pass"]
    assert not lg.grade_turn(count, "There were 413 orders.", {})["pass"]


def test_null_session_scores_zero():
    for spec in load_specs("longsession", "all", "sam"):
        result = lg.grade(spec, [{"text": ""}] * len(spec["turns"]), {})
        assert result["turnsPassed"] == 0


def test_first_n_set_truncates_turns_and_specs():
    for spec in load_specs("longsession", "first6", "da"):
        assert len(spec["turns"]) == len(spec["turnSpecs"]) == 6
        assert "{DATA_DIR}" in spec["turns"][0]
