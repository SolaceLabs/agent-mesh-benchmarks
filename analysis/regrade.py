"""Re-grade recorded attempts with the current graders, in place.

Grades are stored in each record when it is written, so a grader fix (such as
the one-cent rounding tolerance) only reaches older runs through this script.
Each rewritten file is first copied to <name>.pregrade.bak.

  python -m analysis.regrade results/sample/claude-sonnet-5-5/*.jsonl
"""

import json
import pathlib
import shutil
import sys

from datasets_registry import grade, load_specs

GRADED = ("deliverables", "recurring")


def main() -> None:
    specs = {}
    for family in ("sam", "da"):
        for ds in GRADED:
            specs[(family, ds)] = {s["taskId"]: s for s in load_specs(ds, "all", family)}
    for name in sys.argv[1:]:
        path = pathlib.Path(name)
        if path.name.startswith("tap-") or ".warmup." in path.name or path.suffix != ".jsonl":
            continue
        records = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
        before = after = changed = 0
        for r in records:
            if r.get("dataset") not in GRADED:
                continue
            family = "da" if r["arm"].startswith(("da-", "adk-", "maf-")) else "sam"
            spec = specs[(family, r["dataset"])].get(r["taskId"])
            if spec is None:
                continue
            old = (r.get("grade") or {}).get("pass")
            r["grade"] = grade(spec, r.get("turns") or [], r.get("files") or {})
            before += bool(old)
            after += bool(r["grade"]["pass"])
            changed += bool(old) != bool(r["grade"]["pass"])
        if changed:
            shutil.copyfile(path, path.with_suffix(".pregrade.bak"))
            path.write_text("".join(json.dumps(r) + "\n" for r in records))
        print(f"{path}: passes {before} -> {after} ({changed} changed)")


if __name__ == "__main__":
    main()
