"""Show what the model is offered about skills in saved tap request bodies (TAP_DUMP_BODIES=N).

  TAP_DUMP_BODIES=2 bash scripts/run_skilltest.sh ...      # keeps the first 2 request bodies per tap
  python -m skilltest.inspect_bodies results/skilltest/tap-one-skills__claude-sonnet-5-5.bodies/request-001.json

Prints the request's tool names, the load_skill description (the menu of skill names and descriptions the
agent has attached, including any built-in "horizontal" skill such as sam-templates when its feature flag is
on), and the lines of the system prompt that mention skills.
"""

import json
import pathlib
import sys

LOAD_SKILL = "load_skill"


def system_text(req: dict) -> str:
    system = req.get("system")
    if isinstance(system, list):
        return "".join(b.get("text") or "" for b in system if isinstance(b, dict))
    return system or ""


def skill_menu(req: dict) -> list[str]:
    """The `- name: description` lines of the load_skill tool description, [] when the request has no load_skill."""
    for t in req.get("tools") or []:
        if isinstance(t, dict) and t.get("name") == LOAD_SKILL:
            return [l for l in (t.get("description") or "").splitlines() if l.startswith("- ")]
    return []


def report(req: dict) -> str:
    names = [t.get("name") for t in req.get("tools") or [] if isinstance(t, dict)]
    skill_lines = [l for l in system_text(req).splitlines() if "skill" in l.lower()]
    menu = skill_menu(req)
    return "\n".join([f"tools: {', '.join(names)}", f"load_skill menu ({len(menu)} skills):", *(f"  {l}" for l in menu),
                      f"system prompt lines mentioning skills ({len(skill_lines)}):", *(f"  {l[:200]}" for l in skill_lines)])


def main(argv: list[str]) -> int:
    for path in argv:
        print(f"== {path}")
        print(report(json.loads(pathlib.Path(path).read_text())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
