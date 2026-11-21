import json
import pathlib

import pandas as pd
import pytest

from common.answers import final_answer
from common.pricing import CallUsage, call_cost, summarize
from datasets_registry import grade, load_specs
from deliverables.grade import truth_file

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _spec(task_id: str) -> dict:
    return next(s for s in load_specs("deliverables", "all", "da") if s["taskId"] == task_id)


def _markdown(df: pd.DataFrame) -> str:
    return df.to_markdown(index=False, floatfmt=".2f")


@pytest.fixture
def reply_spec():
    return _spec("deliv-orders-reply-100")


def test_truth_as_markdown_passes(reply_spec):
    truth = pd.read_csv(truth_file(reply_spec["truth"][0]))
    g = grade(reply_spec, [{"text": "Here you go:\n\n" + _markdown(truth)}], {})
    assert g["pass"] and g["rowF1"] == 1.0


def test_truth_as_csv_block_passes(reply_spec):
    truth = pd.read_csv(truth_file(reply_spec["truth"][0]))
    g = grade(reply_spec, [{"text": "```csv\n" + truth.to_csv(index=False) + "```"}], {})
    assert g["pass"]


def test_missing_row_fails(reply_spec):
    truth = pd.read_csv(truth_file(reply_spec["truth"][0])).iloc[:-1]
    assert not grade(reply_spec, [{"text": _markdown(truth)}], {})["pass"]


def test_wrong_value_fails(reply_spec):
    truth = pd.read_csv(truth_file(reply_spec["truth"][0]))
    truth.loc[50, "revenue"] += 1
    g = grade(reply_spec, [{"text": _markdown(truth)}], {})
    assert not g["pass"] and g["turns"][0]["rowsCorrect"] == 99


def test_a_half_cent_rounded_the_other_way_passes(reply_spec):
    truth = pd.read_csv(truth_file(reply_spec["truth"][0]))
    truth.loc[50, "revenue"] = round(truth.loc[50, "revenue"] - 0.01, 2)
    assert grade(reply_spec, [{"text": _markdown(truth)}], {})["pass"]


def test_two_cents_off_fails(reply_spec):
    truth = pd.read_csv(truth_file(reply_spec["truth"][0]))
    truth.loc[50, "revenue"] = round(truth.loc[50, "revenue"] - 0.02, 2)
    assert not grade(reply_spec, [{"text": _markdown(truth)}], {})["pass"]


def test_extra_row_fails(reply_spec):
    truth = pd.read_csv(truth_file(reply_spec["truth"][0]))
    extra = pd.concat([truth, pd.DataFrame([{"customer_id": "CUST-99999", "orders": 1, "revenue": 1.0}])])
    assert not grade(reply_spec, [{"text": _markdown(extra)}], {})["pass"]


def test_null_agent_scores_zero_everywhere():
    for spec in load_specs("deliverables", "all", "sam"):
        turns = [{"text": ""} for _ in spec["turns"]]
        assert not grade(spec, turns, {})["pass"], spec["taskId"]


def test_file_mode_reads_the_named_file():
    spec = _spec("deliv-tickets-file-300")
    truth = pd.read_csv(truth_file(spec["truth"][0]))
    files = {"/results/tickets_top300.csv": truth.to_csv(index=False)}
    assert grade(spec, [{"text": "Saved."}], files)["pass"]
    assert not grade(spec, [{"text": _markdown(truth)}], {})["pass"]


def test_session_needs_every_week():
    spec = _spec("deliv-orders-session-100")
    turns = [{"text": _markdown(pd.read_csv(truth_file(p)))} for p in spec["truth"]]
    assert grade(spec, turns, {})["pass"]
    turns[3] = {"text": _markdown(pd.read_csv(truth_file(spec["truth"][2])))}
    g = grade(spec, turns, {})
    assert not g["pass"] and g["turnsPassed"] == 4


def test_dabstep_grades_the_last_final_answer():
    if not (pathlib.Path(__file__).resolve().parent.parent / "data/dabstep/pilot.jsonl").is_file():
        pytest.skip("run dabstep/fetch.py and dabstep/sample.py first")
    spec = load_specs("dabstep", "pilot", "da")[0]
    right = f"I checked.\nFINAL ANSWER: {spec['expected']}"
    assert grade(spec, [{"text": right}], {})["pass"]
    assert not grade(spec, [{"text": "no marker here"}], {})["pass"]
    assert not grade(spec, [{"text": right + "\nFINAL ANSWER: definitely-wrong-xyz"}], {})["pass"]


def test_final_answer_strips_markdown():
    assert final_answer("blah\n**FINAL ANSWER: `NL`**") == "NL"


def test_haiku_long_prompt_tier_applies_per_request():
    small = CallUsage(uncached=1000, cache_read=98_000, cache_write=0, output=100)
    big = CallUsage(uncached=1000, cache_read=100_000, cache_write=0, output=100)
    assert call_cost("claude-haiku-5-5", small) == pytest.approx((1000 * 0.10 + 98_000 * 0.01 + 100 * 0.50) / 1e6)
    assert call_cost("claude-haiku-5-5", big) == pytest.approx((1000 * 0.50 + 100_000 * 0.05 + 100 * 2.50) / 1e6)
    assert summarize("claude-sonnet-5-5", [small, big])["peakPrompt"] == 101_000
