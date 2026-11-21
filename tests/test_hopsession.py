import pandas as pd

from datasets_registry import grade, load_specs
from hopsession.gen import ROOT, TABLE_AT, build


def truth_reply(spec: dict) -> str:
    if spec["type"] == "table":
        return pd.read_csv(ROOT / spec["truth"]).to_markdown(index=False, floatfmt=".2f")
    words = list(spec.get("expectStrings", [])) + [str(v) for v, _ in spec["expectNumbers"]]
    return " ".join(words)


def test_session_keeps_api_turns_and_places_tables():
    turns = build()
    assert len(turns) == 24
    assert [i for i, t in enumerate(turns) if t["type"] == "table"] == list(TABLE_AT)
    assert sorted(t["k"] for t in turns if t["type"] == "table") == [40, 60, 80, 100]


def test_truth_passes_null_fails_and_one_wrong_row_fails():
    spec = load_specs("hopsession", "all", "sam")[0]
    replies = [{"text": truth_reply(s)} for s in spec["turnSpecs"]]
    assert grade(spec, replies, {})["pass"]
    assert grade(spec, [{"text": ""}] * len(replies), {})["turnsPassed"] == 0

    table = TABLE_AT[0]
    frame = pd.read_csv(ROOT / spec["turnSpecs"][table]["truth"])
    frame.loc[0, "revenue"] += 1
    broken = list(replies)
    broken[table] = {"text": frame.to_markdown(index=False, floatfmt=".2f")}
    result = grade(spec, broken, {})
    assert not result["turns"][table]["pass"] and result["turnsPassed"] == 23


def test_first_n_set_truncates():
    spec = load_specs("hopsession", "first6", "da")[0]
    assert len(spec["turns"]) == len(spec["turnSpecs"]) == 6
