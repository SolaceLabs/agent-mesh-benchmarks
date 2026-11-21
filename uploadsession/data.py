"""Seeded files for the upload family: a shipment export (CSV, ~1.4 MB), a carrier
policy handbook (plain text, ~250 KB), a CRM customer export (JSON, ~700 KB) and a
small FX-rate file (CSV, under 2 KB, below SAM's 2,048-byte inline limit).

The handbook's facts (SLA days, regional adders, late credits, claim caps,
oversize thresholds) are in `POLICY`; the generator answers questions from it and
from the files, never from the prose, and a test checks the prose states them.

  python -m uploadsession.data
"""

import datetime as dt
import json
import pathlib

import numpy as np
import pandas as pd

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "uploadsession"
SEED = 20261105
CARRIERS = ["Northwind Freight", "SwiftShip", "ParcelPro", "BlueLine Logistics", "Meridian Express", "TerraCargo"]
REGIONS = ["Northeast", "Southeast", "Midwest", "South Central", "Mountain", "Pacific", "Alaska-Hawaii"]
LEVELS = ["ground", "express", "overnight"]
WAREHOUSES = ["ATL-1", "DFW-2", "RNO-1", "CMH-3", "PDX-1", "EWR-2"]
TIERS = ["bronze", "silver", "gold", "platinum"]
SEGMENTS = ["smb", "mid-market", "enterprise"]
N_CUSTOMERS = 1000
N_SHIPMENTS = 11000
FIRST_DAY = dt.date(2026, 7, 1)
DAYS = 123  # through 2026-10-31


def policy(rng: np.random.Generator) -> dict:
    out = {}
    for c in CARRIERS:
        adders = {r: int(rng.integers(1, 4)) for r in rng.choice(REGIONS, 2, replace=False)}
        out[c] = {
            "sla": {"ground": int(rng.integers(3, 7)), "express": int(rng.integers(2, 4)), "overnight": 1},
            "adders": adders,
            "credit_pct": float(rng.choice([5, 7.5, 10, 12.5, 15, 20])),
            "claim_per_kg": float(rng.choice([8, 10, 12, 15, 20, 25])),
            "claim_cap": int(rng.choice([150, 200, 250, 300, 400, 500])),
            "oversize_kg": int(rng.choice([30, 35, 40, 45])),
            "oversize_fee": float(rng.choice([18, 22.5, 25, 30, 35])),
            "fuel_pct": float(rng.choice([6.5, 7, 8.25, 9, 11.5])),
            # superseded values, printed only in the revision history
            "old_ground": int(rng.integers(3, 7)), "old_credit": float(rng.choice([4, 6, 8, 9, 11])),
        }
    return {"carriers": out, "platinum_extra_credit_pts": 5}


def sla_days(pol: dict, carrier: str, level: str, region: str) -> int:
    c = pol["carriers"][carrier]
    return c["sla"][level] + c["adders"].get(region, 0)


# ---------------------------------------------------------------- customers.json

FIRST = ["Avery", "Jordan", "Riley", "Morgan", "Casey", "Quinn", "Taylor", "Harper", "Rowan", "Emerson", "Sage",
         "Parker", "Reese", "Finley", "Dakota", "Hayden", "Logan", "Kendall", "Skyler", "Blair"]
LAST = ["Nguyen", "Okafor", "Silva", "Kowalski", "Haddad", "Lindqvist", "Moreau", "Tanaka", "Brennan", "Castillo",
        "Fischer", "Abara", "Novak", "Rahman", "Duarte", "Varga", "Holm", "Ibsen", "Pereira", "Walsh"]
WORD1 = ["Blue", "Granite", "Summit", "Harbor", "Cedar", "Northgate", "Iron", "Maple", "Silver", "Prairie",
         "Atlas", "Beacon", "Copper", "Delta", "Evergreen", "Falcon", "Golden", "Highland", "Juniper", "Keystone"]
WORD2 = ["Supply", "Outfitters", "Home Goods", "Electronics", "Health", "Foods", "Industrial", "Pet Care",
         "Apparel", "Labs", "Hardware", "Cycles", "Books", "Studios", "Garden", "Medical", "Toys", "Kitchen"]
SUFFIX = ["Inc.", "LLC", "Co.", "Group", "Corp.", "Ltd."]
STREETS = ["Main St", "Oak Ave", "Market St", "Industrial Pkwy", "Commerce Dr", "Lakeview Rd", "Pine St",
           "Harbor Blvd", "Mill Rd", "Center St"]
CITIES = {"Northeast": ["Boston, MA", "Hartford, CT", "Newark, NJ"], "Southeast": ["Atlanta, GA", "Charlotte, NC"],
          "Midwest": ["Columbus, OH", "Chicago, IL", "Omaha, NE"], "South Central": ["Dallas, TX", "Tulsa, OK"],
          "Mountain": ["Denver, CO", "Boise, ID", "Salt Lake City, UT"], "Pacific": ["Portland, OR", "Fresno, CA"],
          "Alaska-Hawaii": ["Anchorage, AK", "Honolulu, HI"]}


def customers(rng: np.random.Generator) -> list[dict]:
    managers = [(f"{FIRST[i]} {LAST[(i * 7) % len(LAST)]}",
                 f"{FIRST[i].lower()}.{LAST[(i * 7) % len(LAST)].lower()}@acme-logistics.example") for i in range(18)]
    out = []
    for i in range(N_CUSTOMERS):
        cid = f"C-{10001 + i}"
        region = REGIONS[rng.choice(len(REGIONS), p=[.2, .18, .2, .14, .1, .13, .05])]
        tier = TIERS[rng.choice(4, p=[.4, .3, .2, .1])]
        start = FIRST_DAY - dt.timedelta(days=int(rng.integers(30, 1400)))
        renewal = dt.date(2026, 11, 1) + dt.timedelta(days=int(rng.integers(0, 540)))
        name = f"{WORD1[rng.integers(len(WORD1))]} {WORD2[rng.integers(len(WORD2))]} {SUFFIX[rng.integers(len(SUFFIX))]}"
        mgr = managers[rng.integers(len(managers))]
        contacts = []
        for _ in range(int(rng.integers(1, 4))):
            f, l = FIRST[rng.integers(len(FIRST))], LAST[rng.integers(len(LAST))]
            contacts.append({"name": f"{f} {l}", "email": f"{f[0].lower()}{l.lower()}@{cid.lower()}.example.com",
                             "role": ["buyer", "ap", "logistics", "owner"][rng.integers(4)],
                             "phone": f"+1-555-{int(rng.integers(100, 999))}-{int(rng.integers(1000, 9999))}"})
        city = CITIES[region][rng.integers(len(CITIES[region]))]
        out.append({
            "customer_id": cid, "name": name, "tier": tier,
            "status": ["active", "active", "active", "active", "suspended", "churned"][rng.integers(6)],
            "segment": SEGMENTS[rng.choice(3, p=[.55, .3, .15])], "region": region,
            "account": {"manager": {"name": mgr[0], "email": mgr[1]},
                        "contract": {"start_date": start.isoformat(), "renewal_date": renewal.isoformat(),
                                     "discount_pct": float(rng.choice([0, 2.5, 5, 7.5, 10]))},
                        "credit_limit_usd": int(rng.choice([5000, 10000, 25000, 50000, 100000]))},
            "contacts": contacts,
            "addresses": [{"type": "billing", "line1": f"{int(rng.integers(10, 9999))} {STREETS[rng.integers(10)]}",
                           "city": city, "postal_code": f"{int(rng.integers(10000, 99999))}"}],
            "tags": sorted({["net30", "edi", "priority", "seasonal", "hazmat-cleared", "key-account"][j]
                            for j in rng.choice(6, int(rng.integers(0, 3)), replace=False)}),
            "created_at": f"{start.isoformat()}T{int(rng.integers(0, 24)):02d}:{int(rng.integers(0, 60)):02d}:00Z",
        })
    return out


# ---------------------------------------------------------------- shipments.csv

def shipments(rng: np.random.Generator, pol: dict, custs: list[dict]) -> pd.DataFrame:
    weights = rng.gamma(0.6, 1.0, len(custs))
    weights /= weights.sum()
    reliability = {c: float(rng.uniform(0.04, 0.22)) for c in CARRIERS}
    base_rate = {c: float(rng.uniform(0.9, 1.6)) for c in CARRIERS}
    rows = []
    for i in range(N_SHIPMENTS):
        cust = custs[rng.choice(len(custs), p=weights)]
        carrier = CARRIERS[rng.choice(6, p=[.2, .22, .18, .14, .14, .12])]
        level = LEVELS[rng.choice(3, p=[.62, .28, .10])]
        region = cust["region"] if rng.random() < 0.7 else REGIONS[rng.integers(len(REGIONS))]
        ship = FIRST_DAY + dt.timedelta(days=int(rng.integers(0, DAYS)))
        weight = round(float(min(80.0, rng.gamma(1.6, 6.0) + 0.2)), 2)
        mult = {"ground": 1.0, "express": 1.9, "overnight": 3.4}[level]
        cost = round(float((6 + weight * base_rate[carrier]) * mult * rng.uniform(0.9, 1.15)), 2)
        status = ["delivered", "in_transit", "lost", "damaged", "returned"][
            rng.choice(5, p=[.885, .04, .015, .025, .035])]
        warehouse = WAREHOUSES[rng.integers(len(WAREHOUSES))]
        if warehouse == "RNO-1" and status == "delivered" and rng.random() < 0.012:
            status = "lost"  # a conveyor fault at RNO-1 doubles its loss rate
        if ship > dt.date(2026, 10, 24) and status == "delivered" and rng.random() < 0.5:
            status = "in_transit"
        delivered = ""
        if status in ("delivered", "damaged", "returned"):
            sla = sla_days(pol, carrier, level, region)
            late = rng.random() < reliability[carrier]
            days = sla + int(rng.integers(1, 5)) if late else max(1, sla - int(rng.integers(0, 3)))
            delivered = (ship + dt.timedelta(days=days)).isoformat()
        rows.append({"shipment_id": f"SHP-{260001 + i}", "order_ref": f"ORD-{int(rng.integers(10**6, 10**7))}",
                     "customer_id": cust["customer_id"], "warehouse": warehouse,
                     "carrier": carrier, "service_level": level, "dest_region": region,
                     "ship_date": ship.isoformat(), "delivered_date": delivered, "weight_kg": weight,
                     "declared_value_usd": round(float(rng.uniform(20, 2500)), 2), "cost_usd": cost,
                     "status": status})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- handbook

SENT = [
    "Operators must record the {thing} in the {system} before the end of the shift.",
    "The {role} reviews {thing} exceptions weekly and escalates unresolved items to the {role2}.",
    "Where a {thing} conflicts with a carrier's published tariff, this handbook takes precedence unless the "
    "carrier agreement states otherwise.",
    "All {thing} records are retained for {n} months and are available to auditors on request.",
    "A {role} may approve a deviation of up to {n} percent; larger deviations require sign-off by the {role2}.",
    "Do not reuse a {thing} label once a shipment has been tendered to the carrier.",
    "The {system} sends an alert to the {role} when a {thing} has been open for more than {n} hours.",
    "Each warehouse keeps a printed copy of this section at the dispatch desk.",
    "Training on {thing} handling is refreshed every {n} months for all dock staff.",
    "If the {system} is unavailable, record the {thing} on form LG-{n} and enter it within one business day.",
    "The {role2} owns this procedure and reviews it at least once a year.",
    "Carriers are notified of a disputed {thing} in writing within {n} calendar days.",
]
THINGS = ["pallet count", "bill of lading", "proof of delivery", "dock appointment", "weight ticket",
          "seal number", "pickup confirmation", "exception report", "rate confirmation", "packing list"]
SYSTEMS = ["warehouse management system", "transport management system", "carrier portal", "claims tracker"]
ROLES = ["shift lead", "dispatch coordinator", "logistics analyst", "carrier manager", "warehouse manager",
         "claims specialist", "compliance officer", "director of logistics"]


def prose(rng: np.random.Generator, n: int) -> str:
    out = []
    for _ in range(n):
        s = SENT[rng.integers(len(SENT))]
        out.append(s.format(thing=THINGS[rng.integers(len(THINGS))], system=SYSTEMS[rng.integers(len(SYSTEMS))],
                            role=ROLES[rng.integers(len(ROLES))], role2=ROLES[rng.integers(len(ROLES))],
                            n=int(rng.integers(2, 48))))
    return " ".join(out)


def handbook(rng: np.random.Generator, pol: dict) -> str:
    L = ["ACME LOGISTICS - CARRIER AND SHIPPING POLICY HANDBOOK", "Version 7.3, effective 2026-07-01",
         "Owner: Director of Logistics. Internal use only.", ""]

    def section(title: str, paras: int, sentences: int = 6) -> None:
        L.append(title)
        L.append("")
        for _ in range(paras):
            L.append(prose(rng, sentences))
            L.append("")

    section("1. PURPOSE AND SCOPE", 6)
    section("2. DEFINITIONS AND CONVENTIONS", 4)
    L += ["2.9 Delivery time. The delivery time of a shipment is the number of calendar days from its ship date "
          "to its delivered date. A shipment is late when its delivery time exceeds the delivery SLA that applies "
          "to it (section 3.x.3 plus any regional adjustment in section 3.x.4).", ""]
    section("2.10 Record keeping", 5)
    for k, c in enumerate(CARRIERS, start=1):
        p = pol["carriers"][c]
        L.append(f"3.{k} CARRIER AGREEMENT: {c.upper()}")
        L.append("")
        section(f"3.{k}.1 Overview", 4)
        section(f"3.{k}.2 Pickup and tender", 3)
        L.append(f"3.{k}.3 Delivery SLA. {c} commits to the following delivery SLAs, in calendar days from ship date:")
        for lv in LEVELS:
            L.append(f"    - {lv}: {p['sla'][lv]} day{'s' if p['sla'][lv] > 1 else ''}")
        L.append("")
        adders = "; ".join(f"{r}: add {d} day{'s' if d > 1 else ''}" for r, d in p["adders"].items())
        L.append(f"3.{k}.4 Regional adjustments. For deliveries to the following destination regions the SLA in "
                 f"3.{k}.3 is extended, for every service level: {adders}. All other regions use the SLA as stated.")
        L.append("")
        L.append(f"3.{k}.5 Late-delivery credit. For each late shipment {c} credits {p['credit_pct']:g}% of the "
                 f"shipment's cost (cost_usd). Credits are applied to the next invoice. {prose(rng, 3)}")
        L.append("")
        L.append(f"3.{k}.6 Loss claims. For a lost shipment {c} pays ${p['claim_per_kg']:g} per kg of shipment "
                 f"weight, up to a maximum of ${p['claim_cap']} per shipment. {prose(rng, 3)}")
        L.append("")
        L.append(f"3.{k}.7 Surcharges. Shipments heavier than {p['oversize_kg']} kg carry an oversize surcharge of "
                 f"${p['oversize_fee']:g} per shipment. The fuel surcharge is {p['fuel_pct']:g}% of the linehaul "
                 f"rate and is already included in cost_usd. {prose(rng, 2)}")
        L.append("")
        section(f"3.{k}.8 Escalation and contacts", 3)
    for k, w in enumerate(WAREHOUSES, start=1):
        section(f"4.{k} WAREHOUSE {w}: OPERATIONS", 4)
    section("5. PACKAGING STANDARDS", 10)
    section("6. HAZARDOUS MATERIALS", 10)
    section("7. CLAIMS PROCEDURE", 8)
    L += [f"8. CUSTOMER TIERS", "",
          f"8.1 Platinum customers receive an additional {pol['platinum_extra_credit_pts']} percentage points of "
          "late-delivery credit on top of the carrier's credit in section 3.x.5; the extra points are funded by "
          "Acme, not the carrier.", "", prose(rng, 6), ""]
    section("9. RETURNS", 8)
    section("10. COMPLIANCE AND AUDIT", 8)
    L += ["APPENDIX C. REVISION HISTORY (superseded values, for reference only; do not apply)", ""]
    for c in CARRIERS:
        p = pol["carriers"][c]
        L.append(f"    - Version 6.8 (2025-11-01): {c} ground SLA {p['old_ground']} days; late-delivery credit "
                 f"{p['old_credit']:g}%.")
    L.append("")
    section("APPENDIX D. GLOSSARY", 12)
    text = "\n".join(L)
    while len(text) < 240_000:
        L.insert(-2, "")
        L.insert(-2, prose(rng, 6))
        text = "\n".join(L)
    return text + "\n"


def fx_rates() -> str:
    rows = [("EUR", 0.9213), ("GBP", 0.7864), ("CAD", 1.3912), ("MXN", 19.874), ("JPY", 151.37), ("AUD", 1.5236),
            ("CHF", 0.8691), ("SEK", 10.742), ("BRL", 5.4418), ("INR", 84.106)]
    return ("currency,units_per_usd,as_of\n"
            + "".join(f"{c},{r},2026-10-31\n" for c, r in rows))


def build(seed: int = SEED) -> dict:
    rng = np.random.default_rng(seed)
    pol = policy(rng)
    custs = customers(rng)
    ships = shipments(rng, pol, custs)
    return {"policy": pol, "customers": custs, "shipments": ships, "handbook": handbook(rng, pol),
            "fx": fx_rates()}


def main() -> None:
    data = build()
    OUT.mkdir(parents=True, exist_ok=True)
    data["shipments"].to_csv(OUT / "shipments.csv", index=False)
    (OUT / "carrier_policy_handbook.txt").write_text(data["handbook"])
    (OUT / "customers.json").write_text(json.dumps(
        {"exported_at": "2026-11-01T06:00:00Z", "source": "crm", "count": len(data["customers"]),
         "customers": data["customers"]}))
    (OUT / "fx_rates_2026-10.csv").write_text(data["fx"])
    (OUT / "policy.json").write_text(json.dumps(data["policy"], indent=1))
    for f in ("shipments.csv", "carrier_policy_handbook.txt", "customers.json", "fx_rates_2026-10.csv"):
        print(f, (OUT / f).stat().st_size)


if __name__ == "__main__":
    main()
