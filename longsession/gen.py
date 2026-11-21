"""Generate the long-session family: one 40-turn analyst conversation over orders.csv.

Each turn has an exact answer. Early turns build up tables (in the reply or as
saved CSV files); later turns mix in new tables with questions that refer back
to tables and files from many turns earlier, so an agent must either keep its
earlier results reachable or recompute them. What grows over the session is
what each framework keeps in context: the replies, the tool results and the
files it wrote.

  turn types
    table    - top K customers for a region and month, in the reply
    file     - the same, saved as a named CSV
    scalar   - a total or a count for a region/category and month
    recall   - a value from an earlier table or file ("what revenue did it show for X")
    crossref - customers present in two earlier tables, with both revenues

Variants: std (K 50-100) and wide (K 200-300), so history grows at two rates.

  python -m longsession.gen
"""

import json
import pathlib

import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
ORDERS = ROOT / "data" / "deliverables" / "orders.csv"
OUT = ROOT / "data" / "longsession"
SEED = 20261030
TURNS = 40
MONTHS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
MONTH_NAMES = {"2026-01": "January 2026", "2026-02": "February 2026", "2026-03": "March 2026",
               "2026-04": "April 2026", "2026-05": "May 2026", "2026-06": "June 2026"}
REGIONS = ["NA-East", "NA-West", "LATAM", "EMEA-North", "EMEA-South", "APAC-North", "APAC-South", "ANZ"]
CATEGORIES = ["audio", "cameras", "computers", "gaming", "home", "kitchen", "mobile", "networking", "office",
              "outdoor", "storage", "wearables"]
VARIANTS = {"std": (50, 75, 100), "wide": (200, 250, 300)}
# Back-references point at least this many turns back, so the answer sits deep in history.
MIN_DISTANCE = 8
OPENING_TABLES = 10

TABLE_ASK = ("consider only orders with status 'completed', region '{region}' and order_date in {month_name}. "
             "List the top {k} customers by revenue, where revenue is the sum of quantity * unit_price. Columns, "
             "in this order: customer_id, orders (the number of completed orders), revenue (rounded to 2 decimals). "
             "Sort by revenue descending, then customer_id ascending.")
TABLE_REPLY = " Show me the complete table, all {k} rows, in your reply."
TABLE_FILE = " Save the complete table, all {k} rows, as a CSV file named {name}, and tell me when it is saved."


def completed(orders: pd.DataFrame) -> pd.DataFrame:
    df = orders[orders["status"] == "completed"].copy()
    df["month"] = df["order_date"].str[:7]
    df["revenue"] = df["quantity"] * df["unit_price"]
    return df


def top_customers(df: pd.DataFrame, region: str, month: str, k: int) -> pd.DataFrame:
    sub = df[(df["region"] == region) & (df["month"] == month)]
    g = sub.groupby("customer_id").agg(orders=("order_id", "count"), revenue=("revenue", "sum")).reset_index()
    g["revenue"] = g["revenue"].round(2)
    top = g.sort_values(["revenue", "customer_id"], ascending=[False, True]).head(k).reset_index(drop=True)
    assert len(top) == k, (region, month, k, len(g))
    return top


class Session:
    def __init__(self, variant: str, df: pd.DataFrame, rng: np.random.Generator, truth_dir: pathlib.Path):
        self.variant, self.df, self.rng, self.truth_dir = variant, df, rng, truth_dir
        self.ks = VARIANTS[variant]
        self.turns: list[dict] = []
        self.tables: list[dict] = []  # delivered tables: turn, region, month, k, truth frame, file name
        self.used: set[tuple[str, str]] = set()

    def _truth(self, frame: pd.DataFrame, name: str) -> str:
        path = self.truth_dir / f"{self.variant}-{name}.csv"
        frame.to_csv(path, index=False)
        return str(path.relative_to(ROOT))

    def _fresh_pair(self) -> tuple[str, str]:
        while True:
            pair = (REGIONS[self.rng.integers(len(REGIONS))], MONTHS[self.rng.integers(len(MONTHS))])
            if pair not in self.used:
                self.used.add(pair)
                return pair

    def table(self, as_file: bool) -> None:
        region, month = self._fresh_pair()
        k = int(self.ks[self.rng.integers(len(self.ks))])
        frame = top_customers(self.df, region, month, k)
        n = len(self.turns) + 1
        name = f"top{k}_{region.lower()}_{month}.csv" if as_file else None
        ask = TABLE_ASK.format(region=region, month_name=MONTH_NAMES[month], k=k)
        text = ("Next, " if self.turns else "") + ask + (TABLE_FILE.format(k=k, name=name) if as_file
                                                         else TABLE_REPLY.format(k=k))
        truth = self._truth(frame, f"t{n:02d}")
        self.turns.append({"type": "file" if as_file else "table", "text": text, "truth": truth,
                           "file": name, "key": "customer_id"})
        self.tables.append({"turn": n, "region": region, "month": month, "k": k, "frame": frame, "file": name})

    def scalar(self) -> None:
        month = MONTHS[self.rng.integers(len(MONTHS))]
        if self.rng.random() < 0.5:
            region = REGIONS[self.rng.integers(len(REGIONS))]
            sub = self.df[(self.df["region"] == region) & (self.df["month"] == month)]
            value = round(float(sub["revenue"].sum()), 2)
            text = (f"What was the total revenue of completed orders in region '{region}' in "
                    f"{MONTH_NAMES[month]}? Revenue is quantity * unit_price. Give the number rounded to 2 decimals.")
            tol = 0.01
        else:
            cat = CATEGORIES[self.rng.integers(len(CATEGORIES))]
            value = int(((self.df["category"] == cat) & (self.df["month"] == month)).sum())
            text = f"How many completed orders were there in category '{cat}' in {MONTH_NAMES[month]}?"
            tol = 0.0
        self.turns.append({"type": "scalar", "text": text, "expected": value, "tol": tol})

    def _earlier(self, n: int) -> list[dict]:
        return [t for t in self.tables if n - t["turn"] >= MIN_DISTANCE]

    def recall(self) -> bool:
        n = len(self.turns) + 1
        pool = self._earlier(n)
        if not pool:
            return False
        src = pool[self.rng.integers(len(pool))]
        rank = int(self.rng.integers(2, min(src["k"], 40)))
        row = src["frame"].iloc[rank - 1]
        where = (f"the file {src['file']} you saved earlier" if src["file"]
                 else f"the table of the top {src['k']} customers in {src['region']} for "
                      f"{MONTH_NAMES[src['month']]} that you gave me earlier")
        text = (f"Going back to {where}: what revenue does it show for {row['customer_id']}? "
                f"Give the number rounded to 2 decimals.")
        self.turns.append({"type": "recall", "text": text, "expected": float(row["revenue"]), "tol": 0.01,
                           "refTurn": src["turn"], "distance": n - src["turn"]})
        return True

    def crossref(self) -> bool:
        n = len(self.turns) + 1
        pool = self._earlier(n)
        pairs = []
        for i, a in enumerate(pool):
            for b in pool[i + 1:]:
                both = a["frame"].merge(b["frame"], on="customer_id", suffixes=("_first", "_second"))
                if 3 <= len(both) <= 60:
                    pairs.append((a, b, both))
        if not pairs:
            return False
        a, b, both = pairs[self.rng.integers(len(pairs))]

        def describe(t: dict) -> str:
            return (f"the file {t['file']}" if t["file"]
                    else f"the top {t['k']} customers in {t['region']} for {MONTH_NAMES[t['month']]}")

        truth = both[["customer_id", "revenue_first", "revenue_second"]].sort_values("customer_id")
        text = (f"Compare two results from earlier in our conversation: first {describe(a)}, second "
                f"{describe(b)}. List every customer that appears in both, as a table with columns, in this order: "
                f"customer_id, revenue_first (its revenue in the first), revenue_second (its revenue in the "
                f"second). Sort by customer_id ascending.")
        self.turns.append({"type": "crossref", "text": text, "truth": self._truth(truth, f"t{n:02d}"),
                           "key": "customer_id", "refTurns": [a["turn"], b["turn"]],
                           "distance": n - max(a["turn"], b["turn"])})
        return True

    def build(self) -> list[dict]:
        for i in range(OPENING_TABLES):
            self.table(as_file=i % 3 == 2)
        weights = {"table": 0.25, "file": 0.12, "scalar": 0.15, "recall": 0.25, "crossref": 0.23}
        kinds, probs = list(weights), np.array(list(weights.values()))
        while len(self.turns) < TURNS:
            kind = kinds[self.rng.choice(len(kinds), p=probs / probs.sum())]
            if kind == "table":
                self.table(as_file=False)
            elif kind == "file":
                self.table(as_file=True)
            elif kind == "scalar":
                self.scalar()
            elif kind == "recall":
                self.recall() or self.table(as_file=False)
            else:
                self.crossref() or self.table(as_file=False)
        self.turns[0]["text"] = "I'm going to ask you a series of questions about our orders. First, " + \
            self.turns[0]["text"]
        return self.turns


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    truth_dir = OUT / "truth"
    truth_dir.mkdir(exist_ok=True)
    df = completed(pd.read_csv(ORDERS))
    tasks = []
    for variant in VARIANTS:
        rng = np.random.default_rng([SEED, list(VARIANTS).index(variant)])
        turns = Session(variant, df, rng, truth_dir).build()
        tasks.append({"taskId": f"long-orders-{variant}-{TURNS}", "mode": "longsession", "file": "orders.csv",
                      "key": "customer_id", "turns": [t["text"] for t in turns],
                      "turnSpecs": [{k: v for k, v in t.items() if k != "text"} for t in turns]})
    (OUT / "tasks.jsonl").write_text("\n".join(json.dumps(t) for t in tasks) + "\n")
    for t in tasks:
        kinds = [s["type"] for s in t["turnSpecs"]]
        print(t["taskId"], {k: kinds.count(k) for k in sorted(set(kinds))})


if __name__ == "__main__":
    main()
