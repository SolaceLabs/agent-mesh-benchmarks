"""Compare the first N turns of full-session records with a firstN run (e.g. DA without ripgrep in the
full run vs DA with ripgrep in the pilot): cost, prompt tokens, output and accuracy over those turns.

  python -m overflow.first_n_compare 25 <full arm.jsonl> <firstN arm.jsonl>
"""

import json
import pathlib
import statistics
import sys

from overflow.grade import grade
from overflow.specs import load


def main() -> None:
    n = int(sys.argv[1])
    spec = load(f"first{n}", "sam")[0]
    for path in sys.argv[2:]:
        rows = []
        for line in pathlib.Path(path).read_text().splitlines():
            r = json.loads(line)
            tu = r.get("turnUsage")[:n]
            g = grade(spec, r["turns"][:n], {})
            rows.append((sum(u["costUsd"] or 0 for u in tu), sum(u["promptTotal"] for u in tu),
                         sum(u["output"] for u in tu), g["turnsPassed"], max(u["peakPrompt"] for u in tu)))
        print(f"{path}: sessions {len(rows)}  first {n} turns: cost/session ${statistics.mean(x[0] for x in rows):.3f}  "
              f"prompt tokens {statistics.mean(x[1] for x in rows):,.0f}  output {statistics.mean(x[2] for x in rows):,.0f}  "
              f"turns passed {[x[3] for x in rows]}  peak {max(x[4] for x in rows):,}")


if __name__ == "__main__":
    main()
