import json
import pathlib
import re

from datasets_registry import grade, load_specs
from logsession import api, corpus
from logsession import grade as lg
from logsession.gen import MAX_BYTES, MIN_BYTES, entries, fetch

ROOT = pathlib.Path(__file__).resolve().parents[1]
TASK = json.loads((ROOT / "data" / "logsession" / "tasks.jsonl").read_text().splitlines()[0])


def right_answer(spec: dict) -> str:
    return "Answer: " + " ".join([*spec.get("expectStrings", []), *(str(v) for v, _ in spec.get("expectNumbers", []))])


def test_corpus_is_deterministic():
    a, b = corpus.build(), corpus.build()
    assert a.planted == b.planted
    assert a.entries["payments"][:50] == b.entries["payments"][:50]


def test_every_fetch_is_20_to_400_kb_and_holds_its_needle():
    assert len(TASK["turns"]) == len(TASK["turnSpecs"]) == 18
    for text, spec in zip(TASK["turns"], TASK["turnSpecs"]):
        w = spec.get("window")
        if not w:
            continue
        export = fetch(w["service"], w["lo"], w["hi"])
        assert MIN_BYTES <= len(export) <= MAX_BYTES
        if spec["type"] == "first_error":
            rid = re.search(r"Request (\w{12})", text).group(1)
            errors = [e for e in entries(export) if f"[req={rid}]" in e and " ERROR " in e[:31]]
            assert len(errors) == 2 and f"code={spec['expectStrings'][0]}" in errors[0]
        if spec["type"] == "root_cause":
            rid = re.search(r"request (\w{12})", text).group(1)
            trace = next(e for e in entries(export) if f"[req={rid}]" in e and "Caused by" in e)
            last = [l for l in trace.splitlines() if l.startswith("Caused by:")][-1]
            assert spec["expectStrings"][0] in last
        if spec["type"] == "deploy":
            assert all(v in export for v in spec["expectStrings"] + spec["rejectStrings"])


def test_sizes_straddle_deep_agents_eviction_threshold():
    sizes = [s["window"]["bytes"] for s in TASK["turnSpecs"] if "window" in s]
    assert any(s < 80_000 for s in sizes) and any(s > 80_000 for s in sizes)


def test_api_rejects_bad_requests_and_normalises_times():
    assert api.get_logs("nope", "2026-10-28T13:00:00Z", "2026-10-28T13:05:00Z").startswith("error")
    assert "at most 60 minutes" in api.get_logs("auth", "2026-10-28T12:00:00Z", "2026-10-28T13:30:00Z")
    a = api.get_logs("auth", "2026-10-28T13:00:00Z", "2026-10-28T13:05:00Z")
    b = api.get_logs("auth", "2026-10-28T13:00Z", "2026-10-28T13:05:00.000Z")
    assert a == b and a.startswith("# service=auth")


def test_grader_known_right_passes_and_known_wrong_fails():
    spec = load_specs("logsession", "all", "sam")[0]
    right = [{"text": "Looking at the logs...\n\n" + right_answer(s)} for s in spec["turnSpecs"]]
    assert grade(spec, right, {})["turnsPassed"] == 18
    wrong = []
    for s in spec["turnSpecs"]:
        if s.get("rejectStrings"):
            wrong.append({"text": f"Answer: {s['rejectStrings'][0]}"})
        else:
            wrong.append({"text": "Answer: " + " ".join(str(v + 1) for v, _ in s["expectNumbers"])})
    assert grade(spec, wrong, {})["turnsPassed"] == 0


def test_answer_line_rules():
    spec = {"type": "first_error", "expectStrings": ["PAY-4127"], "rejectStrings": ["PAY-9001"]}
    assert lg.grade_turn(spec, "The first was PAY-4127, then PAY-9001.\n\n**Answer:** `PAY-4127`")["pass"]
    assert not lg.grade_turn(spec, "Answer: PAY-4127 or PAY-9001")["pass"]
    assert not lg.grade_turn(spec, "Answer: PAY-41270")["pass"]
    assert lg.grade_turn(spec, "It was PAY-4127")["pass"]  # no Answer line: the last line is the answer
    version = {"type": "deploy", "expectStrings": ["5.2.1"], "rejectStrings": ["5.2.0"]}
    assert lg.grade_turn(version, "Answer: v5.2.1")["pass"]
    assert not lg.grade_turn(version, "Answer: 5.2.10")["pass"]
    cls = {"type": "root_cause", "expectStrings": ["SocketTimeoutException"], "rejectStrings": []}
    assert lg.grade_turn(cls, "Answer: java.net.SocketTimeoutException")["pass"]


def test_null_session_scores_zero():
    spec = load_specs("logsession", "all", "da")[0]
    assert grade(spec, [{"text": ""}] * 18, {})["turnsPassed"] == 0
    assert grade(spec, [], {})["turnsPassed"] == 0
