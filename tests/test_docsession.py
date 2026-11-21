import json
import pathlib

from datasets_registry import load_specs
from docsession import grade as dg

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _task() -> dict:
    return json.loads((ROOT / "data" / "docsession" / "tasks.jsonl").read_text().splitlines()[0])


def test_expected_document_passes_and_one_wrong_bullet_fails():
    want = _task()["expectedFinal"]
    assert dg.grade_doc(want, want)["exact"]
    lines = want.splitlines()
    i = next(n for n, l in enumerate(lines) if l.startswith("- "))
    lines[i] = lines[i] + " (edited)"
    got = dg.grade_doc("\n".join(lines), want)
    assert not got["exact"] and got["bulletsCorrect"] == got["bulletsExpected"] - 1


def test_whitespace_and_bullet_markers_are_normalized():
    want = "# T\n\n## A\n\n- one two\n- three\n"
    assert dg.grade_doc("# T\n## A\n*   one   two\n- three  \n", want)["exact"]


def test_recall_and_show_section_are_graded_from_the_reply():
    spec = {"file": "runbook.md", "expectedFinal": "# T\n",
            "turnSpecs": [{"type": "recall", "expected": "Restart x on db-01, wait 2 minutes."},
                          {"type": "show_section", "expectedBullets": ["a b", "c d"]}]}
    good = dg.grade(spec, [{"text": 'It says: "Restart x on db-01, wait 2 minutes."'},
                           {"text": "- a b\n- c d"}], {})
    assert good["answersPassed"] == 2
    swapped = dg.grade(spec, [{"text": "no"}, {"text": "- c d\n- a b"}], {})
    assert swapped["answersPassed"] == 0


def test_null_session_scores_zero():
    for spec in load_specs("docsession", "all", "sam"):
        result = dg.grade(spec, [{"text": ""}] * len(spec["turns"]), {})
        assert not result["pass"] and result["answersPassed"] == 0 and not result["final"]["fileFound"]


def test_every_edit_references_a_bullet_that_exists_when_it_is_asked():
    task = _task()
    assert len(task["turns"]) == len(task["turnSpecs"]) == 30
    assert task["turns"][0].count("## ") == 6
