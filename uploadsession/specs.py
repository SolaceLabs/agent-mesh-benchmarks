"""Task specs for the upload family, per arm.

How each arm receives an attachment (the only text that differs between arms):
  sam       - the file is uploaded through the gateway and attached to that turn's
              message as a file part, as the web UI does; the turn says it is attached.
  da (all)  - the file is placed in the agent's workspace (FilesystemBackend root) at
              that turn and the turn says it is attached and gives its path.
  da (paste)- the file's text is pasted into that turn's message, below the question.
Set names: all | paste | firstN | pasteN (N = keep only the first N turns).
"""

import json
import pathlib

from uploadsession.gen import DESCRIBE

DATA = pathlib.Path(__file__).resolve().parents[1] / "data" / "uploadsession"


def attach_clause(name: str, arm_family: str, paste: bool) -> str:
    what = f"I've attached {name} ({DESCRIBE[name]})"
    if arm_family == "sam":
        return what + ". "
    if paste:
        return what + "; its content is pasted below my question. "
    return what + "; it is at {DATA_DIR}/" + name + ". "


def load(task_set: str, arm_family: str) -> list[dict]:
    paste = task_set.startswith("paste")
    if paste and arm_family == "sam":
        raise ValueError("the paste set is for the Deep Agents arm only")
    n = int(task_set.lstrip("pastefirstal") or 0) or None
    tasks = [json.loads(l) for l in (DATA / "tasks.jsonl").read_text().splitlines() if l.strip()]
    for t in tasks:
        t["dataset"] = "uploadsession"
        t["files"] = []
        turns, turn_files = [], []
        for text, names in zip(t["turns"], t["turnAttach"]):
            lead = "".join(attach_clause(name, arm_family, paste) for name in names)
            body = "".join(f"\n\n<<< {name}\n{(DATA / name).read_text()}>>> end of {name}" for name in names) \
                if paste else ""
            turns.append(lead + text + body)
            turn_files.append([] if paste else [str(DATA / name) for name in names])
        t["turns"], t["turnFiles"] = turns, turn_files
        if paste:
            t["taskId"] += "-paste"
        if n:
            t["turns"], t["turnSpecs"], t["turnFiles"] = t["turns"][:n], t["turnSpecs"][:n], t["turnFiles"][:n]
    return tasks
