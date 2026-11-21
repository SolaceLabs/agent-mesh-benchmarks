"""DABstep tasks as runner-neutral specs, and their grading."""

import json
import pathlib
import sys

from common.answers import final_answer
from dabstep import prompt

sys.path.insert(0, str(pathlib.Path(__file__).parent / "vendor"))
from scorer import question_scorer  # noqa: E402

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "dabstep"
CONTEXT = DATA / "context"


def specs(task_set: str, arm_family: str) -> list[dict]:
    """task_set is "pilot" or "sample"."""
    out = []
    for line in (DATA / f"{task_set}.jsonl").read_text().splitlines():
        t = json.loads(line)
        out.append({
            "taskId": f"dabstep-{t['task_id']}",
            "dataset": "dabstep",
            "files": [str(CONTEXT / f) for f in prompt.CONTEXT_FILES],
            "turns": [prompt.build(arm_family, t["question"], t["guidelines"])],
            "expected": t["answer"],
        })
    return out


def grade(spec: dict, turn_outputs: list[dict]) -> dict:
    """turn_outputs[-1]["text"] is what the user saw on the last turn."""
    answer = final_answer(turn_outputs[-1]["text"]) if turn_outputs else None
    passed = answer is not None and question_scorer(answer, str(spec["expected"]))
    return {"answer": answer, "expected": spec["expected"], "pass": bool(passed)}
