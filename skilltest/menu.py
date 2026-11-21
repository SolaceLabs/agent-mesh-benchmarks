"""Menu readiness: does the load_skill tool description a stack really sends list every expected skill WITH its
description?

An agent knows a skill by name only until the STR's skill-init message reaches it (republished every 30 s), and
the menu line is then `- <name>` instead of `- <name>: <description>`. A stack measured in that state would
show a model a worse menu than the arm defines. skilltest.run sends one unmeasured throwaway request, reads
the request body the stack's tap saved (TAP_DUMP_BODIES), and uses these helpers to decide.
"""

import json
import pathlib
import time

import yaml

from skilltest import inspect_bodies

BODY_POLL_S = 10.0
BODY_POLL_STEP_S = 0.25
MTIME_SLACK_S = 1.0


def expected_menu(skills_dir: pathlib.Path) -> dict[str, str]:
    """{skill name: description} from the SKILL.md frontmatter of every skill directory in skills_dir."""
    out = {}
    for path in sorted(pathlib.Path(skills_dir).glob("*/SKILL.md")):
        text = path.read_text()
        front = yaml.safe_load(text.split("\n---", 1)[0].removeprefix("---")) or {}
        out[front.get("name") or path.parent.name] = front.get("description") or ""
    return out


def menu_description(body: dict) -> str | None:
    """The load_skill tool description of a request body, None when the request carries no load_skill tool."""
    for tool in body.get("tools") or []:
        if isinstance(tool, dict) and tool.get("name") == inspect_bodies.LOAD_SKILL:
            return tool.get("description") or ""
    return None


def menu_state(body: dict, expected: dict[str, str]) -> dict:
    """{ready, lines, missing (names), nameOnly (names), unexpected (names)} for one request body."""
    description = menu_description(body)
    lines = [l for l in (description or "").splitlines() if l.startswith("- ")]
    listed = {l[2:].split(":", 1)[0].strip(): l for l in lines}
    missing = [n for n in expected if n not in listed]
    name_only = [n for n in expected if n in listed and listed[n] != f"- {n}: {expected[n]}"]
    return {"ready": description is not None and not missing and not name_only, "lines": lines,
            "description": description, "missing": missing, "nameOnly": name_only,
            "unexpected": [n for n in listed if n not in expected]}


def newest_menu_body(bodies_dir: pathlib.Path, since: float, timeout_s: float = BODY_POLL_S) -> dict | None:
    """The newest request body written at or after `since` that carries a load_skill tool (polled: the tap
    writes the body just after the response line)."""
    deadline = time.time() + timeout_s
    while True:
        files = sorted((p for p in pathlib.Path(bodies_dir).glob("request-*.json")
                        if p.stat().st_mtime >= since - MTIME_SLACK_S), key=lambda p: (p.stat().st_mtime, p.name))
        for path in reversed(files):
            try:
                body = json.loads(path.read_text())
            except ValueError:
                continue
            if menu_description(body) is not None:
                return body
        if time.time() >= deadline:
            return None
        time.sleep(BODY_POLL_STEP_S)
