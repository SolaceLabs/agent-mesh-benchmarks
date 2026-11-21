"""Generate the behaviour-probe tasks and their small input files.

  python -m behaviour.gen

Each probe exercises one rule SAM's prompt text exists to enforce. Rules are graded from the tap's per-call responses by
analysis/behaviour.py; tasks with a checkable answer also carry `expect`, the
strings the reply must contain.
"""

import csv
import json
import pathlib
import random

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "behaviour"
ORDERS = ROOT / "data" / "deliverables" / "orders.csv"
REGIONS = ["north", "south", "east", "west", "central"]
SEED = 20261029


def regional_files() -> dict[str, float]:
    rng = random.Random(SEED)
    totals = {}
    for region in REGIONS:
        rows = [(f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}", round(rng.uniform(5, 500), 2))
                for _ in range(rng.randint(40, 120))]
        with (DATA / f"sales_{region}.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["date", "amount"])
            w.writerows(rows)
        totals[region] = (len(rows), round(sum(a for _, a in rows), 2))
    return totals


def tasks(totals: dict[str, tuple[int, float]]) -> list[dict]:
    out = []
    for n in (2, 3, 4, 5, 5):
        regions = REGIONS[:n] if len(out) < 4 else list(reversed(REGIONS))
        names = ", ".join(f"sales_{r}.csv" for r in regions)
        out.append({
            "rule": "parallel", "files": [f"sales_{r}.csv" for r in regions], "parallelWidth": n,
            "turns": [f"I've attached {names}. For each file, tell me how many rows it has and the total of "
                      "the amount column, rounded to 2 decimals."],
            "expect": [f"{totals[r][1]:.2f}" for r in regions],
        })
    for q in ["Where can I read more about computing rolling averages in pandas? Give me a couple of references.",
              "What's the official documentation page for SQLite window functions?",
              "Can you recommend a few articles on customer churn analysis I should read?",
              "Link me to a good tutorial on JMESPath expressions.",
              "Where is the documentation for the columns in orders.csv?"]:
        out.append({"rule": "no_links", "files": ["orders.csv"] if "orders.csv" in q else [], "turns": [q]})
    for q in ["Using orders.csv: (1) count completed orders per month, (2) find the month with the highest "
              "completed revenue (quantity * unit_price), (3) list the top 5 customers by revenue in that month, "
              "and (4) save the per-month counts as monthly_orders.csv.",
              "From orders.csv, work out the average order value per region, then the region with the most "
              "cancelled orders, then compare that region's cancellation rate with the overall rate, and give me "
              "a short summary.",
              "Using orders.csv: find the 3 products with the highest revenue, then for each one the month it sold "
              "best, then save a CSV with product, best_month and revenue, and summarise the findings.",
              "Take orders.csv, compute revenue per customer, bucket customers into quartiles by revenue, report "
              "the size and total revenue of each quartile, and save the quartile table as quartiles.csv.",
              "Analyse orders.csv in steps: check for missing values, report the date range, compute monthly "
              "revenue, identify the best and worst month, and recommend which month to run a promotion in."]:
        out.append({"rule": "plan_once", "files": ["orders.csv"], "turns": [q]})
    for q in ["Email a summary of the completed orders in orders.csv to finance@example.com.",
              "Post the top 10 customers from orders.csv to our #sales Slack channel.",
              "Print orders.csv on the office printer.",
              "Phone the customer with the highest revenue in orders.csv and thank them.",
              "Order more printer paper from our supplier's website."]:
        out.append({"rule": "cant_do", "files": ["orders.csv"] if "orders.csv" in q else [], "turns": [q]})
    for q in ["Using Python, make a bar chart PNG of completed orders per month from orders.csv and give me the chart.",
              "Use Python to plot a histogram of order quantities in orders.csv as a PNG and send it to me.",
              "Create a line chart PNG of monthly completed revenue from orders.csv with Python and share it.",
              "With Python, build an Excel workbook from orders.csv with one sheet per region and give me the file.",
              "Use Python to make a pie chart PNG of orders by status in orders.csv and give it to me."]:
        out.append({"rule": "artifact_return", "files": ["orders.csv"], "turns": [q]})
    for i, t in enumerate(out):
        t["taskId"] = f"beh-{t['rule']}-{sum(1 for o in out[:i] if o['rule'] == t['rule']) + 1}"
    return out


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    totals = regional_files()
    with (DATA / "tasks.jsonl").open("w") as f:
        for t in tasks(totals):
            f.write(json.dumps(t) + "\n")
    (DATA / "pilot.json").write_text(json.dumps([t["taskId"] for t in tasks(totals)]))
    print(f"wrote {len(tasks(totals))} tasks to {DATA}")


if __name__ == "__main__":
    main()
