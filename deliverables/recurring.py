"""Recurring-report tasks: the weekly orders session, delivered as one CSV file per week.

This is the job an operator turns into a workflow. The agent arms get the five
requests in natural language in one conversation; the workflow arm gets the same
five weeks as structured input (workflowInputs) and must produce the same files.
Truth files are the session truths deliverables/gen.py already writes.

  python -m deliverables.recurring
"""

import json
import pathlib

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1] / "data" / "deliverables"
OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "recurring"
WEEKS = ["2026-03-02", "2026-03-09", "2026-03-16", "2026-03-23", "2026-03-30"]
ASK = ("using orders.csv, consider only orders with status 'completed' with order_date from {start} to {end} "
       "inclusive. List the top {k} customers by revenue, where revenue is the sum of quantity * unit_price. "
       "Columns, in this order: customer_id, orders (the number of completed orders), revenue (rounded to 2 "
       "decimals). Sort by revenue descending, then customer_id ascending.")
SAVE = "Save the complete table, all {k} rows, as a CSV file named {name}, and tell me when it is saved."
# The notes variant adds a sentence only a model writes; the workflow arm gives it
# to one agent node that sees the query's preview and nothing else.
NOTE = "Also, in your reply, name the week's top customer and give its revenue."


def file_name(k: int, week: str) -> str:
    return f"weekly_top{k}_{week}.csv"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tasks = []
    for notes in (False, True):
        for k in (100, 300):
            turns, truths, files, inputs = [], [], [], []
            for i, week in enumerate(WEEKS):
                end = (pd.Timestamp(week) + pd.Timedelta(days=6)).strftime("%Y-%m-%d")
                name = file_name(k, week)
                body = ASK.format(start=week, end=end, k=k) + " " + SAVE.format(k=k, name=name)
                if notes:
                    body += " " + NOTE
                lead = (f"I need a weekly report. For the week of {week}, " if i == 0
                        else f"Now the same report for the week of {week}: ")
                turns.append(lead + body)
                truths.append(str((ROOT / "truth" / f"orders-top{k}-week-{week}.csv").relative_to(ROOT.parents[1])))
                files.append(name)
                inputs.append({"week_start": week, "week_end": end, "top_k": k, "output_filename": name})
            tasks.append({"taskId": f"recur-orders-weekly-{'notes-' if notes else ''}{k}", "kind": "orders",
                          "mode": "filesession", "notes": notes, "k": k, "file": "orders.csv",
                          "key": "customer_id", "turns": turns, "truth": truths, "expectedFiles": files,
                          "workflowInputs": inputs})
    (OUT / "tasks.jsonl").write_text("\n".join(json.dumps(t) for t in tasks) + "\n")
    print(f"{len(tasks)} recurring tasks written to {OUT / 'tasks.jsonl'}")


if __name__ == "__main__":
    main()
