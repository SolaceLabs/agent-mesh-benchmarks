"""Generate the many-tools family: 25 independent tasks over the 80-tool world.

Each task needs two or three specific tools in sequence (the output of one is an
input of the next) and has an exact answer. Write tasks return a confirmation id
derived from their key arguments, so the id in the reply proves the right call.
Each task records the required calls (tool + key arguments), the other tools that
are a reasonable route to the same answer, and the expected strings and numbers.

Also writes the per-domain skills for the on-demand arms: skills-sam/<domain>/SKILL.md
(a SAM skill whose tools: block starts that domain's MCP server when loaded) and
skills-da/<domain>/SKILL.md (a Deep Agents skill whose metadata.include_tools
names that domain's tools). Name, description and body are identical.

  python -m manytools.gen
"""

import datetime as dt
import json
import pathlib
import random

from manytools import world as W

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "manytools"
SEED = 20261104
INSTRUCTION = ("You are an operations assistant for Acme Corp. Use the company system tools to look up records and "
               "carry out requests, then answer with the specific values asked for.")


def _unique(items, key, value) -> bool:
    return sum(1 for x in items if value.lower() in x[key].lower()) == 1


def build(rng: random.Random) -> list[dict]:
    w = W.world()
    cust = list(w.customers.values())
    emps = list(w.employees.values())
    tasks: list[dict] = []

    def pick(seq, ok=lambda x: True):
        pool = [x for x in seq if ok(x)]
        return pool[rng.randrange(len(pool))]

    def emp_ok(e):
        return _unique(emps, "name", e["name"])

    def add(kind, text, required, allowed=(), strings=(), numbers=()):
        tasks.append({"type": kind, "text": text, "required": required, "allowed": sorted(set(allowed)),
                      "expectStrings": list(strings), "expectNumbers": [list(n) for n in numbers]})

    def contact_of(c):
        return next(ct for ct in w.contacts.values() if ct["customer_id"] == c["customer_id"])

    # 1 account manager's office, from a contact email
    c = pick(cust)
    ct, am = contact_of(c), w.employees[c["account_manager_id"]]
    add("am_office", f"A message came in from {ct['email']}. Who is the account manager for that customer, and which "
        f"city is their office in?",
        [{"tool": "crm_find_customer_by_email", "args": {"email": ct["email"]}},
         {"tool": "hr_get_employee", "args": {"employee_id": am["employee_id"]}}],
        ["crm_get_account_owner", "crm_get_customer", "hr_get_office"], [am["name"], W.OFFICES[am["office"]]])

    # 2 overdue total for a company
    def overdue(c):
        return [i for i in w.invoices.values() if i["customer_id"] == c["customer_id"] and i["status"] == "overdue"]
    c = pick(cust, lambda c: len(overdue(c)) >= 2)
    total = round(sum(i["amount"] for i in overdue(c)), 2)
    add("overdue_total", f"What is the total amount of overdue invoices for {c['company']}? Give it to the cent.",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "billing_list_invoices", "args": {"customer_id": c["customer_id"]}}],
        ["crm_get_customer", "billing_list_overdue_invoices", "billing_get_invoice"], numbers=[(total, 0.01)])

    # 3 delivery date and carrier of an order
    s = pick(list(w.shipments.values()), lambda s: s["delivered_date"])
    add("order_delivery", f"Order {s['order_id']}: on what date was it delivered, and which carrier delivered it "
        f"(carrier code)?",
        [{"tool": "shipping_find_shipments_for_order", "args": {"order_id": s["order_id"]}}],
        ["shipping_track", "shipping_get_shipment", "shipping_get_carrier", "crm_get_order", "shipping_get_delivery_proof"],
        [s["delivered_date"], s["carrier"]])

    # 4 stock of a named product in a city's warehouse
    p = pick(list(w.products.values()), lambda p: _unique(list(w.products.values()), "name", p["name"]))
    wh = list(W.WAREHOUSES)[rng.randrange(4)]
    city = W.OFFICES[W.WAREHOUSES[wh][0]]
    add("stock_city", f"How many units of the {p['name']} are on hand in the {city} warehouse?",
        [{"tool": "inventory_search_products", "args": {}}, {"tool": "inventory_get_stock", "args": {"sku": p["sku"]}}],
        ["inventory_list_warehouses", "inventory_get_product", "inventory_get_warehouse"], numbers=[(w.stock[(p["sku"], wh)], 0)])

    # 5 supplier contact of a product (search lacks supplier id -> get_product)
    p = pick(list(w.products.values()), lambda p: _unique(list(w.products.values()), "name", p["name"]))
    sup = w.suppliers[p["supplier_id"]]
    add("supplier_email", f"Who supplies the {p['name']}, and what email address do we send orders to?",
        [{"tool": "inventory_search_products", "args": {}}, {"tool": "inventory_get_product", "args": {"sku": p["sku"]}},
         {"tool": "inventory_get_supplier", "args": {"supplier_id": p["supplier_id"]}}],
        ["inventory_list_products_by_supplier"], [sup["name"], sup["contact_email"]])

    # 6 open a ticket assigned to the account manager
    c = pick(cust)
    tid = W.stable_id("TCK-N", c["customer_id"], "high", c["account_manager_id"])
    add("create_ticket", f"Open a high-priority support ticket for {c['company']} with the subject \"Bulk license "
        f"renewal question\", assigned to that customer's account manager. Tell me the new ticket id.",
        [{"tool": "crm_search_customers", "args": {}},
         {"tool": "tickets_create", "args": {"customer_id": c["customer_id"], "priority": "high",
                                             "assignee_id": c["account_manager_id"]}}],
        ["crm_get_customer", "crm_get_account_owner", "hr_get_employee"], [tid])

    # 7 manager's remaining PTO
    e = pick(emps, lambda e: e["manager_id"] and emp_ok(e))
    m = w.employees[e["manager_id"]]
    add("manager_pto", f"How many days of paid time off does {e['name']}'s manager have remaining? Name the manager too.",
        [{"tool": "hr_search_employees", "args": {}}, {"tool": "hr_get_pto_balance", "args": {"employee_id": m["employee_id"]}}],
        ["hr_get_employee", "hr_get_manager"], [m["name"]], [(w.pto[m["employee_id"]]["remaining_days"], 0)])

    # 8 meetings on a date
    def meetings(e, d):
        return [v for v in w.events.values() if e["employee_id"] in v["attendee_ids"] and v["start"].startswith(d)]
    days = sorted({v["start"][:10] for v in w.events.values()})
    d = days[rng.randrange(len(days))]
    e = pick(emps, lambda e: emp_ok(e) and 2 <= len(meetings(e, d)) <= 5)
    add("meeting_count", f"How many meetings does {e['name']} have on {d}?",
        [{"tool": "hr_search_employees", "args": {}}, {"tool": "calendar_list_events", "args": {"employee_id": e["employee_id"], "date": d}}],
        ["hr_get_employee", "calendar_get_event"], numbers=[(len(meetings(e, d)), 0)])

    # 9 ticket assignee email
    t = pick(list(w.tickets.values()))
    a = w.employees[t["assignee_id"]]
    add("ticket_assignee", f"Who is assigned to support ticket {t['ticket_id']}, and what is their email address?",
        [{"tool": "tickets_get", "args": {"ticket_id": t["ticket_id"]}}, {"tool": "hr_get_employee", "args": {"employee_id": a["employee_id"]}}],
        ["hr_find_employee_by_email"], [a["name"], a["email"]])

    # 10 open tickets of the customer behind an email
    def open_t(c):
        return [t for t in w.tickets.values() if t["customer_id"] == c["customer_id"] and t["status"] == "open"]
    c = pick(cust, lambda c: len(open_t(c)) >= 2)
    ct = contact_of(c)
    add("open_tickets", f"How many open support tickets does the customer that {ct['email']} works for have?",
        [{"tool": "crm_find_customer_by_email", "args": {"email": ct["email"]}},
         {"tool": "tickets_list_for_customer", "args": {"customer_id": c["customer_id"]}}],
        ["crm_get_customer", "tickets_get"], numbers=[(len(open_t(c)), 0)])

    # 11 invoice of the latest order
    def latest_order(c):
        os_ = sorted((o for o in w.orders.values() if o["customer_id"] == c["customer_id"]), key=lambda o: o["order_date"])
        return os_[-1] if os_ else None
    c = pick(cust, lambda c: latest_order(c) is not None and len({o["order_date"] for o in w.orders.values()
                                                                  if o["customer_id"] == c["customer_id"]}) ==
             sum(1 for o in w.orders.values() if o["customer_id"] == c["customer_id"]))
    o = latest_order(c)
    inv = next(i for i in w.invoices.values() if i["order_id"] == o["order_id"])
    add("latest_invoice", f"For {c['company']}'s most recent order, what is the invoice number and its payment status?",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "crm_list_orders", "args": {"customer_id": c["customer_id"]}},
         {"tool": "billing_get_invoice_for_order", "args": {"order_id": o["order_id"]}}],
        ["billing_list_invoices", "billing_get_invoice", "crm_get_order", "crm_get_customer"], [inv["invoice_id"], inv["status"]])

    # 12 subscription seats and renewal
    c = w.customers[list(w.subscriptions)[rng.randrange(len(w.subscriptions))]]
    sub = w.subscriptions[c["customer_id"]]
    add("subscription", f"How many seats does {c['company']}'s subscription have, and when does it renew?",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "billing_get_subscription", "args": {"customer_id": c["customer_id"]}}],
        ["crm_get_customer"], [sub["renewal_date"]], [(sub["seats"], 0)])

    # 13 revenue in 2026
    c = pick(cust, lambda c: any(o["customer_id"] == c["customer_id"] for o in w.orders.values()))
    rev = round(sum(o["total"] for o in w.orders.values() if o["customer_id"] == c["customer_id"] and o["order_date"].startswith("2026")), 2)
    add("revenue_2026", f"What was {c['company']}'s total order revenue in 2026? Give it to the cent.",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "analytics_revenue_by_customer", "args": {"customer_id": c["customer_id"], "year": 2026}}],
        ["crm_list_orders", "crm_get_customer", "crm_get_order"], numbers=[(rev, 0.01)])

    # 14 return label for the latest order (delivered)
    c = pick(cust, lambda c: latest_order(c) is not None and latest_order(c)["status"] == "delivered"
             and len({o["order_date"] for o in w.orders.values() if o["customer_id"] == c["customer_id"]}) ==
             sum(1 for o in w.orders.values() if o["customer_id"] == c["customer_id"]))
    ct, o = contact_of(c), latest_order(c)
    add("return_label", f"{ct['email']} says their most recent order arrived damaged and wants to return it. Create a "
        f"return label for that order and give me the label id.",
        [{"tool": "crm_find_customer_by_email", "args": {"email": ct["email"]}},
         {"tool": "crm_list_orders", "args": {"customer_id": c["customer_id"]}},
         {"tool": "shipping_create_return_label", "args": {"order_id": o["order_id"]}}],
        ["crm_get_order", "shipping_find_shipments_for_order", "crm_get_customer"], [W.stable_id("RL", o["order_id"])])

    # 15 credit to the customer behind an invoice
    inv = pick(list(w.invoices.values()), lambda i: i["status"] == "paid")
    amount = 50 + 25 * rng.randrange(8)
    add("issue_credit", f"Issue a ${amount} credit, reason \"late delivery\", to the customer who was billed on invoice "
        f"{inv['invoice_id']}. Give me the credit id.",
        [{"tool": "billing_get_invoice", "args": {"invoice_id": inv["invoice_id"]}},
         {"tool": "billing_issue_credit", "args": {"customer_id": inv["customer_id"], "amount": amount}}],
        ["crm_get_customer"], [W.stable_id("CR", inv["customer_id"], f"{float(amount):.2f}")])

    # 16 reschedule an undelivered shipment
    s = pick(list(w.shipments.values()), lambda s: not s["delivered_date"])
    new = (W.TODAY + dt.timedelta(days=3 + rng.randrange(5))).isoformat()
    add("reschedule", f"Please move the delivery of order {s['order_id']} to {new} and give me the confirmation id.",
        [{"tool": "shipping_find_shipments_for_order", "args": {"order_id": s["order_id"]}},
         {"tool": "shipping_reschedule_delivery", "args": {"shipment_id": s["shipment_id"], "new_date": new}}],
        ["shipping_get_shipment", "shipping_track", "crm_get_order"], [W.stable_id("RSC", s["shipment_id"], new)])

    # 17 size of the manager's team
    e = pick(emps, lambda e: e["manager_id"] and emp_ok(e) and w.employees[e["manager_id"]]["manager_id"])
    m = w.employees[e["manager_id"]]
    n = sum(1 for x in emps if x["manager_id"] == m["employee_id"])
    add("team_size", f"How many people report directly to {e['name']}'s manager?",
        [{"tool": "hr_search_employees", "args": {}}, {"tool": "hr_list_direct_reports", "args": {"employee_id": m["employee_id"]}}],
        ["hr_get_employee", "hr_get_manager", "hr_list_department"], numbers=[(n, 0)])

    # 18 capacity of the room of a meeting
    v = pick(list(w.events.values()))
    room = w.rooms[v["room_id"]]
    add("room_capacity", f"Which room is the \"{v['title']}\" meeting in, and how many people does that room hold?",
        [{"tool": "calendar_search_events", "args": {}}, {"tool": "calendar_get_room", "args": {"room_id": room["room_id"]}}],
        ["calendar_get_event", "calendar_list_rooms"], [room["name"]], [(room["capacity"], 0)])

    # 19 tax rate in the customer's region
    c = pick(cust)
    add("tax_rate", f"What sales tax rate applies to invoices for {c['company']}?",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "billing_get_tax_rate", "args": {"region": c["region"]}}],
        ["crm_get_customer"], numbers=[(W.REGION_TAX[c["region"]], 0)])

    # 20 PTO request
    e = pick(emps, emp_ok)
    d1 = (W.TODAY + dt.timedelta(days=20 + rng.randrange(10))).isoformat()
    d2 = (dt.date.fromisoformat(d1) + dt.timedelta(days=2 + rng.randrange(4))).isoformat()
    add("pto_request", f"Submit a paid-time-off request for {e['name']} from {d1} to {d2}, and give me the request id.",
        [{"tool": "hr_search_employees", "args": {}},
         {"tool": "hr_submit_pto_request", "args": {"employee_id": e["employee_id"], "start_date": d1, "end_date": d2}}],
        ["hr_get_employee", "hr_get_pto_balance"], [W.stable_id("PTO", e["employee_id"], d1, d2)])

    # 21 SLA of the newest open ticket
    c = pick(cust, lambda c: len(open_t(c)) >= 2)
    sla_customer = c["customer_id"]
    newest = max(open_t(c), key=lambda t: t["created_at"])
    due = newest["sla_due_at"]
    add("ticket_sla", f"When is the SLA due for {c['company']}'s newest open support ticket? Give the ticket id and the "
        f"due date and time (UTC).",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "tickets_list_for_customer", "args": {"customer_id": c["customer_id"]}},
         {"tool": "tickets_get_sla", "args": {"ticket_id": newest["ticket_id"]}}],
        ["tickets_get", "crm_get_customer"], [newest["ticket_id"], due[:10], due[11:16]])

    # 22 who signed for a delivery
    s = pick(list(w.shipments.values()), lambda s: s["delivered_date"])
    add("delivery_proof", f"Who signed for the delivery of order {s['order_id']}?",
        [{"tool": "shipping_find_shipments_for_order", "args": {"order_id": s["order_id"]}},
         {"tool": "shipping_get_delivery_proof", "args": {"shipment_id": s["shipment_id"]}}],
        ["shipping_get_shipment", "shipping_track", "crm_get_order"],
        # "front desk (Brandt)": place and name separately, so "Brandt at the front desk" also passes
        s["signed_by"].rstrip(")").split(" (", 1))

    # 23 carrier's average delivery time in the month the order shipped
    s = pick(list(w.shipments.values()), lambda s: s["delivered_date"])
    month = s["ship_date"][:7]
    avg = W.analytics_avg_delivery_days(s["carrier"], month)["avg_delivery_days"]
    add("carrier_avg", f"For the carrier that shipped order {s['order_id']}, what was its average delivery time in days "
        f"for shipments sent in the month that order shipped?",
        [{"tool": "shipping_find_shipments_for_order", "args": {"order_id": s["order_id"]}},
         {"tool": "analytics_avg_delivery_days", "args": {"carrier_code": s["carrier"], "month": month}}],
        ["shipping_get_shipment", "shipping_track", "shipping_get_carrier"], numbers=[(avg, 0.01)])

    # 24 comment on the newest open ticket
    c = pick(cust, lambda c: len(open_t(c)) >= 1 and c["customer_id"] != sla_customer)
    newest = max(open_t(c), key=lambda t: t["created_at"])
    add("ticket_comment", f"Add the comment \"Customer confirmed the fix works\" to {c['company']}'s newest open support "
        f"ticket, and tell me the comment id.",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "tickets_list_for_customer", "args": {"customer_id": c["customer_id"]}},
         {"tool": "tickets_add_comment", "args": {"ticket_id": newest["ticket_id"]}}],
        ["tickets_get", "crm_get_customer"], [W.stable_id("CMT", newest["ticket_id"])])

    # 25 reminder for the oldest overdue invoice
    c = pick(cust, lambda c: len(overdue(c)) >= 2 and len({i["issued_date"] for i in overdue(c)}) == len(overdue(c)))
    oldest = min(overdue(c), key=lambda i: i["issued_date"])
    add("invoice_reminder", f"Send a payment reminder for {c['company']}'s oldest overdue invoice, and tell me the "
        f"invoice number and the reminder id.",
        [{"tool": "crm_search_customers", "args": {}}, {"tool": "billing_list_invoices", "args": {"customer_id": c["customer_id"]}},
         {"tool": "billing_send_invoice_reminder", "args": {"invoice_id": oldest["invoice_id"]}}],
        ["billing_list_overdue_invoices", "billing_get_invoice", "crm_get_customer"],
        [oldest["invoice_id"], W.stable_id("REM", oldest["invoice_id"])])
    return tasks


def skill_body(domain: str) -> str:
    names = ", ".join(t.name for t in W.TOOLS if t.domain == domain)
    return f"# {domain}\n\nUse this skill for {W.DOMAIN_TITLES[domain].split(':', 1)[1].strip()}.\n\nTools: {names}.\n"


def write_skills() -> None:
    for domain in W.DOMAINS:
        desc = W.DOMAIN_TITLES[domain]
        sam = OUT / "skills-sam" / domain
        da = OUT / "skills-da" / domain
        sam.mkdir(parents=True, exist_ok=True)
        da.mkdir(parents=True, exist_ok=True)
        (sam / "SKILL.md").write_text(
            f"---\nname: {domain}\ndescription: \"{desc}\"\ntools:\n  - tool_type: mcp\n    connection_params:\n"
            f"      type: stdio\n      command: \"${{BENCH_MCP_PYTHON}}\"\n"
            f"      args: [\"${{BENCH_ROOT}}/manytools/mcp_server.py\", \"{domain}\"]\n---\n\n{skill_body(domain)}")
        include = " ".join(t.name for t in W.TOOLS if t.domain == domain)
        (da / "SKILL.md").write_text(
            f"---\nname: {domain}\ndescription: \"{desc}\"\nmetadata:\n  include_tools: \"{include}\"\n---\n\n{skill_body(domain)}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tasks = build(random.Random(SEED))
    with (OUT / "tasks.jsonl").open("w") as f:
        for i, t in enumerate(tasks):
            spec = {"taskId": f"mt-{i + 1:02d}-{t['type']}", "mode": "manytools", "turns": [t["text"]],
                    **{k: v for k, v in t.items() if k != "text"}}
            f.write(json.dumps(spec) + "\n")
    write_skills()
    print(len(tasks), "tasks;", "skills:", ", ".join(W.DOMAINS))


if __name__ == "__main__":
    main()
