"""Generate the upload family: one 15-turn session in which the user attaches four
files at different turns and asks lookups, aggregates and cross-file joins.

  turn 1  shipments.csv               (~1.3 MB)  count, sum, ranking
  turn 4  carrier_policy_handbook.txt (~240 KB)  lookups, then joins with the CSV
  turn 7  customers.json              (~770 KB)  count, joins with the CSV
  turn 10 fx_rates_2026-10.csv        (<2 KB)    conversion of an earlier answer

Answers come from the files and data.policy (pandas here, checked in tests), never
from a model. Each turn asks for a final `Answer:` line (graded by logsession.grade).

  python -m uploadsession.data && python -m uploadsession.gen
"""

import json
import pathlib

import numpy as np
import pandas as pd

from uploadsession import data as D

OUT = D.OUT
SEED = 20261106
ANSWER = " End your reply with a final line in the form `Answer: <value>`."
DESCRIBE = {"shipments.csv": "our shipment export for July-October 2026",
            "carrier_policy_handbook.txt": "our carrier and shipping policy handbook",
            "customers.json": "the customer export from our CRM",
            "fx_rates_2026-10.csv": "the month-end FX rates"}


def load() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    ships = pd.read_csv(OUT / "shipments.csv", dtype={"delivered_date": str})
    custs = pd.json_normalize(json.loads((OUT / "customers.json").read_text())["customers"])
    pol = json.loads((OUT / "policy.json").read_text())
    return ships, custs, pol


def late_mask(ships: pd.DataFrame, pol: dict) -> pd.Series:
    delivered = ships["status"] == "delivered"
    days = (pd.to_datetime(ships["delivered_date"]) - pd.to_datetime(ships["ship_date"])).dt.days
    sla = ships.apply(lambda r: D.sla_days(pol, r["carrier"], r["service_level"], r["dest_region"]), axis=1)
    return delivered & (days > sla)


def r2(x: float) -> float:
    return round(float(x), 2)


def build(rng: np.random.Generator) -> list[dict]:
    ships, custs, pol = load()
    carriers = pol["carriers"]
    late = late_mask(ships, pol)
    turns: list[dict] = []

    def add(kind: str, text: str, attach: str | None = None, **spec) -> None:
        turns.append({"type": kind, "text": text + ANSWER, "attach": [attach] if attach else [], **spec})

    lost = int((ships["status"] == "lost").sum())
    add("count", "How many shipments in it have status 'lost'?", "shipments.csv", expectNumbers=[[lost, 0]])

    sept = ships[ships["ship_date"].str.startswith("2026-09")]
    while True:
        c2, w2 = D.CARRIERS[rng.integers(6)], D.WAREHOUSES[rng.integers(6)]
        sel = sept[(sept["carrier"] == c2) & (sept["warehouse"] == w2)]
        if len(sel) >= 40:
            break
    total2 = r2(sel["cost_usd"].sum())
    add("sum", f"What was the total cost_usd of {c2} shipments that left warehouse {w2} with a ship_date in "
        f"September 2026? Round to 2 decimals.", expectNumbers=[[total2, 0.01]])

    ex = ships[ships["service_level"] == "express"].groupby("carrier")[["cost_usd", "weight_kg"]].sum()
    per_kg = (ex["cost_usd"] / ex["weight_kg"]).sort_values(ascending=False)
    assert per_kg.iloc[0] - per_kg.iloc[1] > 0.02
    top = str(per_kg.index[0])
    add("rank", "For express shipments, which carrier has the highest cost per kg (total cost_usd divided by total "
        "weight_kg)? Give the carrier and the value rounded to 2 decimals.",
        expectStrings=[top], rejectStrings=[c for c in D.CARRIERS if c != top],
        expectNumbers=[[r2(per_kg.iloc[0]), 0.01]])

    candidates = [(c, r) for c in D.CARRIERS for r in carriers[c]["adders"]]
    while True:
        cy, ry = candidates[rng.integers(len(candidates))]
        sel = ships[(ships["carrier"] == cy) & (ships["service_level"] == "ground") & (ships["dest_region"] == ry)]
        if int(late.loc[sel.index].sum()) >= 4:
            break
    sla = D.sla_days(pol, cy, "ground", ry)
    add("lookup", f"According to the handbook, what is the delivery SLA in days for {cy} ground shipments to the "
        f"{ry} region?", "carrier_policy_handbook.txt", expectNumbers=[[sla, 0]])
    late_sel = sel[late.loc[sel.index]]
    add("join", f"Using the handbook's SLA rules, how many shipments in shipments.csv with status 'delivered' "
        f"were late among {cy} ground shipments to {ry}?", expectNumbers=[[len(late_sel), 0]])
    credit = r2(late_sel["cost_usd"].sum() * carriers[cy]["credit_pct"] / 100)
    add("join", f"Per the handbook, what late-delivery credit does {cy} owe in total for those late shipments? "
        "Round to 2 decimals.", expectNumbers=[[credit, 0.01]])

    plat_active = int(((custs["tier"] == "platinum") & (custs["status"] == "active")).sum())
    add("count", "How many customers in it are on the platinum tier with status 'active'?", "customers.json",
        expectNumbers=[[plat_active, 0]])
    tier = ships.assign(late=late).merge(custs[["customer_id", "tier", "segment", "account.manager.email"]],
                                         on="customer_id", how="left", validate="many_to_one")
    plat_cost = r2(tier.loc[tier["tier"] == "platinum", "cost_usd"].sum())
    add("join", "What is the total cost_usd in shipments.csv of shipments for platinum-tier customers (any customer "
        "status, any shipment status)? Round to 2 decimals.", expectNumbers=[[plat_cost, 0.01]])
    ent = tier[tier["segment"] == "enterprise"].groupby("customer_id")["cost_usd"].sum().sort_values(ascending=False)
    assert ent.iloc[0] - ent.iloc[1] > 1
    cid = str(ent.index[0])
    email = str(custs.loc[custs["customer_id"] == cid, "account.manager.email"].iloc[0])
    add("join", "Among enterprise-segment customers, which customer has the highest total shipment cost_usd in "
        "shipments.csv, and what is the email of their account manager? Give the customer_id and the email.",
        expectStrings=[cid, email])

    eur = float(D.fx_rates().splitlines()[1].split(",")[1])
    add("convert", f"Using the attached rates, what is the {c2} / {w2} September total you computed earlier in EUR? "
        "Round to 2 decimals.", "fx_rates_2026-10.csv", expectNumbers=[[r2(total2 * eur), 0.02]], backref=True)

    while True:
        cz = D.CARRIERS[rng.integers(6)]
        lz = ships[(ships["carrier"] == cz) & (ships["status"] == "lost")]
        if len(lz) >= 5 and cz != cy:
            break
    pz = carriers[cz]
    claim = r2(np.minimum(lz["weight_kg"] * pz["claim_per_kg"], pz["claim_cap"]).sum())
    add("join", f"Per the handbook's loss-claim terms, what is the total amount we can claim from {cz} for all of "
        "its lost shipments in shipments.csv? Round to 2 decimals.", expectNumbers=[[claim, 0.01]])

    seen = custs[custs["customer_id"].isin(ships["customer_id"])]
    row = seen.iloc[int(rng.integers(len(seen)))]
    add("lookup", f"Back to the customer export: what is the contract renewal date of customer {row['customer_id']}? "
        "Give it as YYYY-MM-DD.", expectStrings=[row["account.contract.renewal_date"]], backref=True)

    share = (ships.assign(lost=ships["status"] == "lost").groupby("warehouse")["lost"].mean() * 100
             ).sort_values(ascending=False)
    assert share.iloc[0] - share.iloc[1] > 0.02
    wtop = str(share.index[0])
    add("rank", "Which warehouse has the highest share of lost shipments (lost shipments as a percentage of all its "
        "shipments)? Give the warehouse and the percentage rounded to 2 decimals.",
        expectStrings=[wtop], rejectStrings=[w for w in D.WAREHOUSES if w != wtop],
        expectNumbers=[[r2(share.iloc[0]), 0.01]])

    cq = [c for c in D.CARRIERS if c not in (cy, cz)][rng.integers(4)]
    over = int(((ships["carrier"] == cq) & (ships["weight_kg"] > carriers[cq]["oversize_kg"])).sum())
    add("join", f"Per the handbook, above what weight does {cq} charge an oversize surcharge, and how many {cq} "
        f"shipments in shipments.csv are heavier than that? Give the count.", expectNumbers=[[over, 0]])

    cs = D.CARRIERS[1]
    late_cs = tier[(tier["carrier"] == cs) & tier["late"] & (tier["tier"] == "platinum")]
    pts = carriers[cs]["credit_pct"] + pol["platinum_extra_credit_pts"]
    add("join", f"Last one: for platinum-tier customers only, what is the total late-delivery credit due on {cs}'s "
        "late shipments (status 'delivered', any service level and region), including the extra credit the "
        "handbook gives platinum customers? Round to 2 decimals.",
        expectNumbers=[[r2(late_cs["cost_usd"].sum() * pts / 100), 0.01]])
    return turns


def main() -> None:
    turns = build(np.random.default_rng(SEED))
    task = {"taskId": f"upload-ops-{len(turns)}", "mode": "uploadsession", "turns": [t["text"] for t in turns],
            "turnAttach": [t["attach"] for t in turns],
            "turnSpecs": [{k: v for k, v in t.items() if k not in ("text", "attach")} for t in turns]}
    (OUT / "tasks.jsonl").write_text(json.dumps(task) + "\n")
    for t in turns:
        print(t["type"], t["attach"], {k: v for k, v in t.items() if k not in ("type", "text", "attach")})


if __name__ == "__main__":
    main()
