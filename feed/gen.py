"""Generate the event-feed family: an always-on monitor over one day of operations events.

Eight days of e-commerce operations events (7 days of history, then the monitored
day). Every hour of the monitored day is one heartbeat: the monitor checks that
hour's events and reports the ones a rule says need a notification. About 2% of
events need one, so most heartbeats should report little or nothing. Three rules
need history (earlier complaints, an earlier failed payment, recent orders of a
sku) and one needs judgment (a complaint threatening to cancel, sue or charge back).

  python -m feed.gen

Writes data/feed/events.csv (every event, for the workflow and pipeline arms),
data/feed/events.jsonl (the event store the list_events API serves) and
data/feed/tasks.jsonl (the heartbeats and their expected notifications).
"""

import json
import pathlib
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "feed"
SEED = 20261132  # every rule fires at least 3 times on the monitored day
START = datetime(2026, 10, 5, tzinfo=timezone.utc)
DAY = datetime(2026, 10, 12, tzinfo=timezone.utc)
END = DAY + timedelta(days=1)
N_CUSTOMERS = 400
N_SKUS = 120
REGIONS = ["NA-East", "NA-West", "EMEA", "APAC", "LATAM"]
CARRIERS = ["UPS", "FedEx", "DHL", "USPS"]
FAIL_REASONS = ["card_declined", "insufficient_funds", "expired_card", "processor_timeout", "fraud_check"]
WAREHOUSES = ["WH-ATL", "WH-RNO", "WH-AMS", "WH-SIN"]
# Orders per hour of day (UTC), before noise.
HOURLY = [8, 6, 5, 5, 6, 9, 14, 20, 26, 30, 32, 33, 32, 31, 30, 29, 28, 27, 25, 22, 19, 16, 13, 10]

ESCALATION_TEXTS = [
    "This is the third time my order has arrived broken. If it is not sorted out this week I am cancelling my account.",
    "I was charged twice for the same order. Refund the duplicate charge or I will dispute it with my bank.",
    "Nobody has answered my emails for ten days. I have contacted a lawyer and will be taking legal action.",
    "Your support agent hung up on me. Unless someone calls me back today I am closing my account for good.",
    "The refund you promised never arrived. I have already called my card issuer to file a chargeback.",
    "I want out. Cancel my subscription now, I am done with this service after the way I was treated.",
    "You billed me for items I never received. My attorney will be in touch about this.",
    "Fix the charge on my card by Friday or I am reporting it to my bank as an unauthorized transaction and disputing it.",
    "After this delay I see no reason to stay. Expect my account cancellation request tomorrow if nothing changes.",
    "I am preparing a small claims case over the damaged furniture. Consider this my notice.",
    "Third wrong item in a row. I am cancelling my membership unless I get a manager on the phone.",
    "The charge for order cancellation was never reversed. I have opened a dispute with my credit card company.",
]
ORDINARY_TEXTS = [
    "My package arrived two days late and the box was crushed. The item inside seems fine.",
    "The color of the jacket is different from the photos on the site. Not happy with it.",
    "Delivery driver left the parcel in the rain. Please ask them to use the porch next time.",
    "I received the wrong size. Can someone help me swap it for a medium?",
    "The tracking page has said 'in transit' for four days with no update.",
    "Support took a long time to reply, but the agent was polite. Still waiting for a fix.",
    "The blender is louder than the description suggested. Disappointed with the quality.",
    "My discount code did not apply at checkout even though it was still valid.",
    "The instructions that came with the shelf were missing two steps. Took me an hour.",
    "Item was out of stock after I paid, and I only found out from the email a day later.",
    "I do not want to cancel anything, I just want the missing charger sent to me.",
    "Packaging used far too much plastic. Please consider something more sustainable.",
    "The app logged me out three times while I was trying to track my order.",
    "One of the four glasses was chipped. A replacement for that one would be enough.",
    "The courier marked the parcel as delivered an hour before it actually arrived.",
    "Your website charged shipping on an order that should have shipped free.",
    "The headphones crackle on the left side after a week of use.",
    "I asked to change the delivery address and the change was not applied.",
]


def iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def build(rng: np.random.Generator) -> pd.DataFrame:
    customers = [f"C{i:04d}" for i in range(1, N_CUSTOMERS + 1)]
    tier = {c: ("priority" if rng.random() < 0.15 else "standard") for c in customers}
    region = {c: REGIONS[rng.integers(len(REGIONS))] for c in customers}
    skus = [f"SKU-{i:03d}" for i in range(1, N_SKUS + 1)]
    # A few skus sell far more than the rest, so low stock on them is urgent.
    sku_weight = rng.pareto(1.2, N_SKUS) + 0.2
    sku_weight /= sku_weight.sum()
    stock = {s: int(rng.integers(20, 60)) for s in skus}
    # A few customers complain repeatedly: they drive the third-complaint rule.
    angry = list(rng.choice(customers, 14, replace=False))
    events: list[dict] = []
    order_n = 0

    def add(t: datetime, kind: str, **fields) -> None:
        if t < END:
            events.append({"ts": t, "type": kind, **fields})

    hours = int((END - START).total_seconds() // 3600)
    for h in range(hours):
        base = START + timedelta(hours=h)
        n_orders = rng.poisson(HOURLY[base.hour])
        for _ in range(n_orders):
            order_n += 1
            t = base + timedelta(seconds=int(rng.integers(3600)))
            cust = customers[rng.integers(N_CUSTOMERS)]
            sku = skus[rng.choice(N_SKUS, p=sku_weight)]
            amount = round(float(np.exp(rng.normal(5.1, 0.9))), 2)
            oid = f"O{order_n:06d}"
            who = {"customer_id": cust, "customer_tier": tier[cust], "region": region[cust]}
            add(t, "order_placed", order_id=oid, sku=sku, amount=amount, **who)
            stock[sku] -= 1
            if stock[sku] in (10, 5):
                add(t + timedelta(minutes=int(rng.integers(1, 20))), "inventory_low", sku=sku,
                    stock=stock[sku], warehouse=WAREHOUSES[rng.integers(len(WAREHOUSES))])
            if stock[sku] <= 3:
                stock[sku] += int(rng.integers(30, 60))
            pt = t + timedelta(minutes=int(rng.integers(1, 15)))
            # High-value orders fail the fraud check more often.
            if rng.random() < (0.10 + (0.25 if amount >= 800 else 0.0)):
                add(pt, "payment_failed", order_id=oid, amount=amount,
                    reason=FAIL_REASONS[rng.integers(len(FAIL_REASONS))], **who)
                rt = pt + timedelta(minutes=int(rng.integers(30, 600)))
                if rng.random() < 0.12:
                    add(rt, "payment_failed", order_id=oid, amount=amount,
                        reason=FAIL_REASONS[rng.integers(len(FAIL_REASONS))], **who)
                    continue
                add(rt, "payment_succeeded", order_id=oid, amount=amount, **who)
                pt = rt
            else:
                add(pt, "payment_succeeded", order_id=oid, amount=amount, **who)
            st = pt + timedelta(hours=int(rng.integers(20, 60)))
            if rng.random() < 0.08:
                delay = int(rng.choice([12, 18, 24, 30, 36, 48, 54, 60, 72, 96]))
                add(st, "shipment_delayed", order_id=oid, delay_hours=delay,
                    carrier=CARRIERS[rng.integers(len(CARRIERS))], **who)
                st = st + timedelta(hours=delay)
            add(st, "shipment_delivered", order_id=oid, carrier=CARRIERS[rng.integers(len(CARRIERS))], **who)
            if rng.random() < 0.06:
                share = float(rng.choice([0.5, 1.0, 1.0]))
                add(st + timedelta(hours=int(rng.integers(2, 72))), "refund_requested", order_id=oid,
                    amount=round(amount * share, 2), **who)
        for _ in range(rng.poisson(1.5)):
            cust = angry[rng.integers(len(angry))] if rng.random() < 0.25 else customers[rng.integers(N_CUSTOMERS)]
            escalation = rng.random() < 0.22
            pool = ESCALATION_TEXTS if escalation else ORDINARY_TEXTS
            add(base + timedelta(seconds=int(rng.integers(3600))), "complaint_filed", text=pool[rng.integers(len(pool))],
                escalation=escalation, customer_id=cust, customer_tier=tier[cust], region=region[cust])

    df = pd.DataFrame(events).sort_values("ts", kind="stable").reset_index(drop=True)
    df.insert(0, "event_id", [f"EV{i:06d}" for i in range(1, len(df) + 1)])
    return df


def notifications(df: pd.DataFrame) -> dict[str, list[str]]:
    """Every monitored-day event that needs a notification, with every rule that applies."""
    out: dict[str, list[str]] = {}
    day = df[df["ts"] >= DAY]
    complaints = df[df["type"] == "complaint_filed"]
    failures = df[df["type"] == "payment_failed"]
    placed = df[df["type"] == "order_placed"]
    for e in day.itertuples():
        rules = []
        if e.type == "payment_failed" and e.amount >= 1000:
            rules.append("R1")
        if e.type == "shipment_delayed" and e.delay_hours >= 48 and e.customer_tier == "priority":
            rules.append("R2")
        if e.type == "refund_requested" and e.amount >= 500:
            rules.append("R3")
        if e.type == "complaint_filed":
            mine = complaints[(complaints["customer_id"] == e.customer_id)
                              & (complaints["ts"] > e.ts - timedelta(days=7)) & (complaints["ts"] <= e.ts)]
            if len(mine) >= 3:
                rules.append("R4")
        if e.type == "payment_failed" and ((failures["order_id"] == e.order_id) & (failures["ts"] < e.ts)).any():
            rules.append("R5")
        if e.type == "inventory_low" and e.stock <= 5:
            recent = placed[(placed["sku"] == e.sku) & (placed["ts"] > e.ts - timedelta(hours=24))
                            & (placed["ts"] <= e.ts)]
            if len(recent) >= 3:
                rules.append("R6")
        if e.type == "complaint_filed" and e.escalation:
            rules.append("R7")
        if rules:
            out[e.event_id] = rules
    return out


def heartbeat_text(start: datetime, end: datetime) -> str:
    return (f"Heartbeat {iso(end)}. Check the event feed for events from {iso(start)} (inclusive) to {iso(end)} "
            "(exclusive) and report the ones that need a notification under your monitoring rules. Reply with only "
            'a JSON object: {"notifications": [{"event_id": "...", "rule": "R1", "message": "one sentence for the '
            'account team"}]}. Use an empty list when nothing in this window needs attention.')


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    df = build(np.random.default_rng(SEED))
    truth = notifications(df)
    store = df.drop(columns=["escalation"]).copy()
    store["ts"] = store["ts"].map(iso)
    records = [{k: v for k, v in r.items() if not (isinstance(v, float) and np.isnan(v))}
               for r in store.to_dict("records")]
    for r in records:
        for k in ("delay_hours", "stock"):
            if k in r:
                r[k] = int(r[k])
    (OUT / "events.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    store.to_csv(OUT / "events.csv", index=False)

    ts = df["ts"]
    turns, specs, inputs = [], [], []
    for h in range(24):
        start, end = DAY + timedelta(hours=h), DAY + timedelta(hours=h + 1)
        window = df[(ts >= start) & (ts < end)]
        expected = {eid: truth[eid] for eid in window["event_id"] if eid in truth}
        turns.append(heartbeat_text(start, end))
        specs.append({"start": iso(start), "end": iso(end), "events": len(window), "expected": expected})
        inputs.append({"window_start": iso(start), "window_end": iso(end)})
    task = {"taskId": "feed-day", "mode": "feed", "turns": turns, "turnSpecs": specs, "workflowInputs": inputs}
    (OUT / "tasks.jsonl").write_text(json.dumps(task) + "\n")

    day = df[ts >= DAY]
    by_rule: dict[str, int] = {}
    for rules in truth.values():
        for r in rules:
            by_rule[r] = by_rule.get(r, 0) + 1
    quiet = sum(1 for s in specs if not s["expected"])
    print(f"{len(df)} events ({len(day)} on the monitored day), {len(truth)} notifications "
          f"({len(truth) / len(day):.1%}), by rule {dict(sorted(by_rule.items()))}, {quiet}/24 quiet heartbeats, "
          f"day by type {day['type'].value_counts().to_dict()}")


if __name__ == "__main__":
    main()
