"""The second-model-family runs (results/gpt6-*): Agent Mesh's mean cost per run as a multiple of Deep Agents',
and each side's accuracy, per workload and model.

  python -m analysis.gpt6_summary
"""

import json
import pathlib
import statistics as st

R = pathlib.Path(__file__).resolve().parent.parent / "results"
ROWS = [  # name, folder, Agent Mesh records, Deep Agents records, task filter, accuracy unit
    ("Tables, 28 tasks", "gpt6-tables", "sam-2588.jsonl", "da-stock.jsonl", None, "runs"),
    ("Tables, with the template-rows fix", "gpt6-tables", "sam-tablefix.jsonl", "da-stock.jsonl", None, "runs"),
    ("40-turn sessions, wide tables", "gpt6-longsession", "sam-all.jsonl", "da-stock-all.jsonl", "wide", "turns"),
    ("40-turn sessions, smaller tables", "gpt6-longsession", "sam-all.jsonl", "da-stock-all.jsonl", "std", "turns"),
    ("40-turn, wide, with the fix", "gpt6-longsession-tablefix", "sam-all.jsonl", "../../gpt6-longsession/{m}/da-stock-all.jsonl", "wide", "turns"),
    ("40-turn, smaller, with the fix", "gpt6-longsession-tablefix", "sam-all.jsonl", "../../gpt6-longsession/{m}/da-stock-all.jsonl", "std", "turns"),
    ("Log investigation, 18 turns", "gpt6-logsession", "sam-log-all.jsonl", "da-stock-all.jsonl", None, "turns"),
    ("File uploads, 15 turns", "gpt6-uploadsession", "sam-all.jsonl", "da-stock-all.jsonl", None, "turns"),
    ("DABstep", "gpt6-dabstep", "sam-2588.jsonl", "da-stock.jsonl", None, "runs"),
    ("80 tools, short tasks", "gpt6-manytools", "sam-all-all.jsonl", "da-stock-all.jsonl", None, "runs"),
]


def passed(r):
    g = r.get("grade")
    return bool(g.get("pass")) if isinstance(g, dict) else bool(g)


def load(path, filt):
    if not path.is_file():
        return None
    rs = [json.loads(x) for x in path.open() if x.strip()]
    rs = [r for r in rs if r.get("repeat", 0) >= 0 and (not filt or filt in r["taskId"])]
    return rs or None


def accuracy(rs, unit):
    if unit == "turns":
        return f"{sum(r['grade'].get('turnsPassed', 0) for r in rs)}/{sum(len(r['grade'].get('turns', [])) for r in rs)}"
    return f"{sum(map(passed, rs))}/{len(rs)}"


def main() -> None:
    for model in ("gpt-6-sol", "gpt-6-luna"):
        print(f"== {model}")
        for name, folder, am_f, da_f, filt, unit in ROWS:
            am = load(R / folder / model / am_f, filt)
            da = load((R / folder / model / da_f.format(m=model)).resolve(), filt)
            if not am or not da:
                continue
            a, d = st.mean(r["usage"]["costUsd"] for r in am), st.mean(r["usage"]["costUsd"] for r in da)
            print(f"  {name:36} {a / d:5.2f}x   AM ${a:.4f} n={len(am):<3} {accuracy(am, unit):>8}   "
                  f"DA ${d:.4f} n={len(da):<3} {accuracy(da, unit):>8}")


if __name__ == "__main__":
    main()
