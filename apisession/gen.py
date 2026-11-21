"""Generate the large-tool-result family: one 20-turn session against the orders API.

Each turn asks a question answered from API results; the API returns every
matching order, so a whole region and month is ~250 KB of JSON. Later turns refer
back to data fetched earlier. What differs between frameworks is where a large
result lands (inline in history, offloaded with a preview, evicted to a file) and
how the agent computes over it.

  turn types
    status_count   - orders with one status in a region and month
    category_rev   - completed revenue of one category in a region and month
    top_product    - product with the most completed units in a region and month
    customer       - a customer's order count and completed revenue
    backref_count  - a count over a region and month fetched in an earlier turn
    compare        - which of two earlier region-months had more completed revenue, and by how much

  python -m apisession.gen
"""

import json
import pathlib

import numpy as np

from apisession.api import orders

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "apisession"
SEED = 20261101
MONTHS = {"2026-01": "January 2026", "2026-02": "February 2026", "2026-03": "March 2026",
          "2026-04": "April 2026", "2026-05": "May 2026", "2026-06": "June 2026"}
REGIONS = ["NA-East", "NA-West", "LATAM", "EMEA-North", "EMEA-South", "APAC-North", "APAC-South", "ANZ"]
CATEGORIES = ["audio", "cameras", "computers", "gaming", "home", "kitchen", "mobile", "networking", "office",
              "outdoor", "storage", "wearables"]
STATUSES = ["returned", "cancelled"]
LEAD = "Use the orders API tools to answer. "


def frame(region: str, month: str):
    df = orders()
    return df[(df["region"] == region) & (df["order_date"].str.startswith(month))]


def revenue(df) -> float:
    done = df[df["status"] == "completed"]
    return round(float((done["quantity"] * done["unit_price"]).sum()), 2)


def build(rng: np.random.Generator) -> list[dict]:
    df_all = orders()
    counts = df_all["customer_id"].value_counts()
    mid_customers = [c for c, n in counts.items() if 20 <= n <= 1200]
    fetched: list[tuple[str, str]] = []
    turns: list[dict] = []

    def pick_rm() -> tuple[str, str]:
        return REGIONS[rng.integers(len(REGIONS))], list(MONTHS)[rng.integers(len(MONTHS))]

    plan = (["top_product"] * 4 + ["status_count"] * 3 + ["category_rev"] * 3 + ["customer"] * 3
            + ["backref_count"] * 4 + ["compare"] * 3)
    order = plan[:4] + [str(k) for k in rng.permutation(plan[4:])]
    for kind in order:
        if kind in ("backref_count", "compare") and len(fetched) < 2:
            kind = "top_product"
        if kind == "top_product":
            region, month = pick_rm()
            fetched.append((region, month))
            done = frame(region, month)
            done = done[done["status"] == "completed"]
            units = done.groupby("product_id")["quantity"].sum().sort_values(ascending=False)
            top, n = units.index[0], int(units.iloc[0])
            if int(units.iloc[1]) == n:
                top = sorted(units[units == n].index)[0]
            turns.append({"type": kind, "text": (
                f"{LEAD}In {region} in {MONTHS[month]}, which product_id sold the most units across completed "
                f"orders? If several tie, give the alphabetically first. Give the product_id and its units."),
                "expectStrings": [top], "expectNumbers": [[n, 0]], "fetch": [region, month]})
        elif kind == "status_count":
            region, month = pick_rm()
            status = STATUSES[rng.integers(len(STATUSES))]
            n = int((frame(region, month)["status"] == status).sum())
            turns.append({"type": kind, "text": (
                f"{LEAD}How many orders with status '{status}' were there in {region} in {MONTHS[month]}?"),
                "expectNumbers": [[n, 0]]})
        elif kind == "category_rev":
            region, month = pick_rm()
            cat = CATEGORIES[rng.integers(len(CATEGORIES))]
            f = frame(region, month)
            value = revenue(f[f["category"] == cat])
            turns.append({"type": kind, "text": (
                f"{LEAD}What was the total revenue (quantity * unit_price) of completed '{cat}' orders in {region} "
                f"in {MONTHS[month]}? Give it rounded to 2 decimals."), "expectNumbers": [[value, 0.01]]})
        elif kind == "customer":
            cust = mid_customers[rng.integers(len(mid_customers))]
            c = df_all[df_all["customer_id"] == cust]
            turns.append({"type": kind, "text": (
                f"{LEAD}How many orders does customer {cust} have in total (any status), and what is their total "
                f"completed revenue, rounded to 2 decimals?"),
                "expectNumbers": [[len(c), 0], [revenue(c), 0.01]]})
        elif kind == "backref_count":
            region, month = fetched[rng.integers(len(fetched))]
            cat = CATEGORIES[rng.integers(len(CATEGORIES))]
            f = frame(region, month)
            n = int(((f["category"] == cat) & (f["status"] != "completed")).sum())
            turns.append({"type": kind, "text": (
                f"Going back to the {region} {MONTHS[month]} orders from earlier: how many '{cat}' orders there were "
                f"not completed (returned or cancelled)?"), "expectNumbers": [[n, 0]]})
        else:
            i, j = rng.choice(len(fetched), 2, replace=False)
            (r1, m1), (r2, m2) = fetched[i], fetched[j]
            a, b = revenue(frame(r1, m1)), revenue(frame(r2, m2))
            turns.append({"type": kind, "text": (
                f"Of the two you looked at earlier, {r1} {MONTHS[m1]} and {r2} {MONTHS[m2]}, which had the higher "
                f"total completed revenue, and by how much (rounded to 2 decimals)?"),
                "expectNumbers": [[round(abs(a - b), 2), 0.01]]})
    return turns


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    turns = build(np.random.default_rng(SEED))
    task = {"taskId": f"api-orders-{len(turns)}", "mode": "apisession", "turns": [t["text"] for t in turns],
            "turnSpecs": [{k: v for k, v in t.items() if k != "text"} for t in turns]}
    (OUT / "tasks.jsonl").write_text(json.dumps(task) + "\n")
    kinds = [str(t["type"]) for t in turns]
    print(task["taskId"], {k: kinds.count(k) for k in sorted(set(kinds))})


if __name__ == "__main__":
    main()
