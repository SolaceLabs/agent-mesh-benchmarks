"""The many-tools world: one seeded company dataset behind 82 tools in 8 domains.

Every tool is a spec (name, description, JSON schema) plus a Python function over
the same in-memory world. SAM reaches a domain through its stdio MCP server
(mcp_server.py), Deep Agents gets the same functions as native tools (da.py),
and both see the identical name, description and input schema, built from
TOOLS below. Results are small JSON (well under SAM's 8 KiB save threshold).

Write tools (create, issue, submit, ...) do not change the world: they validate
their arguments and return a confirmation id derived from the key arguments, so
a correct call always yields the same id and the grader can check it.
"""

import datetime as dt
import functools
import hashlib
import json
import random
from dataclasses import dataclass
from typing import Any, Callable

SEED = 20261104
DOMAINS = ["crm", "billing", "inventory", "shipping", "hr", "calendar", "tickets", "analytics"]
OFFICES = {"TOR": "Toronto", "AUS": "Austin", "DUB": "Dublin", "SIN": "Singapore"}
REGIONS = ["NA-East", "NA-West", "EMEA", "APAC"]
REGION_TAX = {"NA-East": 13.0, "NA-West": 8.25, "EMEA": 21.0, "APAC": 9.0}
WAREHOUSES = {"WH-TOR": ("TOR", "NA-East"), "WH-AUS": ("AUS", "NA-West"), "WH-DUB": ("DUB", "EMEA"),
              "WH-SIN": ("SIN", "APAC")}
CARRIERS = {"UPS": "United Parcel Service", "FDX": "FedEx", "DHL": "DHL Express", "CPC": "Canada Post"}
TIERS = ["bronze", "silver", "gold", "platinum"]
DEPARTMENTS = ["Sales", "Support", "Finance", "Logistics", "Engineering", "People"]
CATEGORIES = ["audio", "cameras", "computers", "networking", "office", "storage", "wearables", "kitchen"]
TODAY = dt.date(2026, 11, 4)

FIRST = ["Ava", "Liam", "Noah", "Emma", "Olivia", "Mateo", "Sofia", "Lucas", "Mia", "Ethan", "Chloe", "Arjun",
         "Priya", "Kenji", "Yuki", "Omar", "Lena", "Jonas", "Ines", "Diego", "Hana", "Ravi", "Zoe", "Felix",
         "Nora", "Theo", "Aisha", "Marco", "Elena", "Samir", "Freya", "Hugo", "Leila", "Oscar", "Tara", "Viktor",
         "Maya", "Rohan", "Clara", "Ibrahim", "Selin", "Pablo", "Anya", "Gideon", "Wren", "Tomas", "Kira", "Malik"]
LAST = ["Okafor", "Lindqvist", "Moreau", "Tanaka", "Haddad", "Novak", "Castillo", "Brennan", "Kowalski", "Mensah",
        "Ferreira", "Iyer", "Johansson", "Abernathy", "Delacroix", "Petrov", "Nakamura", "Achebe", "Valdez",
        "Whitfield", "Rasmussen", "Quintero", "Oyelaran", "Fitzgerald", "Laurent", "Marchetti", "Szabo", "Dube",
        "Holloway", "Kaur", "Brandt", "Esposito", "Vance", "Lindgren", "Okonkwo", "Barros"]
CO_A = ["Northwind", "Bluepeak", "Ironbark", "Silverline", "Copperleaf", "Brightwater", "Stonegate", "Redfern",
        "Clearpath", "Highmoor", "Oakhaven", "Seabright", "Goldcrest", "Windmere", "Larkspur", "Ashford",
        "Fairhaven", "Kestrel", "Marlowe", "Thornbury"]
CO_B = ["Logistics", "Dynamics", "Foods", "Health", "Robotics", "Media", "Energy", "Textiles", "Analytics",
        "Outfitters"]
PRODUCT_ADJ = ["Aero", "Nimbus", "Vertex", "Pulse", "Quanta", "Echo", "Strata", "Lumen", "Orbit", "Flux"]
PRODUCT_NOUN = {"audio": ["Headphones", "Soundbar"], "cameras": ["Action Cam", "Webcam"],
                "computers": ["Laptop 14", "Mini PC"], "networking": ["Router", "Mesh Node"],
                "office": ["Desk Lamp", "Label Printer"], "storage": ["SSD 2TB", "NAS Drive"],
                "wearables": ["Smartwatch", "Fitness Band"], "kitchen": ["Blender", "Kettle"]}
SUBJECTS = ["Login failure after password reset", "Invoice shows wrong tax", "Damaged item on arrival",
            "Cannot add new users", "Shipment tracking not updating", "Request for bulk discount",
            "API rate limit errors", "Refund not received", "Wrong item shipped", "SSO configuration help",
            "Export to CSV broken", "Billing address change"]
EVENT_TITLES = ["Pipeline review", "1:1", "Quarterly planning", "Vendor call", "Hiring panel", "Design review",
                "Incident retro", "Customer QBR", "Budget sync", "Team standup", "Product demo", "Onboarding"]
SIGNERS = ["front desk", "receiving dock", "mailroom", "reception"]


def stable_id(prefix: str, *parts: Any, digits: int = 6) -> str:
    h = hashlib.sha256("|".join(str(p).strip().lower() for p in parts).encode()).hexdigest()
    return f"{prefix}-{int(h[:12], 16) % 10 ** digits:0{digits}d}"


def stable_int(lo: int, hi: int, *parts: Any) -> int:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return lo + int(h[:12], 16) % (hi - lo + 1)


@dataclass
class World:
    employees: dict[str, dict]
    customers: dict[str, dict]
    contacts: dict[str, dict]
    products: dict[str, dict]
    suppliers: dict[str, dict]
    stock: dict[tuple[str, str], int]
    orders: dict[str, dict]
    invoices: dict[str, dict]
    payments: list[dict]
    subscriptions: dict[str, dict]
    shipments: dict[str, dict]
    tickets: dict[str, dict]
    events: dict[str, dict]
    rooms: dict[str, dict]
    pto: dict[str, dict]


def _date(rng: random.Random, start: dt.date, days: int) -> dt.date:
    return start + dt.timedelta(days=rng.randrange(days))


@functools.cache
def world() -> World:
    rng = random.Random(SEED)
    names = [f"{f} {l}" for f in FIRST for l in LAST]
    rng.shuffle(names)
    employees: dict[str, dict] = {}
    for i in range(72):
        eid = f"E-{1001 + i}"
        name = names[i]
        dept = DEPARTMENTS[i % len(DEPARTMENTS)]
        office = list(OFFICES)[rng.randrange(len(OFFICES))]
        employees[eid] = {"employee_id": eid, "name": name, "email": name.lower().replace(" ", ".") + "@acme-corp.example",
                          "department": dept, "title": "", "manager_id": None, "office": office,
                          "phone_ext": str(2000 + i), "start_date": _date(rng, dt.date(2015, 1, 1), 3800).isoformat()}
    by_dept: dict[str, list[str]] = {}
    for eid, e in employees.items():
        by_dept.setdefault(e["department"], []).append(eid)
    for dept, ids in by_dept.items():
        head, leads, rest = ids[0], ids[1:4], ids[4:]
        employees[head].update(title=f"VP {dept}")
        for j, eid in enumerate(leads):
            employees[eid].update(title=f"{dept} Manager", manager_id=head)
        for j, eid in enumerate(rest):
            employees[eid].update(title=f"{dept} Specialist", manager_id=leads[j % len(leads)])
    sales = [e for e in by_dept["Sales"] if employees[e]["title"] != "VP Sales"]
    support = by_dept["Support"]

    co_names = [f"{a} {b}" for a in CO_A for b in CO_B]
    rng.shuffle(co_names)
    customers, contacts = {}, {}
    used_contacts = set(names[:72])
    contact_pool = [n for n in names[72:] if n not in used_contacts]
    for i in range(90):
        cid = f"C-{2001 + i}"
        company = co_names[i]
        domain = company.lower().replace(" ", "") + ".example"
        customers[cid] = {"customer_id": cid, "company": company, "tier": TIERS[rng.randrange(4)],
                          "region": REGIONS[rng.randrange(4)], "account_manager_id": sales[rng.randrange(len(sales))],
                          "customer_since": _date(rng, dt.date(2018, 1, 1), 2500).isoformat(), "domain": domain}
        for k in range(1 + rng.randrange(3)):
            person = contact_pool.pop()
            ctid = f"CT-{3001 + len(contacts)}"
            contacts[ctid] = {"contact_id": ctid, "customer_id": cid, "name": person,
                              "email": person.split()[0].lower() + "." + person.split()[1].lower() + "@" + domain,
                              "role": ["primary", "billing", "technical"][k], "phone": f"+1-555-{rng.randrange(1000, 9999)}"}

    suppliers = {}
    for i, s in enumerate(["Apex Components", "Meridian Supply", "Harbor Electronics", "Summit Parts",
                           "Pioneer Wholesale", "Crescent Imports", "Delta Manufacturing", "Vantage Goods"]):
        sid = f"SUP-{401 + i}"
        suppliers[sid] = {"supplier_id": sid, "name": s, "contact_email": "orders@" + s.lower().replace(" ", "") + ".example",
                          "lead_time_days": 5 + rng.randrange(20), "country": ["CA", "US", "IE", "SG", "DE", "JP", "MX", "KR"][i]}
    products, stock = {}, {}
    adjs = PRODUCT_ADJ[:]
    for ci, cat in enumerate(CATEGORIES):
        for noun in PRODUCT_NOUN[cat]:
            for k in range(3):
                adj = adjs[(ci * 7 + len(products)) % len(adjs)]
                name = f"{adj} {noun}"
                if any(p["name"] == name for p in products.values()):
                    adj = adjs[(ci * 7 + len(products) + 3) % len(adjs)]
                    name = f"{adj} {noun} Pro"
                if any(p["name"] == name for p in products.values()):
                    continue
                sku = f"SKU-{5100 + len(products)}"
                products[sku] = {"sku": sku, "name": name, "category": cat,
                                 "unit_price": round(rng.uniform(15, 1800), 2), "supplier_id": list(suppliers)[rng.randrange(8)],
                                 "weight_kg": round(rng.uniform(0.2, 6.0), 1), "reorder_level": 20 + 5 * rng.randrange(8)}
                for wh in WAREHOUSES:
                    stock[(sku, wh)] = rng.randrange(0, 400)

    orders, invoices, payments, shipments = {}, {}, [], {}
    skus = list(products)
    for i in range(420):
        oid = f"SO-{60001 + i}"
        cid = list(customers)[rng.randrange(len(customers))]
        region = customers[cid]["region"]
        wh = next(w for w, (_, r) in WAREHOUSES.items() if r == region)
        date = _date(rng, dt.date(2026, 1, 5), 300)
        lines = []
        for _ in range(1 + rng.randrange(3)):
            sku = skus[rng.randrange(len(skus))]
            lines.append({"sku": sku, "quantity": 1 + rng.randrange(12), "unit_price": products[sku]["unit_price"]})
        total = round(sum(l["quantity"] * l["unit_price"] for l in lines), 2)
        status = "delivered" if date < TODAY - dt.timedelta(days=14) else rng.choice(["shipped", "processing", "delivered"])
        orders[oid] = {"order_id": oid, "customer_id": cid, "order_date": date.isoformat(), "warehouse_id": wh,
                       "lines": lines, "total": total, "status": status}
        iid = f"INV-{80001 + i}"
        due = date + dt.timedelta(days=30)
        if due >= TODAY:
            ist = "open"
        else:
            ist = "paid" if rng.random() < 0.75 else "overdue"
        invoices[iid] = {"invoice_id": iid, "order_id": oid, "customer_id": cid, "amount": total,
                         "issued_date": date.isoformat(), "due_date": due.isoformat(), "status": ist, "currency": "USD"}
        if ist == "paid":
            payments.append({"payment_id": f"PAY-{90001 + len(payments)}", "invoice_id": iid, "customer_id": cid,
                             "amount": total, "paid_date": (due - dt.timedelta(days=rng.randrange(25))).isoformat(),
                             "method": rng.choice(["card", "wire", "ach"])})
        if status in ("shipped", "delivered"):
            carrier = list(CARRIERS)[rng.randrange(4)]
            sid = f"SHP-{70001 + len(shipments)}"
            ship_date = date + dt.timedelta(days=1 + rng.randrange(3))
            transit = 2 + rng.randrange(8)
            delivered = ship_date + dt.timedelta(days=transit)
            done = status == "delivered" and delivered < TODAY
            events = [{"time": ship_date.isoformat() + "T09:00:00Z", "status": "picked_up", "location": OFFICES[WAREHOUSES[wh][0]]}]
            events.append({"time": (ship_date + dt.timedelta(days=1)).isoformat() + "T14:30:00Z", "status": "in_transit",
                           "location": "regional hub"})
            if done:
                events.append({"time": delivered.isoformat() + "T11:15:00Z", "status": "delivered", "location": "destination"})
            elif rng.random() < 0.4:
                events.append({"time": (ship_date + dt.timedelta(days=2)).isoformat() + "T08:05:00Z",
                               "status": rng.choice(["delayed_weather", "held_at_customs", "out_for_delivery"]),
                               "location": "regional hub"})
            shipments[sid] = {"shipment_id": sid, "order_id": oid, "customer_id": cid, "carrier": carrier,
                              "tracking_number": f"{carrier}{rng.randrange(10 ** 9, 10 ** 10)}",
                              "ship_date": ship_date.isoformat(), "status": events[-1]["status"], "events": events,
                              "delivered_date": delivered.isoformat() if done else None,
                              "signed_by": f"{rng.choice(SIGNERS)} ({rng.choice(LAST)})" if done else None}
    subscriptions = {}
    for cid in list(customers)[::3]:
        subscriptions[cid] = {"customer_id": cid, "plan": rng.choice(["Team", "Business", "Enterprise"]),
                              "seats": 5 * (1 + rng.randrange(40)), "monthly_price": round(rng.uniform(200, 9000), 2),
                              "renewal_date": _date(rng, dt.date(2026, 11, 15), 400).isoformat(), "auto_renew": rng.random() < 0.7}
    tickets = {}
    for i in range(260):
        tid = f"TCK-{40001 + i}"
        cid = list(customers)[rng.randrange(len(customers))]
        created = dt.datetime(2026, 1, 1, 8) + dt.timedelta(hours=rng.randrange(24 * 305))
        prio = rng.choice(["low", "normal", "normal", "high", "urgent"])
        sla_h = {"low": 120, "normal": 48, "high": 24, "urgent": 8}[prio]
        status = "open" if created.date() > TODAY - dt.timedelta(days=60) and rng.random() < 0.6 else rng.choice(["pending", "solved", "closed"])
        comments = [{"author": support[rng.randrange(len(support))], "time": (created + dt.timedelta(hours=h)).isoformat() + "Z",
                     "text": rng.choice(["Investigating.", "Asked customer for logs.", "Escalated to engineering.",
                                         "Workaround provided.", "Waiting on customer reply."])}
                    for h in sorted(rng.sample(range(1, 72), rng.randrange(1, 4)))]
        tickets[tid] = {"ticket_id": tid, "customer_id": cid, "subject": SUBJECTS[rng.randrange(len(SUBJECTS))],
                        "priority": prio, "status": status, "assignee_id": support[rng.randrange(len(support))],
                        "created_at": created.isoformat() + "Z",
                        "sla_due_at": (created + dt.timedelta(hours=sla_h)).isoformat() + "Z", "comments": comments}
    rooms = {}
    for office in OFFICES:
        for k, (rname, cap) in enumerate([("Atlas", 4), ("Borealis", 8), ("Cascade", 12), ("Delta", 20)]):
            rid = f"RM-{office}-{k + 1}"
            rooms[rid] = {"room_id": rid, "name": f"{OFFICES[office]} {rname}", "office": office,
                          "capacity": cap + rng.randrange(3), "has_video": rng.random() < 0.7}
    events = {}
    week = [TODAY + dt.timedelta(days=d) for d in range(-3, 11) if (TODAY + dt.timedelta(days=d)).weekday() < 5]
    eids = list(employees)
    for i in range(520):
        evid = f"EV-{10001 + i}"
        day = week[rng.randrange(len(week))]
        start = dt.datetime.combine(day, dt.time(8)) + dt.timedelta(minutes=30 * rng.randrange(18))
        attendees = sorted(rng.sample(eids, 2 + rng.randrange(4)))
        office = employees[attendees[0]]["office"]
        room = rng.choice([r for r in rooms if rooms[r]["office"] == office])
        title = f"{EVENT_TITLES[rng.randrange(len(EVENT_TITLES))]} #{i + 1}"
        events[evid] = {"event_id": evid, "title": title, "start": start.isoformat(), "duration_minutes": rng.choice([30, 30, 60, 45]),
                        "attendee_ids": attendees, "organizer_id": attendees[0], "room_id": room}
    pto = {eid: {"employee_id": eid, "annual_allowance_days": 20 + 5 * rng.randrange(2),
                 "used_days": rng.randrange(0, 20), "carried_over_days": rng.randrange(0, 6)} for eid in employees}
    for p in pto.values():
        p["remaining_days"] = p["annual_allowance_days"] + p["carried_over_days"] - p["used_days"]
    return World(employees, customers, contacts, products, suppliers, stock, orders, invoices, payments,
                 subscriptions, shipments, tickets, events, rooms, pto)


# --- tool implementations --------------------------------------------------


class ToolError(Exception):
    pass


def _need(obj, what: str, key: str):
    if obj is None:
        raise ToolError(f"{what} '{key}' not found")
    return obj


def _customer_view(c: dict) -> dict:
    return {k: v for k, v in c.items() if k != "domain"}


def crm_search_customers(query: str) -> list[dict]:
    q = query.strip().lower()
    return [_customer_view(c) for c in world().customers.values() if q in c["company"].lower()][:20]


def crm_get_customer(customer_id: str) -> dict:
    return _customer_view(_need(world().customers.get(customer_id), "customer", customer_id))


def crm_find_customer_by_email(email: str) -> dict:
    e = email.strip().lower()
    ct = next((c for c in world().contacts.values() if c["email"] == e), None)
    _need(ct, "contact with email", email)
    return {"contact": ct, "customer": _customer_view(world().customers[ct["customer_id"]])}


def crm_list_contacts(customer_id: str) -> list[dict]:
    _need(world().customers.get(customer_id), "customer", customer_id)
    return [c for c in world().contacts.values() if c["customer_id"] == customer_id]


def crm_get_contact(contact_id: str) -> dict:
    return _need(world().contacts.get(contact_id), "contact", contact_id)


def crm_list_customers_by_tier(tier: str, region: str = "") -> list[dict]:
    return [{"customer_id": c["customer_id"], "company": c["company"], "region": c["region"]}
            for c in world().customers.values() if c["tier"] == tier and (not region or c["region"] == region)]


def crm_get_account_owner(customer_id: str) -> dict:
    c = _need(world().customers.get(customer_id), "customer", customer_id)
    return {"customer_id": customer_id, "account_manager_id": c["account_manager_id"]}


def crm_list_orders(customer_id: str) -> list[dict]:
    _need(world().customers.get(customer_id), "customer", customer_id)
    rows = [{k: o[k] for k in ("order_id", "order_date", "total", "status")} for o in world().orders.values()
            if o["customer_id"] == customer_id]
    return sorted(rows, key=lambda r: r["order_date"], reverse=True)


def crm_get_order(order_id: str) -> dict:
    return _need(world().orders.get(order_id), "order", order_id)


def crm_add_note(customer_id: str, text: str) -> dict:
    _need(world().customers.get(customer_id), "customer", customer_id)
    return {"note_id": stable_id("NOTE", customer_id, text), "customer_id": customer_id, "created": True}


def crm_update_customer_tier(customer_id: str, tier: str) -> dict:
    _need(world().customers.get(customer_id), "customer", customer_id)
    if tier not in TIERS:
        raise ToolError(f"tier must be one of {TIERS}")
    return {"customer_id": customer_id, "tier": tier, "change_id": stable_id("CHG", customer_id, tier)}


def billing_list_invoices(customer_id: str, status: str = "") -> list[dict]:
    _need(world().customers.get(customer_id), "customer", customer_id)
    rows = [i for i in world().invoices.values() if i["customer_id"] == customer_id and (not status or i["status"] == status)]
    return sorted(rows, key=lambda r: r["issued_date"], reverse=True)


def billing_get_invoice(invoice_id: str) -> dict:
    return _need(world().invoices.get(invoice_id), "invoice", invoice_id)


def billing_get_invoice_for_order(order_id: str) -> dict:
    inv = next((i for i in world().invoices.values() if i["order_id"] == order_id), None)
    return _need(inv, "invoice for order", order_id)


def billing_list_payments(customer_id: str) -> list[dict]:
    _need(world().customers.get(customer_id), "customer", customer_id)
    return [p for p in world().payments if p["customer_id"] == customer_id]


def billing_get_account_balance(customer_id: str) -> dict:
    _need(world().customers.get(customer_id), "customer", customer_id)
    owed = [i for i in world().invoices.values() if i["customer_id"] == customer_id and i["status"] in ("open", "overdue")]
    return {"customer_id": customer_id, "outstanding_total": round(sum(i["amount"] for i in owed), 2),
            "open_invoices": len(owed), "currency": "USD"}


def billing_get_subscription(customer_id: str) -> dict:
    _need(world().customers.get(customer_id), "customer", customer_id)
    return world().subscriptions.get(customer_id) or {"customer_id": customer_id, "plan": None, "note": "no subscription"}


def billing_issue_credit(customer_id: str, amount: float, reason: str) -> dict:
    _need(world().customers.get(customer_id), "customer", customer_id)
    if amount <= 0:
        raise ToolError("amount must be positive")
    return {"credit_id": stable_id("CR", customer_id, f"{float(amount):.2f}"), "customer_id": customer_id,
            "amount": round(float(amount), 2), "status": "issued"}


def billing_send_invoice_reminder(invoice_id: str) -> dict:
    _need(world().invoices.get(invoice_id), "invoice", invoice_id)
    return {"invoice_id": invoice_id, "reminder_id": stable_id("REM", invoice_id), "sent": True}


def billing_list_overdue_invoices(region: str = "") -> list[dict]:
    w = world()
    return [{k: i[k] for k in ("invoice_id", "customer_id", "amount", "due_date")} for i in w.invoices.values()
            if i["status"] == "overdue" and (not region or w.customers[i["customer_id"]]["region"] == region)][:40]


def billing_get_tax_rate(region: str) -> dict:
    if region not in REGION_TAX:
        raise ToolError(f"region must be one of {REGIONS}")
    return {"region": region, "tax_rate_percent": REGION_TAX[region]}


def inventory_get_product(sku: str) -> dict:
    return _need(world().products.get(sku), "product", sku)


def inventory_search_products(query: str, category: str = "") -> list[dict]:
    q = query.strip().lower()
    return [{k: p[k] for k in ("sku", "name", "category", "unit_price")} for p in world().products.values()
            if q in p["name"].lower() and (not category or p["category"] == category)]


def inventory_get_stock(sku: str, warehouse_id: str = "") -> dict:
    _need(world().products.get(sku), "product", sku)
    whs = [warehouse_id] if warehouse_id else list(WAREHOUSES)
    for w in whs:
        _need(WAREHOUSES.get(w), "warehouse", w)
    return {"sku": sku, "stock": {w: world().stock[(sku, w)] for w in whs}}


def inventory_list_warehouses() -> list[dict]:
    return [{"warehouse_id": w, "city": OFFICES[o], "serves_region": r} for w, (o, r) in WAREHOUSES.items()]


def inventory_get_warehouse(warehouse_id: str) -> dict:
    o, r = _need(WAREHOUSES.get(warehouse_id), "warehouse", warehouse_id)
    return {"warehouse_id": warehouse_id, "city": OFFICES[o], "serves_region": r,
            "sku_count": sum(1 for (s, w), n in world().stock.items() if w == warehouse_id and n > 0)}


def inventory_list_low_stock(warehouse_id: str) -> list[dict]:
    _need(WAREHOUSES.get(warehouse_id), "warehouse", warehouse_id)
    w = world()
    return [{"sku": s, "on_hand": n, "reorder_level": w.products[s]["reorder_level"]}
            for (s, wh), n in w.stock.items() if wh == warehouse_id and n < w.products[s]["reorder_level"]]


def inventory_get_supplier(supplier_id: str) -> dict:
    return _need(world().suppliers.get(supplier_id), "supplier", supplier_id)


def inventory_list_products_by_supplier(supplier_id: str) -> list[dict]:
    _need(world().suppliers.get(supplier_id), "supplier", supplier_id)
    return [{"sku": p["sku"], "name": p["name"]} for p in world().products.values() if p["supplier_id"] == supplier_id]


def inventory_reserve_stock(sku: str, warehouse_id: str, quantity: int) -> dict:
    on_hand = inventory_get_stock(sku, warehouse_id)["stock"][warehouse_id]
    if quantity > on_hand:
        raise ToolError(f"only {on_hand} on hand")
    return {"reservation_id": stable_id("RSV", sku, warehouse_id, int(quantity)), "sku": sku, "quantity": int(quantity)}


def inventory_create_purchase_order(sku: str, supplier_id: str, quantity: int) -> dict:
    p = _need(world().products.get(sku), "product", sku)
    if p["supplier_id"] != supplier_id:
        raise ToolError(f"{supplier_id} does not supply {sku}")
    return {"purchase_order_id": stable_id("PO", sku, supplier_id, int(quantity)), "status": "submitted"}


def _shipment_view(s: dict) -> dict:
    return {k: v for k, v in s.items() if k not in ("events", "signed_by")}


def shipping_get_shipment(shipment_id: str) -> dict:
    return _shipment_view(_need(world().shipments.get(shipment_id), "shipment", shipment_id))


def shipping_find_shipments_for_order(order_id: str) -> list[dict]:
    _need(world().orders.get(order_id), "order", order_id)
    return [_shipment_view(s) for s in world().shipments.values() if s["order_id"] == order_id]


def shipping_list_shipments(customer_id: str, status: str = "") -> list[dict]:
    return [_shipment_view(s) for s in world().shipments.values()
            if s["customer_id"] == customer_id and (not status or s["status"] == status)]


def shipping_track(tracking_number: str) -> dict:
    s = next((s for s in world().shipments.values() if s["tracking_number"] == tracking_number.strip()), None)
    s = _need(s, "tracking number", tracking_number)
    return {"tracking_number": s["tracking_number"], "carrier": s["carrier"], "events": s["events"],
            "latest_status": s["events"][-1]["status"]}


def shipping_get_carrier(carrier_code: str) -> dict:
    name = _need(CARRIERS.get(carrier_code), "carrier", carrier_code)
    return {"carrier_code": carrier_code, "name": name, "support_phone": f"+1-800-{stable_int(1000000, 9999999, carrier_code)}"}


def shipping_quote_rate(origin_warehouse_id: str, destination_region: str, weight_kg: float) -> dict:
    _need(WAREHOUSES.get(origin_warehouse_id), "warehouse", origin_warehouse_id)
    same = WAREHOUSES[origin_warehouse_id][1] == destination_region
    return {"rate_usd": round((8 if same else 24) + 2.75 * float(weight_kg), 2), "currency": "USD"}


def shipping_create_return_label(order_id: str, reason: str) -> dict:
    o = _need(world().orders.get(order_id), "order", order_id)
    if o["status"] != "delivered":
        raise ToolError(f"order {order_id} is {o['status']}; only delivered orders can be returned")
    return {"label_id": stable_id("RL", order_id), "order_id": order_id, "reason": reason}


def shipping_reschedule_delivery(shipment_id: str, new_date: str) -> dict:
    s = _need(world().shipments.get(shipment_id), "shipment", shipment_id)
    if s["delivered_date"]:
        raise ToolError("shipment already delivered")
    return {"shipment_id": shipment_id, "new_date": new_date, "confirmation_id": stable_id("RSC", shipment_id, new_date)}


def shipping_list_delayed_shipments(carrier_code: str = "") -> list[dict]:
    return [{"shipment_id": s["shipment_id"], "order_id": s["order_id"], "status": s["status"]}
            for s in world().shipments.values() if s["status"] in ("delayed_weather", "held_at_customs")
            and (not carrier_code or s["carrier"] == carrier_code)]


def shipping_get_delivery_proof(shipment_id: str) -> dict:
    s = _need(world().shipments.get(shipment_id), "shipment", shipment_id)
    if not s["delivered_date"]:
        raise ToolError("shipment not delivered yet")
    return {"shipment_id": shipment_id, "delivered_date": s["delivered_date"], "signed_by": s["signed_by"]}


def _employee_view(e: dict) -> dict:
    return dict(e)


def hr_search_employees(name: str) -> list[dict]:
    q = name.strip().lower()
    return [{k: e[k] for k in ("employee_id", "name", "title", "department")} for e in world().employees.values()
            if q in e["name"].lower()]


def hr_get_employee(employee_id: str) -> dict:
    return _employee_view(_need(world().employees.get(employee_id), "employee", employee_id))


def hr_find_employee_by_email(email: str) -> dict:
    e = next((e for e in world().employees.values() if e["email"] == email.strip().lower()), None)
    return _employee_view(_need(e, "employee with email", email))


def hr_get_manager(employee_id: str) -> dict:
    e = _need(world().employees.get(employee_id), "employee", employee_id)
    if not e["manager_id"]:
        return {"employee_id": employee_id, "manager": None}
    m = world().employees[e["manager_id"]]
    return {"employee_id": employee_id, "manager": {k: m[k] for k in ("employee_id", "name", "title", "email")}}


def hr_list_direct_reports(employee_id: str) -> list[dict]:
    _need(world().employees.get(employee_id), "employee", employee_id)
    return [{k: e[k] for k in ("employee_id", "name", "title")} for e in world().employees.values()
            if e["manager_id"] == employee_id]


def hr_list_department(department: str) -> list[dict]:
    return [{k: e[k] for k in ("employee_id", "name", "title")} for e in world().employees.values()
            if e["department"].lower() == department.strip().lower()]


def hr_get_pto_balance(employee_id: str) -> dict:
    _need(world().employees.get(employee_id), "employee", employee_id)
    return world().pto[employee_id]


def hr_submit_pto_request(employee_id: str, start_date: str, end_date: str) -> dict:
    _need(world().employees.get(employee_id), "employee", employee_id)
    if end_date < start_date:
        raise ToolError("end_date is before start_date")
    return {"request_id": stable_id("PTO", employee_id, start_date, end_date), "status": "submitted"}


def hr_get_office(office_code: str) -> dict:
    city = _need(OFFICES.get(office_code), "office", office_code)
    return {"office_code": office_code, "city": city, "headcount": sum(1 for e in world().employees.values() if e["office"] == office_code)}


def hr_list_holidays(office_code: str) -> list[dict]:
    _need(OFFICES.get(office_code), "office", office_code)
    base = {"TOR": ["2026-12-25", "2026-12-26", "2027-01-01"], "AUS": ["2026-11-26", "2026-12-25", "2027-01-01"],
            "DUB": ["2026-12-25", "2026-12-26", "2027-01-01"], "SIN": ["2026-11-08", "2026-12-25", "2027-01-01"]}
    return [{"date": d} for d in base[office_code]]


def _event_view(ev: dict) -> dict:
    return dict(ev)


def calendar_list_events(employee_id: str, date: str) -> list[dict]:
    _need(world().employees.get(employee_id), "employee", employee_id)
    rows = [{k: e[k] for k in ("event_id", "title", "start", "duration_minutes", "room_id")} for e in world().events.values()
            if employee_id in e["attendee_ids"] and e["start"].startswith(date)]
    return sorted(rows, key=lambda r: r["start"])


def calendar_get_event(event_id: str) -> dict:
    return _event_view(_need(world().events.get(event_id), "event", event_id))


def calendar_find_free_slots(employee_ids: list[str], date: str, duration_minutes: int) -> list[str]:
    busy = []
    for eid in employee_ids:
        _need(world().employees.get(eid), "employee", eid)
        for e in world().events.values():
            if eid in e["attendee_ids"] and e["start"].startswith(date):
                s = dt.datetime.fromisoformat(e["start"])
                busy.append((s, s + dt.timedelta(minutes=e["duration_minutes"])))
    day = dt.datetime.fromisoformat(date + "T09:00:00")
    slots = []
    t = day
    while t + dt.timedelta(minutes=duration_minutes) <= day.replace(hour=17):
        end = t + dt.timedelta(minutes=duration_minutes)
        if all(end <= b0 or t >= b1 for b0, b1 in busy):
            slots.append(t.isoformat())
        t += dt.timedelta(minutes=30)
    return slots


def calendar_create_event(title: str, attendee_ids: list[str], start: str, duration_minutes: int, room_id: str = "") -> dict:
    for eid in attendee_ids:
        _need(world().employees.get(eid), "employee", eid)
    return {"event_id": stable_id("EVN", start, *sorted(attendee_ids)), "created": True}


def calendar_list_rooms(office_code: str) -> list[dict]:
    _need(OFFICES.get(office_code), "office", office_code)
    return [r for r in world().rooms.values() if r["office"] == office_code]


def calendar_get_room(room_id: str) -> dict:
    return _need(world().rooms.get(room_id), "room", room_id)


def calendar_cancel_event(event_id: str) -> dict:
    _need(world().events.get(event_id), "event", event_id)
    return {"event_id": event_id, "cancelled": True}


def calendar_list_attendees(event_id: str) -> list[dict]:
    ev = _need(world().events.get(event_id), "event", event_id)
    return [{k: world().employees[a][k] for k in ("employee_id", "name", "email")} for a in ev["attendee_ids"]]


def calendar_search_events(query: str, date: str = "") -> list[dict]:
    q = query.strip().lower()
    return [{k: e[k] for k in ("event_id", "title", "start", "room_id")} for e in world().events.values()
            if q in e["title"].lower() and (not date or e["start"].startswith(date))][:20]


def _ticket_view(t: dict) -> dict:
    return {k: v for k, v in t.items() if k not in ("comments", "sla_due_at")}


def tickets_search(query: str, status: str = "") -> list[dict]:
    q = query.strip().lower()
    return [_ticket_view(t) for t in world().tickets.values() if q in t["subject"].lower()
            and (not status or t["status"] == status)][:20]


def tickets_get(ticket_id: str) -> dict:
    return _ticket_view(_need(world().tickets.get(ticket_id), "ticket", ticket_id))


def tickets_list_for_customer(customer_id: str, status: str = "") -> list[dict]:
    rows = [_ticket_view(t) for t in world().tickets.values() if t["customer_id"] == customer_id
            and (not status or t["status"] == status)]
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)


def tickets_list_comments(ticket_id: str) -> list[dict]:
    return _need(world().tickets.get(ticket_id), "ticket", ticket_id)["comments"]


def tickets_create(customer_id: str, subject: str, priority: str, assignee_id: str = "") -> dict:
    _need(world().customers.get(customer_id), "customer", customer_id)
    if assignee_id:
        _need(world().employees.get(assignee_id), "employee", assignee_id)
    return {"ticket_id": stable_id("TCK-N", customer_id, priority, assignee_id), "status": "open"}


def tickets_assign(ticket_id: str, assignee_id: str) -> dict:
    _need(world().tickets.get(ticket_id), "ticket", ticket_id)
    _need(world().employees.get(assignee_id), "employee", assignee_id)
    return {"ticket_id": ticket_id, "assignee_id": assignee_id, "change_id": stable_id("ASG", ticket_id, assignee_id)}


def tickets_add_comment(ticket_id: str, text: str) -> dict:
    _need(world().tickets.get(ticket_id), "ticket", ticket_id)
    return {"ticket_id": ticket_id, "comment_id": stable_id("CMT", ticket_id), "added": True}


def tickets_update_status(ticket_id: str, status: str) -> dict:
    _need(world().tickets.get(ticket_id), "ticket", ticket_id)
    return {"ticket_id": ticket_id, "status": status, "change_id": stable_id("TST", ticket_id, status)}


def tickets_get_sla(ticket_id: str) -> dict:
    t = _need(world().tickets.get(ticket_id), "ticket", ticket_id)
    return {"ticket_id": ticket_id, "priority": t["priority"], "sla_due_at": t["sla_due_at"]}


def tickets_list_for_assignee(employee_id: str, status: str = "") -> list[dict]:
    return [_ticket_view(t) for t in world().tickets.values() if t["assignee_id"] == employee_id
            and (not status or t["status"] == status)][:30]


def analytics_revenue_by_month(region: str, month: str) -> dict:
    w = world()
    total = sum(o["total"] for o in w.orders.values() if o["order_date"].startswith(month)
                and w.customers[o["customer_id"]]["region"] == region)
    return {"region": region, "month": month, "revenue_usd": round(total, 2)}


def analytics_revenue_by_customer(customer_id: str, year: int) -> dict:
    _need(world().customers.get(customer_id), "customer", customer_id)
    rows = [o for o in world().orders.values() if o["customer_id"] == customer_id and o["order_date"].startswith(str(year))]
    return {"customer_id": customer_id, "year": int(year), "revenue_usd": round(sum(o["total"] for o in rows), 2),
            "orders": len(rows)}


def analytics_top_products(month: str, region: str = "", limit: int = 5) -> list[dict]:
    w = world()
    units: dict[str, int] = {}
    for o in w.orders.values():
        if o["order_date"].startswith(month) and (not region or w.customers[o["customer_id"]]["region"] == region):
            for l in o["lines"]:
                units[l["sku"]] = units.get(l["sku"], 0) + l["quantity"]
    top = sorted(units.items(), key=lambda kv: (-kv[1], kv[0]))[: int(limit)]
    return [{"sku": s, "name": w.products[s]["name"], "units": n} for s, n in top]


def analytics_active_users(product_line: str, date: str) -> dict:
    return {"product_line": product_line, "date": date, "active_users": stable_int(1200, 48000, "dau", product_line, date)}


def analytics_churn_rate(month: str) -> dict:
    return {"month": month, "churn_rate_percent": stable_int(80, 420, "churn", month) / 100}


def analytics_nps(quarter: str, region: str = "") -> dict:
    return {"quarter": quarter, "region": region or "all", "nps": stable_int(18, 64, "nps", quarter, region)}


def analytics_ticket_volume(month: str, priority: str = "") -> dict:
    n = sum(1 for t in world().tickets.values() if t["created_at"].startswith(month) and (not priority or t["priority"] == priority))
    return {"month": month, "priority": priority or "all", "tickets": n}


def analytics_conversion_funnel(month: str) -> dict:
    visits = stable_int(40000, 90000, "visits", month)
    trials = visits * stable_int(4, 9, "trial", month) // 100
    return {"month": month, "visits": visits, "trials": trials, "paid": trials * stable_int(12, 30, "paid", month) // 100}


def analytics_avg_delivery_days(carrier_code: str, month: str) -> dict:
    rows = [s for s in world().shipments.values() if s["carrier"] == carrier_code and s["delivered_date"]
            and s["ship_date"].startswith(month)]
    days = [(dt.date.fromisoformat(s["delivered_date"]) - dt.date.fromisoformat(s["ship_date"])).days for s in rows]
    return {"carrier_code": carrier_code, "month": month, "shipments": len(days),
            "avg_delivery_days": round(sum(days) / len(days), 2) if days else None}


def analytics_inventory_turnover(sku: str, quarter: str) -> dict:
    _need(world().products.get(sku), "product", sku)
    return {"sku": sku, "quarter": quarter, "turnover_ratio": stable_int(80, 900, "turn", sku, quarter) / 100}


# --- specs -------------------------------------------------------------------

S, I, N = "string", "integer", "number"


def P(t: str, d: str, **extra) -> dict:
    return {"type": t, "description": d, **extra}


CID = P(S, "Customer id, e.g. C-2001.")
EID = P(S, "Employee id, e.g. E-1001.")
SKU = P(S, "Product SKU, e.g. SKU-5100.")
WID = P(S, "Warehouse id: WH-TOR, WH-AUS, WH-DUB or WH-SIN.")
DATE = P(S, "Date as YYYY-MM-DD.")
MONTH = P(S, "Month as YYYY-MM.")
REGION = P(S, "Sales region.", enum=REGIONS)
OFFICE = P(S, "Office code: TOR (Toronto), AUS (Austin), DUB (Dublin) or SIN (Singapore).")

# (function, description, properties, required)
SPECS: list[tuple[Callable, str, dict, list[str]]] = [
    (crm_search_customers, "Search customer accounts by company name (case-insensitive substring). Returns up to 20 matching accounts with id, tier, region and account manager id.",
     {"query": P(S, "Part of the company name.")}, ["query"]),
    (crm_get_customer, "Get one customer account by id: company, tier, region, account manager id, customer since.", {"customer_id": CID}, ["customer_id"]),
    (crm_find_customer_by_email, "Find the customer account that a contact email address belongs to. Returns the contact and its customer account.",
     {"email": P(S, "Contact email address.")}, ["email"]),
    (crm_list_contacts, "List the contact people of a customer account (name, email, role, phone).", {"customer_id": CID}, ["customer_id"]),
    (crm_get_contact, "Get one contact person by contact id.", {"contact_id": P(S, "Contact id, e.g. CT-3001.")}, ["contact_id"]),
    (crm_list_customers_by_tier, "List customer accounts in a loyalty tier, optionally in one region.",
     {"tier": P(S, "Loyalty tier.", enum=TIERS), "region": REGION}, ["tier"]),
    (crm_get_account_owner, "Get the employee id of the account manager who owns a customer account.", {"customer_id": CID}, ["customer_id"]),
    (crm_list_orders, "List a customer's sales orders, newest first (order id, date, total, status).", {"customer_id": CID}, ["customer_id"]),
    (crm_get_order, "Get one sales order with its line items, warehouse and status.", {"order_id": P(S, "Sales order id, e.g. SO-60001.")}, ["order_id"]),
    (crm_add_note, "Add a free-text note to a customer account.", {"customer_id": CID, "text": P(S, "Note text.")}, ["customer_id", "text"]),
    (crm_update_customer_tier, "Change a customer account's loyalty tier.", {"customer_id": CID, "tier": P(S, "New tier.", enum=TIERS)}, ["customer_id", "tier"]),
    (billing_list_invoices, "List a customer's invoices, newest first, optionally only one status (open, paid or overdue).",
     {"customer_id": CID, "status": P(S, "Invoice status filter.", enum=["open", "paid", "overdue"])}, ["customer_id"]),
    (billing_get_invoice, "Get one invoice by invoice number.", {"invoice_id": P(S, "Invoice number, e.g. INV-80001.")}, ["invoice_id"]),
    (billing_get_invoice_for_order, "Get the invoice issued for a sales order.", {"order_id": P(S, "Sales order id.")}, ["order_id"]),
    (billing_list_payments, "List payments received from a customer.", {"customer_id": CID}, ["customer_id"]),
    (billing_get_account_balance, "Get a customer's outstanding balance (open plus overdue invoices).", {"customer_id": CID}, ["customer_id"]),
    (billing_get_subscription, "Get a customer's software subscription: plan, seats, monthly price, renewal date, auto-renew.", {"customer_id": CID}, ["customer_id"]),
    (billing_issue_credit, "Issue an account credit to a customer. Returns the credit id.",
     {"customer_id": CID, "amount": P(N, "Credit amount in USD."), "reason": P(S, "Reason for the credit.")}, ["customer_id", "amount", "reason"]),
    (billing_send_invoice_reminder, "Email a payment reminder for an unpaid invoice.", {"invoice_id": P(S, "Invoice number.")}, ["invoice_id"]),
    (billing_list_overdue_invoices, "List overdue invoices across all customers (up to 40), optionally in one region.", {"region": REGION}, []),
    (billing_get_tax_rate, "Get the sales tax rate applied to invoices in a region.", {"region": REGION}, ["region"]),
    (inventory_get_product, "Get one product by SKU: name, category, price, supplier id, weight, reorder level.", {"sku": SKU}, ["sku"]),
    (inventory_search_products, "Search products by name (case-insensitive substring), optionally in one category.",
     {"query": P(S, "Part of the product name."), "category": P(S, "Product category.", enum=CATEGORIES)}, ["query"]),
    (inventory_get_stock, "Get units on hand for a SKU, in one warehouse or in every warehouse when warehouse_id is omitted.",
     {"sku": SKU, "warehouse_id": WID}, ["sku"]),
    (inventory_list_warehouses, "List warehouses with their city and the sales region each serves.", {}, []),
    (inventory_get_warehouse, "Get one warehouse: city, region served, number of SKUs in stock.", {"warehouse_id": WID}, ["warehouse_id"]),
    (inventory_list_low_stock, "List SKUs below their reorder level in a warehouse.", {"warehouse_id": WID}, ["warehouse_id"]),
    (inventory_get_supplier, "Get one supplier: name, order contact email, lead time, country.", {"supplier_id": P(S, "Supplier id, e.g. SUP-401.")}, ["supplier_id"]),
    (inventory_list_products_by_supplier, "List the products a supplier provides.", {"supplier_id": P(S, "Supplier id.")}, ["supplier_id"]),
    (inventory_reserve_stock, "Reserve units of a SKU in a warehouse for an order. Returns the reservation id.",
     {"sku": SKU, "warehouse_id": WID, "quantity": P(I, "Units to reserve.")}, ["sku", "warehouse_id", "quantity"]),
    (inventory_create_purchase_order, "Create a purchase order to restock a SKU from its supplier. Returns the purchase order id.",
     {"sku": SKU, "supplier_id": P(S, "Supplier id."), "quantity": P(I, "Units to order.")}, ["sku", "supplier_id", "quantity"]),
    (shipping_get_shipment, "Get one shipment by shipment id: order, carrier, tracking number, ship date, status.", {"shipment_id": P(S, "Shipment id, e.g. SHP-70001.")}, ["shipment_id"]),
    (shipping_find_shipments_for_order, "Find the shipments for a sales order (carrier, tracking number, status).", {"order_id": P(S, "Sales order id.")}, ["order_id"]),
    (shipping_list_shipments, "List a customer's shipments, optionally only one status.",
     {"customer_id": CID, "status": P(S, "Shipment status, e.g. in_transit or delivered.")}, ["customer_id"]),
    (shipping_track, "Track a parcel by carrier tracking number: every scan event and the latest status.",
     {"tracking_number": P(S, "Carrier tracking number.")}, ["tracking_number"]),
    (shipping_get_carrier, "Get a carrier's full name and support phone by carrier code (UPS, FDX, DHL, CPC).",
     {"carrier_code": P(S, "Carrier code.", enum=list(CARRIERS))}, ["carrier_code"]),
    (shipping_quote_rate, "Quote a shipping rate from a warehouse to a region for a parcel weight.",
     {"origin_warehouse_id": WID, "destination_region": REGION, "weight_kg": P(N, "Parcel weight in kg.")},
     ["origin_warehouse_id", "destination_region", "weight_kg"]),
    (shipping_create_return_label, "Create a return shipping label for a delivered sales order. Returns the label id.",
     {"order_id": P(S, "Sales order id."), "reason": P(S, "Return reason.")}, ["order_id", "reason"]),
    (shipping_reschedule_delivery, "Reschedule delivery of an undelivered shipment to a new date. Returns a confirmation id.",
     {"shipment_id": P(S, "Shipment id."), "new_date": DATE}, ["shipment_id", "new_date"]),
    (shipping_list_delayed_shipments, "List shipments currently delayed (weather or customs), optionally for one carrier.",
     {"carrier_code": P(S, "Carrier code.", enum=list(CARRIERS))}, []),
    (shipping_get_delivery_proof, "Get proof of delivery for a delivered shipment: delivery date and who signed.",
     {"shipment_id": P(S, "Shipment id.")}, ["shipment_id"]),
    (hr_search_employees, "Search employees by name (case-insensitive substring). Returns id, name, title, department.",
     {"name": P(S, "Part of the employee's name.")}, ["name"]),
    (hr_get_employee, "Get one employee: name, email, department, title, manager id, office code, phone extension, start date.", {"employee_id": EID}, ["employee_id"]),
    (hr_find_employee_by_email, "Find an employee by work email address.", {"email": P(S, "Work email address.")}, ["email"]),
    (hr_get_manager, "Get an employee's manager (id, name, title, email).", {"employee_id": EID}, ["employee_id"]),
    (hr_list_direct_reports, "List the employees who report directly to an employee.", {"employee_id": EID}, ["employee_id"]),
    (hr_list_department, "List the employees in a department.", {"department": P(S, "Department name.", enum=DEPARTMENTS)}, ["department"]),
    (hr_get_pto_balance, "Get an employee's paid-time-off balance: allowance, carried over, used and remaining days.", {"employee_id": EID}, ["employee_id"]),
    (hr_submit_pto_request, "Submit a paid-time-off request for an employee. Returns the request id.",
     {"employee_id": EID, "start_date": DATE, "end_date": DATE}, ["employee_id", "start_date", "end_date"]),
    (hr_get_office, "Get an office: city and headcount.", {"office_code": OFFICE}, ["office_code"]),
    (hr_list_holidays, "List the upcoming public holidays an office observes.", {"office_code": OFFICE}, ["office_code"]),
    (calendar_list_events, "List the meetings an employee attends on one date, in start order.", {"employee_id": EID, "date": DATE}, ["employee_id", "date"]),
    (calendar_get_event, "Get one meeting: title, start, duration, attendee ids, organizer id, room id.", {"event_id": P(S, "Event id, e.g. EV-10001.")}, ["event_id"]),
    (calendar_find_free_slots, "Find 30-minute-aligned start times between 09:00 and 17:00 when all the given employees are free for the duration.",
     {"employee_ids": {"type": "array", "items": {"type": "string"}, "description": "Employee ids."}, "date": DATE,
      "duration_minutes": P(I, "Meeting length in minutes.")}, ["employee_ids", "date", "duration_minutes"]),
    (calendar_create_event, "Create a meeting. Returns the new event id.",
     {"title": P(S, "Meeting title."), "attendee_ids": {"type": "array", "items": {"type": "string"}, "description": "Employee ids."},
      "start": P(S, "Start as YYYY-MM-DDTHH:MM:SS."), "duration_minutes": P(I, "Length in minutes."), "room_id": P(S, "Room id, optional.")},
     ["title", "attendee_ids", "start", "duration_minutes"]),
    (calendar_list_rooms, "List the meeting rooms in an office with capacity and video.", {"office_code": OFFICE}, ["office_code"]),
    (calendar_get_room, "Get one meeting room: name, office, capacity, video.", {"room_id": P(S, "Room id, e.g. RM-TOR-1.")}, ["room_id"]),
    (calendar_cancel_event, "Cancel a meeting.", {"event_id": P(S, "Event id.")}, ["event_id"]),
    (calendar_list_attendees, "List the attendees of a meeting with names and emails.", {"event_id": P(S, "Event id.")}, ["event_id"]),
    (calendar_search_events, "Search meetings by title (case-insensitive substring), optionally on one date.",
     {"query": P(S, "Part of the meeting title."), "date": DATE}, ["query"]),
    (tickets_search, "Search support tickets by subject (case-insensitive substring), optionally one status.",
     {"query": P(S, "Part of the subject."), "status": P(S, "Ticket status.", enum=["open", "pending", "solved", "closed"])}, ["query"]),
    (tickets_get, "Get one support ticket: customer, subject, priority, status, assignee id, created time.", {"ticket_id": P(S, "Ticket id, e.g. TCK-40001.")}, ["ticket_id"]),
    (tickets_list_for_customer, "List a customer's support tickets, newest first, optionally one status.",
     {"customer_id": CID, "status": P(S, "Ticket status.", enum=["open", "pending", "solved", "closed"])}, ["customer_id"]),
    (tickets_list_comments, "List the comments on a support ticket.", {"ticket_id": P(S, "Ticket id.")}, ["ticket_id"]),
    (tickets_create, "Open a new support ticket for a customer. Returns the new ticket id.",
     {"customer_id": CID, "subject": P(S, "Ticket subject."), "priority": P(S, "Priority.", enum=["low", "normal", "high", "urgent"]),
      "assignee_id": P(S, "Employee id of the assignee, optional.")}, ["customer_id", "subject", "priority"]),
    (tickets_assign, "Assign a support ticket to an employee.", {"ticket_id": P(S, "Ticket id."), "assignee_id": EID}, ["ticket_id", "assignee_id"]),
    (tickets_add_comment, "Add a comment to a support ticket. Returns the comment id.", {"ticket_id": P(S, "Ticket id."), "text": P(S, "Comment text.")}, ["ticket_id", "text"]),
    (tickets_update_status, "Change a support ticket's status.",
     {"ticket_id": P(S, "Ticket id."), "status": P(S, "New status.", enum=["open", "pending", "solved", "closed"])}, ["ticket_id", "status"]),
    (tickets_get_sla, "Get a support ticket's SLA: priority and the time its first response is due.", {"ticket_id": P(S, "Ticket id.")}, ["ticket_id"]),
    (tickets_list_for_assignee, "List the support tickets assigned to an employee, optionally one status.",
     {"employee_id": EID, "status": P(S, "Ticket status.", enum=["open", "pending", "solved", "closed"])}, ["employee_id"]),
    (analytics_revenue_by_month, "Total order revenue for a region in one month.", {"region": REGION, "month": MONTH}, ["region", "month"]),
    (analytics_revenue_by_customer, "A customer's total order revenue and order count in one calendar year.",
     {"customer_id": CID, "year": P(I, "Calendar year, e.g. 2026.")}, ["customer_id", "year"]),
    (analytics_top_products, "Best-selling products by units in one month, optionally one region.",
     {"month": MONTH, "region": REGION, "limit": P(I, "How many products, default 5.")}, ["month"]),
    (analytics_active_users, "Daily active users of a product line on one date.",
     {"product_line": P(S, "Product line name."), "date": DATE}, ["product_line", "date"]),
    (analytics_churn_rate, "Customer churn rate in one month, in percent.", {"month": MONTH}, ["month"]),
    (analytics_nps, "Net promoter score for a quarter (e.g. 2026-Q3), optionally one region.",
     {"quarter": P(S, "Quarter as YYYY-Qn."), "region": REGION}, ["quarter"]),
    (analytics_ticket_volume, "Number of support tickets created in one month, optionally one priority.",
     {"month": MONTH, "priority": P(S, "Priority.", enum=["low", "normal", "high", "urgent"])}, ["month"]),
    (analytics_conversion_funnel, "Website visits, trials and paid conversions in one month.", {"month": MONTH}, ["month"]),
    (analytics_avg_delivery_days, "Average days from ship date to delivery for a carrier's shipments shipped in one month.",
     {"carrier_code": P(S, "Carrier code.", enum=list(CARRIERS)), "month": MONTH}, ["carrier_code", "month"]),
    (analytics_inventory_turnover, "Inventory turnover ratio of a SKU in a quarter (e.g. 2026-Q3).",
     {"sku": SKU, "quarter": P(S, "Quarter as YYYY-Qn.")}, ["sku", "quarter"]),
]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    domain: str
    description: str
    schema: dict
    fn: Callable


def _spec(fn, desc, props, required) -> ToolSpec:
    schema = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    return ToolSpec(fn.__name__, fn.__name__.split("_", 1)[0], desc, schema, fn)


TOOLS: list[ToolSpec] = [_spec(*s) for s in SPECS]
BY_NAME = {t.name: t for t in TOOLS}
DOMAIN_TITLES = {"crm": "CRM: customer accounts, contacts, account managers and sales orders",
                 "billing": "Billing: invoices, payments, balances, subscriptions, credits and tax rates",
                 "inventory": "Inventory: products, stock levels, warehouses, suppliers and purchase orders",
                 "shipping": "Shipping: shipments, parcel tracking, carriers, rates, returns and deliveries",
                 "hr": "HR: employees, managers, departments, offices, holidays and paid time off",
                 "calendar": "Calendar: meetings, free time, meeting rooms and attendees",
                 "tickets": "Support tickets: search, create, assign, comment, status and SLA",
                 "analytics": "Analytics: revenue, top products, active users, churn, NPS, ticket volume, delivery times"}


def call(name: str, args: dict) -> str:
    """Run a tool and return its JSON text; a bad call returns an error object, as an API would."""
    spec = BY_NAME[name]
    try:
        allowed = set(spec.schema["properties"])
        unknown = set(args) - allowed
        if unknown:
            raise ToolError(f"unknown argument(s): {sorted(unknown)}")
        missing = [r for r in spec.schema.get("required", []) if r not in args]
        if missing:
            raise ToolError(f"missing argument(s): {missing}")
        return json.dumps(spec.fn(**args))
    except ToolError as e:
        return json.dumps({"error": str(e)})
    except (TypeError, ValueError) as e:
        return json.dumps({"error": f"invalid arguments: {e}"})
