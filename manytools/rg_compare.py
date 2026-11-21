"""Deep Agents with vs without ripgrep, on the attempts both runs completed (same dataset, task and repeat).

  python -m manytools.rg_compare <without-rg arm.jsonl> <with-rg arm.jsonl>
"""

import json
import pathlib
import sys

from datasets_registry import grade


def load(path: str) -> dict:
    out = {}
    for line in pathlib.Path(path).read_text().splitlines():
        r = json.loads(line)
        out[(r["taskId"], r["repeat"])] = r
    return out


def main() -> None:
    a, b = load(sys.argv[1]), load(sys.argv[2])
    keys = sorted(set(a) & set(b))
    if not keys:
        print("no common attempts")
        return
    from datasets_registry import load_specs

    ds = next(iter(a.values()))["dataset"]
    specs = {s["taskId"]: s for s in load_specs(ds, "all", "sam")}
    for name, recs in (("without rg", a), ("with rg", b)):
        rs = [recs[k] for k in keys]
        g = [grade(specs[r["taskId"]], r["turns"], {}) for r in rs]
        acc = (f"{sum(x['turnsPassed'] for x in g)}/{sum(len(x['turns']) for x in g)} turns" if ds == "overflow"
               else f"{sum(bool(x['pass']) for x in g)}/{len(g)}")
        grep = sum(r["toolCallsByName"].get("grep", 0) for r in rs)
        print(f"{name:11} attempts {len(rs)}  accuracy {acc}  cost ${sum(r['usage']['costUsd'] for r in rs):.4f}  "
              f"prompt tokens {sum(r['usage']['promptTotal'] for r in rs):,}  output {sum(r['usage']['output'] for r in rs):,}  "
              f"grep calls {grep}")


if __name__ == "__main__":
    main()
