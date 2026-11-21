import json

from datasets_registry import load_specs
from feed import api, grade


def _day():
    return load_specs("feed", "session", "sam")[0]


def _reply(ids):
    return json.dumps({"notifications": [{"event_id": e, "rule": "R1", "message": "x"} for e in ids]})


def test_oracle_scores_perfect():
    day = _day()
    turns = [{"text": _reply(sorted(s["expected"]))} for s in day["turnSpecs"]]
    g = grade.grade(day, turns, {})
    assert g["pass"] and g["recall"] == 1.0 and g["precision"] == 1.0
    assert g["quietCorrect"] == g["quietHeartbeats"] > 0


def test_silent_monitor_misses_everything():
    day = _day()
    g = grade.grade(day, [{"text": _reply([])} for _ in day["turnSpecs"]], {})
    assert g["hits"] == 0 and g["misses"] == g["expected"] > 0 and g["recall"] == 0.0
    assert g["quietCorrect"] == g["quietHeartbeats"]


def test_duplicates_and_out_of_window_ids_count_against():
    day = _day()
    specs = day["turnSpecs"]
    first = sorted(specs[0]["expected"])
    turns = [{"text": _reply(first)}, {"text": _reply(first + sorted(specs[1]["expected"]))}]
    g = grade.grade_turns(specs[:2], turns)
    assert g["duplicates"] == len(first) and g["falseAlarms"] == 0
    g = grade.grade_turns(specs[1:2], [{"text": _reply(first)}])
    assert g["falseAlarms"] == len(first) and g["hits"] == 0


def test_workflow_reply_shape_is_read():
    day = _day()
    spec = next(s for s in day["turnSpecs"] if len(s["expected"]) >= 2)
    ids = sorted(spec["expected"])
    text = 'Workflow "FeedMonitor" completed successfully.\n' + json.dumps(
        {"notifications": [{"event_id": ids[0], "rule": "R1"}], "escalations": ids[1:]})
    assert grade.reported_ids(text) == (ids, True)


def test_decision_map_reply_pairs_complaints_with_answers():
    text = 'Workflow "FeedMonitorJev" completed successfully.\n' + json.dumps({
        "notifications": [{"event_id": "EV000001", "rule": "R1"}],
        "complaints": [{"event_id": "EV000002", "text": "a"}, {"event_id": "EV000003", "text": "b"}],
        "judgments": [{"answers": {"threat": {"value": False}}}, {"answers": {"threat": {"value": True}}}]})
    assert grade.reported_ids(text) == (["EV000001", "EV000003"], True)


def test_unparsed_reply_falls_back_to_ids_in_text():
    ids, parsed = grade.reported_ids("Notify for EV000123 and EV000124.")
    assert ids == ["EV000123", "EV000124"] and not parsed


def test_fresh_and_prefix_sets():
    fresh = load_specs("feed", "fresh6", "sam")
    assert len(fresh) == 6 and all(len(s["turns"]) == 1 for s in fresh)
    assert load_specs("feed", "wf", "sam")[0]["files"][0].endswith("events.csv")
    assert len(load_specs("feed", "session6", "da")[0]["turns"]) == 6


def _sqlite(as_text: bool):
    import sqlite3

    import pandas as pd

    df = pd.read_csv("data/feed/events.csv", dtype=str, keep_default_na=False) if as_text \
        else pd.read_csv("data/feed/events.csv")
    db = sqlite3.connect(":memory:")
    df.to_sql("events", db, index=False)
    return db


def test_workflow_sql_reproduces_truth_minus_judgment():
    from feed.sql import COMPLAINTS_SQL, RULES_SQL

    day = _day()
    for as_text in (False, True):
        db = _sqlite(as_text)
        for spec in day["turnSpecs"]:
            got = {r[0] for r in db.execute(RULES_SQL.format(start=spec["start"], end=spec["end"]))}
            want = {e for e, rules in spec["expected"].items() if set(rules) - {"R7"}}
            assert got == want, (as_text, spec["end"])
            complaints = {r[0] for r in db.execute(COMPLAINTS_SQL.format(start=spec["start"], end=spec["end"]))}
            assert {e for e, rules in spec["expected"].items() if "R7" in rules} <= complaints


def test_api_window_matches_spec_counts():
    day = _day()
    for spec in day["turnSpecs"][:3]:
        got = json.loads(api.list_events(spec["start"], spec["end"]))
        assert got["count"] == spec["events"]
        assert set(spec["expected"]) <= {e["event_id"] for e in got["events"]}
