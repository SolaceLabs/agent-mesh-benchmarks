"""Task specs and graders by dataset name, shared by every arm's runner."""

import json
import pathlib
import re

from dabstep import tasks as dabstep_tasks
from deliverables import grade as deliverables_grade
from apisession import grade as apisession_grade
from hopsession import grade as hopsession_grade
from docsession import grade as docsession_grade
from feed import grade as feed_grade
from longsession import grade as longsession_grade
from routeprobe import grade as routeprobe_grade
from toolprobe import grade as toolprobe_grade

DELIVERABLES = pathlib.Path(__file__).resolve().parent / "data" / "deliverables"
FILE_LOCATION = {
    "sam": "The data file {file} is attached to this conversation.",
    "da": "The data file {file} is in the directory {{DATA_DIR}}.",
}


def _deliverable_specs(task_set: str, arm_family: str) -> list[dict]:
    tasks = [json.loads(l) for l in (DELIVERABLES / "tasks.jsonl").read_text().splitlines() if l.strip()]
    if task_set == "pilot":
        pilot = set(json.loads((DELIVERABLES / "pilot.json").read_text()))
        tasks = [t for t in tasks if t["taskId"] in pilot]
    for t in tasks:
        t["dataset"] = "deliverables"
        t["files"] = [str(DELIVERABLES / t["file"])]
        t["turns"] = [FILE_LOCATION[arm_family].format(file=t["file"]) + " " + t["turns"][0]] + t["turns"][1:]
    return tasks


BEHAVIOUR = pathlib.Path(__file__).resolve().parent / "data" / "behaviour"


def _behaviour_specs() -> list[dict]:
    tasks = [json.loads(l) for l in (BEHAVIOUR / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "behaviour"
        t["files"] = [str((BEHAVIOUR if f.startswith("sales_") else DELIVERABLES) / f) for f in t["files"]]
    return tasks


TOOLPROBE = pathlib.Path(__file__).resolve().parent / "data" / "toolprobe"


def _toolprobe_specs() -> list[dict]:
    tasks = [json.loads(l) for l in (TOOLPROBE / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "toolprobe"
        t["files"] = [str((BEHAVIOUR if f.startswith("sales_") else TOOLPROBE) / f) for f in t["files"]]
    return tasks


ROUTEPROBE = pathlib.Path(__file__).resolve().parent / "data" / "routeprobe"


def _routeprobe_specs() -> list[dict]:
    tasks = [json.loads(l) for l in (ROUTEPROBE / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "routeprobe"
        t["files"] = []
    return tasks


RECURRING = pathlib.Path(__file__).resolve().parent / "data" / "recurring"


def _recurring_specs(arm_family: str) -> list[dict]:
    tasks = [json.loads(l) for l in (RECURRING / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "recurring"
        t["files"] = [str(DELIVERABLES / t["file"])]
        t["turns"] = [FILE_LOCATION[arm_family].format(file=t["file"]) + " " + t["turns"][0]] + t["turns"][1:]
    return tasks


LONGSESSION = pathlib.Path(__file__).resolve().parent / "data" / "longsession"


def _longsession_specs(task_set: str, arm_family: str) -> list[dict]:
    tasks = [json.loads(l) for l in (LONGSESSION / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "longsession"
        t["files"] = [str(DELIVERABLES / t["file"])]
        t["turns"] = [FILE_LOCATION[arm_family].format(file=t["file"]) + " " + t["turns"][0]] + t["turns"][1:]
        if task_set.startswith("first"):
            n = int(task_set[len("first"):])
            t["turns"], t["turnSpecs"] = t["turns"][:n], t["turnSpecs"][:n]
    return tasks


DOCSESSION = pathlib.Path(__file__).resolve().parent / "data" / "docsession"
DOC_LOCATION = {
    "sam": "Keep the file as an artifact in this conversation.",
    "da": "Keep the file in the directory {{DATA_DIR}}.",
}


def _docsession_specs(task_set: str, arm_family: str) -> list[dict]:
    tasks = [json.loads(l) for l in (DOCSESSION / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "docsession"
        t["files"] = []
        t["turns"] = [DOC_LOCATION[arm_family] + " " + t["turns"][0]] + t["turns"][1:]
        if task_set.startswith("first"):
            n = int(task_set[len("first"):])
            t["turns"], t["turnSpecs"] = t["turns"][:n], t["turnSpecs"][:n]
    return tasks


APISESSION = pathlib.Path(__file__).resolve().parent / "data" / "apisession"
HOPSESSION = pathlib.Path(__file__).resolve().parent / "data" / "hopsession"


def _apisession_specs(task_set: str, dataset: str = "apisession") -> list[dict]:
    source = HOPSESSION if dataset == "hopsession" else APISESSION
    tasks = [json.loads(l) for l in (source / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = dataset
        t["files"] = []
        if task_set.startswith("first"):
            n = int(task_set[len("first"):])
            t["turns"], t["turnSpecs"] = t["turns"][:n], t["turnSpecs"][:n]
    return tasks


TRIAGE = pathlib.Path(__file__).resolve().parent / "data" / "triage"
TRIAGE_CATEGORIES = ("ACCOUNT", "CANCEL", "CONTACT", "DELIVERY", "FEEDBACK", "INVOICE", "ORDER", "PAYMENT",
                     "REFUND", "SHIPPING", "SUBSCRIPTION")


def _triage_specs() -> list[dict]:
    tasks = [json.loads(l) for l in (TRIAGE / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "triage"
    return tasks


def _grade_triage(spec: dict, turns: list[dict]) -> dict:
    """The first category name the reply gives, as a whole word, is its answer."""
    reply = turns[-1]["text"] if turns else ""
    hits = sorted((m.start(), c) for c in TRIAGE_CATEGORIES
                  for m in re.finditer(rf"(?<![A-Za-z]){c}(?![A-Za-z])", reply, re.IGNORECASE))
    answer = hits[0][1] if hits else None
    return {"pass": answer == spec["label"], "answer": answer, "expected": spec["label"]}


FEED = pathlib.Path(__file__).resolve().parent / "data" / "feed"


def _feed_specs(task_set: str) -> list[dict]:
    """session: one conversation of 24 heartbeats. fresh: each heartbeat its own
    conversation. wf: session plus events.csv, which the workflow arm queries.
    A trailing number keeps only the first N heartbeats (session6, fresh6, wf6)."""
    day = json.loads((FEED / "tasks.jsonl").read_text().splitlines()[0])
    kind = task_set.rstrip("0123456789")
    n = int(task_set[len(kind):] or 24)
    keys = ("turns", "turnSpecs", "workflowInputs")
    day = {**day, **{k: day[k][:n] for k in keys}, "dataset": "feed", "files": []}
    if kind == "fresh":
        return [{**day, "taskId": f"feed-h{spec['end'][11:13]}", **{k: [day[k][i]] for k in keys}}
                for i, spec in enumerate(day["turnSpecs"])]
    if kind == "wf":
        day["files"] = [str(FEED / "events.csv")]
    elif kind != "session":
        raise ValueError(f"unknown feed set {task_set}")
    return [day]


def load_specs(dataset: str, task_set: str, arm_family: str) -> list[dict]:
    if dataset == "feed":
        return _feed_specs(task_set)
    if dataset == "triage":
        return _triage_specs()
    if dataset == "dabstep":
        return dabstep_tasks.specs(task_set, arm_family)
    if dataset == "deliverables":
        return _deliverable_specs(task_set, arm_family)
    if dataset == "recurring":
        return _recurring_specs(arm_family)
    if dataset == "longsession":
        return _longsession_specs(task_set, arm_family)
    if dataset == "docsession":
        return _docsession_specs(task_set, arm_family)
    if dataset in ("apisession", "hopsession"):
        return _apisession_specs(task_set, dataset)
    if dataset == "behaviour":
        return _behaviour_specs()
    if dataset == "toolprobe":
        return _toolprobe_specs()
    if dataset == "routeprobe":
        return _routeprobe_specs()
    if dataset in ("logsession", "uploadsession"):
        import importlib
        return importlib.import_module(f"{dataset}.specs").load(task_set, arm_family)
    if dataset in ("manytools", "overflow"):
        import importlib
        return importlib.import_module(f"{dataset}.specs").load(task_set, arm_family)
    raise ValueError(f"unknown dataset {dataset}")


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    if spec["dataset"] == "feed":
        return feed_grade.grade(spec, turns, files)
    if spec["dataset"] == "dabstep":
        return dabstep_tasks.grade(spec, turns)
    if spec["dataset"] == "triage":
        return _grade_triage(spec, turns)
    if spec["dataset"] == "longsession":
        return longsession_grade.grade(spec, turns, files)
    if spec["dataset"] == "docsession":
        return docsession_grade.grade(spec, turns, files)
    if spec["dataset"] == "apisession":
        return apisession_grade.grade(spec, turns, files)
    if spec["dataset"] == "hopsession":
        return hopsession_grade.grade(spec, turns, files)
    if spec["dataset"] == "toolprobe":
        return toolprobe_grade.grade(spec, turns, files)
    if spec["dataset"] == "routeprobe":
        return routeprobe_grade.grade(spec, turns, files)
    if spec["dataset"] in ("logsession", "uploadsession"):
        from logsession import grade as answer_line_grade
        return answer_line_grade.grade(spec, turns, files)
    if spec["dataset"] in ("manytools", "overflow"):
        import importlib
        return importlib.import_module(f"{spec['dataset']}.grade").grade(spec, turns, files)
    if spec["dataset"] == "behaviour":
        # The rule itself is graded from the tap trace (analysis/behaviour.py);
        # here only the answer, where the probe has one.
        reply = (turns[-1]["text"] if turns else "").replace(",", "")
        expect = spec.get("expect") or []
        return {"pass": all(e in reply for e in expect) if expect else None, "rule": spec["rule"]}
    return deliverables_grade.grade(spec, turns, files)
