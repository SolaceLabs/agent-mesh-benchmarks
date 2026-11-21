"""Generate the large-deliverable datasets, tasks and ground truth.

Every task asks for a table derived from a data file, with an exact answer:
filters, aggregates and a total sort order with an id tie-break, so the top K
rows are unique. What varies is how big the deliverable is (K rows) and how the
user wants it delivered:
  reply  - the whole table in the chat reply,
  file   - the whole table saved as a named CSV file,
  report - a titled report in the reply: one summary paragraph, then the table.
Sessions repeat one report for five consecutive weeks in a single conversation.
"""

import json
import pathlib

import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent / "data" / "deliverables"
SEED = 20261029
SIZES = [25, 100, 300, 1000]
SESSION_SIZES = [100, 300]
SESSION_WEEKS = ["2026-03-02", "2026-03-09", "2026-03-16", "2026-03-23", "2026-03-30"]


def make_orders(rng: np.random.Generator) -> pd.DataFrame:
    n = 60_000
    customers = [f"CUST-{i:05d}" for i in range(1, 2001)]
    weights = rng.pareto(1.2, len(customers)) + 1
    days = pd.date_range("2026-01-01", "2026-06-30", freq="D")
    df = pd.DataFrame({
        "order_id": [f"ORD-{i:06d}" for i in range(1, n + 1)],
        "order_date": rng.choice(days, n).astype("datetime64[D]").astype(str),
        "customer_id": rng.choice(customers, n, p=weights / weights.sum()),
        "region": rng.choice(["NA-East", "NA-West", "LATAM", "EMEA-North", "EMEA-South", "APAC-North",
                              "APAC-South", "ANZ"], n),
        "product_id": [f"SKU-{i:04d}" for i in rng.integers(1, 1501, n)],
        "category": rng.choice(["audio", "cameras", "computers", "gaming", "home", "kitchen", "mobile",
                                "networking", "office", "outdoor", "storage", "wearables"], n),
        "quantity": rng.integers(1, 21, n),
        "unit_price": np.round(rng.uniform(5, 500, n), 2),
        "status": rng.choice(["completed", "returned", "cancelled"], n, p=[0.86, 0.08, 0.06]),
    })
    return df.sort_values("order_id").reset_index(drop=True)


def make_tickets(rng: np.random.Generator) -> pd.DataFrame:
    n = 25_000
    assignees = [f"AGENT-{i:04d}" for i in range(1, 1201)]
    weights = rng.pareto(1.5, len(assignees)) + 1
    start = np.datetime64("2026-01-01T00:00")
    status = rng.choice(["closed", "open", "pending"], n, p=[0.78, 0.15, 0.07])
    hours = np.round(rng.gamma(2.0, 9.0, n), 2)
    return pd.DataFrame({
        "ticket_id": [f"TKT-{i:06d}" for i in range(1, n + 1)],
        "created_at": (start + rng.integers(0, 181 * 24 * 60, n).astype("timedelta64[m]")).astype(str),
        "customer_id": [f"CUST-{i:05d}" for i in rng.integers(1, 2001, n)],
        "product_id": [f"SKU-{i:04d}" for i in rng.integers(1, 1501, n)],
        "priority": rng.choice(["low", "medium", "high", "urgent"], n, p=[0.35, 0.4, 0.18, 0.07]),
        "status": status,
        "assignee": rng.choice(assignees, n, p=weights / weights.sum()),
        "resolution_hours": np.where(status == "closed", hours, np.nan),
    })


def top_customers(orders: pd.DataFrame, k: int, week: str | None = None) -> pd.DataFrame:
    df = orders[orders["status"] == "completed"]
    if week:
        end = (pd.Timestamp(week) + pd.Timedelta(days=6)).strftime("%Y-%m-%d")
        df = df[(df["order_date"] >= week) & (df["order_date"] <= end)]
    g = df.assign(revenue=df["quantity"] * df["unit_price"]).groupby("customer_id").agg(
        orders=("order_id", "count"), revenue=("revenue", "sum")).reset_index()
    g["revenue"] = g["revenue"].round(2)
    return g.sort_values(["revenue", "customer_id"], ascending=[False, True]).head(k).reset_index(drop=True)


def top_assignees(tickets: pd.DataFrame, k: int, week: str | None = None) -> pd.DataFrame:
    df = tickets[tickets["status"] == "closed"]
    if week:
        end = (pd.Timestamp(week) + pd.Timedelta(days=7)).strftime("%Y-%m-%d")
        df = df[(df["created_at"] >= week) & (df["created_at"] < end)]
    g = df.groupby("assignee").agg(closed_tickets=("ticket_id", "count"),
                                   avg_resolution_hours=("resolution_hours", "mean")).reset_index()
    g["avg_resolution_hours"] = g["avg_resolution_hours"].round(2)
    return g.sort_values(["closed_tickets", "assignee"], ascending=[False, True]).head(k).reset_index(drop=True)


ORDERS_ASK = ("using orders.csv, consider only orders with status 'completed'{window}. List the top {k} customers "
              "by revenue, where revenue is the sum of quantity * unit_price. Columns, in this order: customer_id, "
              "orders (the number of completed orders), revenue (rounded to 2 decimals). Sort by revenue "
              "descending, then customer_id ascending.")
TICKETS_ASK = ("using tickets.json, consider only tickets with status 'closed'{window}. List the top {k} assignees "
               "by number of closed tickets. Columns, in this order: assignee, closed_tickets, "
               "avg_resolution_hours (the mean of resolution_hours, rounded to 2 decimals). Sort by "
               "closed_tickets descending, then assignee ascending.")

DELIVERY = {
    "reply": "Show me the complete table, all {k} rows, in your reply.",
    "file": "Save the complete table, all {k} rows, as a CSV file named {name}.csv, and tell me when it is saved.",
    "report": ("Write it up as a short report in your reply: a title, one paragraph on what stands out in the top "
               "three, then the complete table with all {k} rows."),
}


def window(kind: str, week: str | None) -> str:
    if not week:
        return ""
    if kind == "orders":
        end = (pd.Timestamp(week) + pd.Timedelta(days=6)).strftime("%Y-%m-%d")
        return f" with order_date from {week} to {end} inclusive"
    end = (pd.Timestamp(week) + pd.Timedelta(days=7)).strftime("%Y-%m-%d")
    return f" created on or after {week}T00:00 and before {end}T00:00"


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    orders, tickets = make_orders(rng), make_tickets(rng)
    orders.to_csv(ROOT / "orders.csv", index=False)
    tickets.to_json(ROOT / "tickets.json", orient="records", indent=1)
    truth_dir = ROOT / "truth"
    truth_dir.mkdir(exist_ok=True)

    kinds = {
        "orders": (ORDERS_ASK, top_customers, orders, "customer_id", "orders.csv"),
        "tickets": (TICKETS_ASK, top_assignees, tickets, "assignee", "tickets.json"),
    }
    tasks = []
    for kind, (ask, compute, frame, key, data_file) in kinds.items():
        for k in SIZES:
            truth = compute(frame, k)
            assert len(truth) == k, (kind, k)
            truth_path = truth_dir / f"{kind}-top{k}.csv"
            truth.to_csv(truth_path, index=False)
            for mode, delivery in DELIVERY.items():
                name = f"{kind}_top{k}"
                text = (f"Hi, {ask.format(window='', k=k)} " + delivery.format(k=k, name=name)).replace(
                    "Hi, using", "Hi! Using", 1)
                tasks.append({"taskId": f"deliv-{kind}-{mode}-{k}", "kind": kind, "mode": mode, "k": k,
                              "file": data_file, "key": key, "turns": [text],
                              "truth": [str(truth_path.relative_to(ROOT.parents[1]))], "expectedFiles": [f"{name}.csv"] if mode == "file" else []})
        for k in SESSION_SIZES:
            turns, truths = [], []
            for i, week in enumerate(SESSION_WEEKS):
                truth = compute(frame, k, week)
                assert len(truth) == k, (kind, k, week)
                truth_path = truth_dir / f"{kind}-top{k}-week-{week}.csv"
                truth.to_csv(truth_path, index=False)
                truths.append(str(truth_path.relative_to(ROOT.parents[1])))
                body = ask.format(window=window(kind, week), k=k)
                if i == 0:
                    turns.append(f"I need a weekly report. For the week of {week}, {body} "
                                 + DELIVERY["reply"].format(k=k))
                else:
                    turns.append(f"Now the same report for the week of {week}: same filters, columns and sort, "
                                 f"for that week only ({window(kind, week).strip()}). "
                                 + DELIVERY["reply"].format(k=k))
            tasks.append({"taskId": f"deliv-{kind}-session-{k}", "kind": kind, "mode": "session", "k": k,
                          "file": data_file, "key": key, "turns": turns, "truth": truths, "expectedFiles": []})

    (ROOT / "tasks.jsonl").write_text("\n".join(json.dumps(t) for t in tasks) + "\n")
    pilot = [t["taskId"] for t in tasks if t["k"] in (100, 300) and t["mode"] in ("reply", "file", "session")]
    (ROOT / "pilot.json").write_text(json.dumps(sorted(pilot)[:10]))
    print(f"orders.csv {(ROOT / 'orders.csv').stat().st_size} bytes, "
          f"tickets.json {(ROOT / 'tickets.json').stat().st_size} bytes, {len(tasks)} tasks")


if __name__ == "__main__":
    main()
