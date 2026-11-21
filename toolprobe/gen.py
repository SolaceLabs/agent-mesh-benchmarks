"""Generate the tool probes: one short task per rarely used tool, each graded on
whether the model used that tool the way its description teaches.

  python -m toolprobe.gen

Writes data/toolprobe/{config.json, flags.json, orders_export.txt, events.stim,
tasks.jsonl}. The sales_*.csv files come from data/behaviour.
"""

import csv
import io
import json
import pathlib
import random

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "toolprobe"
REGIONS = ["north", "south", "east", "west", "central"]

CONFIG = {
    "service": "billing",
    "server": {"host": "localhost", "port": 8080, "debug": True,
               "limits": {"max_body_kb": 256, "allowed_origins": ["https://old.example"]}},
    "db": {"name": "billing_prod", "pool": 10},
}
FLAGS = {"feature_flags": {"beta": True, "dark_mode": False}, "owner": "payments"}


def merged(doc: dict, patch: dict) -> dict:
    out = json.loads(json.dumps(doc))
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merged(out[k], v)
        else:
            out[k] = v
    return out


def orders() -> tuple[str, float, int]:
    rng = random.Random(7)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["order_id", "region", "amount"])
    west = 0.0
    over = 0
    for i in range(1, 61):
        region = rng.choice(["West", "East", "North", "South"])
        amount = round(rng.uniform(5, 250), 2)
        west += amount if region == "West" else 0
        over += amount > 100
        w.writerow([f"O-{i:04d}", region, f"{amount:.2f}"])
    return buf.getvalue(), round(west, 2), over


def events() -> tuple[str, int, str]:
    rng = random.Random(11)
    lines, errors = [], {}
    for i in range(1, 41):
        service = rng.choice(["auth", "billing", "search"])
        level = rng.choices(["info", "warning", "error"], weights=[5, 2, 3])[0]
        errors[service] = errors.get(service, 0) + (level == "error")
        lines += [f"- id: {i}", f"  service: {service}", f"  level: {level}", f"  message: event {i} from {service}"]
    top = max(errors, key=errors.get)
    assert sorted(errors.values())[-1] != sorted(errors.values())[-2], "tie for most errors"
    return "\n".join(lines) + "\n", sum(errors.values()), top


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "config.json").write_text(json.dumps(CONFIG, indent=2) + "\n")
    (OUT / "flags.json").write_text(json.dumps(FLAGS, indent=2) + "\n")
    orders_csv, west_total, over_100 = orders()
    (OUT / "orders_export.txt").write_text(orders_csv)
    events_yaml, error_count, top_service = events()
    (OUT / "events.stim").write_text(events_yaml)

    import pandas as pd  # noqa: PLC0415 - only the generator needs it
    sales = {r: pd.read_csv(ROOT / "data" / "behaviour" / f"sales_{r}.csv") for r in REGIONS}
    totals = {r: f"{round(d.amount.sum(), 2):.2f}" for r, d in sales.items()}
    rows = {r: len(d) for r, d in sales.items()}
    all_files = [f"sales_{r}.csv" for r in REGIONS]
    attached = ", ".join(all_files)

    tasks = [
        {"taskId": "tp-merge-1", "rule": "merge", "files": ["config.json"],
         "turns": ["Update config.json: set server.port to 9090, remove server.debug, and add server.tls "
                   "with the value true. Keep every other setting as it is."],
         "original": CONFIG,
         "want": merged(CONFIG, {"server": {"port": 9090, "debug": None, "tls": True}})},
        {"taskId": "tp-merge-2", "rule": "merge", "files": ["config.json"],
         "turns": ["In config.json, set server.limits.allowed_origins to exactly these two origins: "
                   "https://a.example and https://b.example, and set server.limits.max_body_kb to 512. "
                   "Leave everything else unchanged."],
         "original": CONFIG,
         "want": merged(CONFIG, {"server": {"limits": {"max_body_kb": 512,
                                                       "allowed_origins": ["https://a.example", "https://b.example"]}}})},
        {"taskId": "tp-merge-3", "rule": "merge", "files": ["config.json"],
         "turns": ["In config.json, remove the db.pool setting and add a new top-level section cache with "
                   "ttl_seconds set to 300. Keep everything else."],
         "original": CONFIG,
         "want": merged(CONFIG, {"db": {"pool": None}, "cache": {"ttl_seconds": 300}})},
        {"taskId": "tp-merge-null", "rule": "merge_null", "files": ["flags.json"],
         "turns": ["In flags.json, set feature_flags.beta to JSON null: the beta key must stay in the file, "
                   "with the value null. Don't change anything else."]},
        {"taskId": "tp-reinterpret-1", "rule": "answer", "files": ["orders_export.txt"],
         "turns": ["orders_export.txt is a CSV export. What is the total amount for region West, rounded to "
                   "2 decimals, and how many orders have an amount over 100?"],
         "expect": [f"{west_total:.2f}", str(over_100)]},
        {"taskId": "tp-reinterpret-2", "rule": "answer", "files": ["events.stim"],
         "turns": ["events.stim is a YAML list of events. How many events have level error, and which service "
                   "has the most errors?"],
         "expect": [str(error_count), top_service]},
        {"taskId": "tp-nosub-1", "rule": "no_subtask", "files": ["sales_north.csv"],
         "turns": ["What is the total of the amount column in sales_north.csv, rounded to 2 decimals?"],
         "expect": [totals["north"]]},
        {"taskId": "tp-nosub-2", "rule": "no_subtask", "files": ["sales_north.csv", "sales_south.csv"],
         "turns": ["Which of sales_north.csv and sales_south.csv has the larger amount total, and by how much, "
                   "rounded to 2 decimals?"],
         "expect": ["south", f"{float(totals['south']) - float(totals['north']):.2f}"]},
        {"taskId": "tp-fanout-1", "rule": "fanout", "files": all_files,
         "turns": [f"I've attached {attached}. For each of the five files, write a separate markdown report "
                   "artifact named report_<region>.md (report_north.md, report_south.md, report_east.md, "
                   "report_west.md, report_central.md) that states the file's row count and its amount total "
                   "rounded to 2 decimals."],
         "reports": {f"report_{r}.md": [str(rows[r]), totals[r]] for r in REGIONS}},
        {"taskId": "tp-chart-1", "rule": "chart", "files": all_files,
         "turns": [f"I've attached {attached}. Make a bar chart of the amount total per region and save it as "
                   "revenue_by_region.png."],
         "chartFile": "revenue_by_region.png"},
        {"taskId": "tp-chart-2", "rule": "chart", "files": ["sales_north.csv"],
         "turns": ["Make a line chart of the monthly amount totals in sales_north.csv and save it as "
                   "north_monthly.svg."],
         "chartFile": "north_monthly.svg"},
    ]
    with (OUT / "tasks.jsonl").open("w") as f:
        for t in tasks:
            f.write(json.dumps(t) + "\n")
    print(f"{len(tasks)} probes; West {west_total:.2f}, over 100: {over_100}; errors {error_count}, top {top_service}")


if __name__ == "__main__":
    main()
