"""The orders API both arms call: SAM through the stdio MCP server (mcp_server.py),
Deep Agents through native tools wrapping the same functions. Every call returns
the same JSON text on both sides, so result sizes are identical.

Sizes over orders.csv (60k orders): a region and month is ~190 KB, adding a
category ~15 KB, a customer's orders anywhere from ~1 KB to ~1 MB.
"""

import functools
import json
import pathlib

import pandas as pd

ORDERS = pathlib.Path(__file__).resolve().parents[1] / "data" / "deliverables" / "orders.csv"
FIELDS = ["order_id", "order_date", "customer_id", "region", "product_id", "category", "quantity", "unit_price",
          "status"]


@functools.cache
def orders() -> pd.DataFrame:
    return pd.read_csv(ORDERS)


def _payload(df: pd.DataFrame, **query) -> str:
    rows = df[FIELDS].to_dict("records")
    return json.dumps({"query": {k: v for k, v in query.items() if v}, "count": len(rows), "orders": rows})


def list_orders(region: str, month: str, category: str = "", status: str = "") -> str:
    """Orders for one region and month (YYYY-MM), optionally one category and one status
    (completed, returned or cancelled). Returns every matching order as JSON."""
    df = orders()
    df = df[(df["region"] == region) & (df["order_date"].str.startswith(month))]
    if category:
        df = df[df["category"] == category]
    if status:
        df = df[df["status"] == status]
    return _payload(df, region=region, month=month, category=category, status=status)


def customer_orders(customer_id: str) -> str:
    """Every order of one customer, all regions, months and statuses, as JSON."""
    df = orders()
    return _payload(df[df["customer_id"] == customer_id], customer_id=customer_id)
