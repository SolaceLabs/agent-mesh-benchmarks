import csv
import datetime as dt
import json
import pathlib

import pytest

from datasets_registry import grade, load_specs
from uploadsession import data as D

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "uploadsession"
POLICY = json.loads((DATA / "policy.json").read_text())


def right_answer(spec: dict) -> str:
    return "Answer: " + " ".join([*spec.get("expectStrings", []), *(str(v) for v, _ in spec.get("expectNumbers", []))])


def test_file_sizes_match_the_family_brief():
    size = lambda f: (DATA / f).stat().st_size  # noqa: E731
    assert 300_000 <= size("shipments.csv") <= 2_000_000
    assert 100_000 <= size("carrier_policy_handbook.txt") <= 400_000
    assert 200_000 <= size("customers.json") <= 1_000_000
    assert size("fx_rates_2026-10.csv") <= 2048  # SAM inlines text uploads up to 2,048 bytes


def test_handbook_states_every_policy_fact_the_answers_use():
    text = (DATA / "carrier_policy_handbook.txt").read_text()
    for c, p in POLICY["carriers"].items():
        for level, days in p["sla"].items():
            assert f"    - {level}: {days} day" in text
        for region, add in p["adders"].items():
            assert f"{region}: add {add} day" in text
        assert f"{c} credits {p['credit_pct']:g}% of the shipment's cost" in text
        assert f"{c} pays ${p['claim_per_kg']:g} per kg of shipment weight, up to a maximum of ${p['claim_cap']}" in text
        assert f"heavier than {p['oversize_kg']} kg" in text
    assert f"additional {POLICY['platinum_extra_credit_pts']} percentage points" in text


def test_truth_recomputed_without_pandas():
    """Turns 1, 4, 5 and 6 from the raw CSV with the standard library."""
    spec = load_specs("uploadsession", "all", "sam")[0]
    rows = list(csv.DictReader((DATA / "shipments.csv").open()))
    assert spec["turnSpecs"][0]["expectNumbers"][0][0] == sum(r["status"] == "lost" for r in rows)
    text = spec["turns"][3]
    carrier = next(c for c in D.CARRIERS if f"for {c} ground" in text)
    region = next(r for r in D.REGIONS if f"the {r} region" in text)
    sla = POLICY["carriers"][carrier]["sla"]["ground"] + POLICY["carriers"][carrier]["adders"].get(region, 0)
    assert spec["turnSpecs"][3]["expectNumbers"][0][0] == sla
    late = [r for r in rows if r["carrier"] == carrier and r["service_level"] == "ground"
            and r["dest_region"] == region and r["status"] == "delivered"
            and (dt.date.fromisoformat(r["delivered_date"]) - dt.date.fromisoformat(r["ship_date"])).days > sla]
    assert spec["turnSpecs"][4]["expectNumbers"][0][0] == len(late)
    credit = round(sum(float(r["cost_usd"]) for r in late) * POLICY["carriers"][carrier]["credit_pct"] / 100, 2)
    assert spec["turnSpecs"][5]["expectNumbers"][0][0] == pytest.approx(credit, abs=0.01)


def test_each_arm_receives_attachments_at_the_same_turns():
    sam, da, paste = (load_specs("uploadsession", s, f)[0] for s, f in [("all", "sam"), ("all", "da"),
                                                                         ("paste", "da")])
    attached = [i for i, fs in enumerate(sam["turnFiles"]) if fs]
    assert attached == [i for i, fs in enumerate(da["turnFiles"]) if fs] == [0, 3, 6, 9]
    assert not any(paste["turnFiles"])
    for i in attached:
        name = pathlib.Path(sam["turnFiles"][i][0]).name
        assert f"I've attached {name}" in sam["turns"][i] and "{DATA_DIR}" not in sam["turns"][i]
        assert "{DATA_DIR}/" + name in da["turns"][i]
        assert (DATA / name).read_text() in paste["turns"][i]
    # apart from the attachment clause, the text is identical
    for s, d in zip(sam["turns"], da["turns"]):
        assert s.split(". ", 1)[-1] == d.split(". ", 1)[-1] or s == d
    with pytest.raises(ValueError):
        load_specs("uploadsession", "paste", "sam")


def test_grader_known_right_passes_known_wrong_and_null_fail():
    spec = load_specs("uploadsession", "all", "da")[0]
    n = len(spec["turns"])
    assert grade(spec, [{"text": "Working...\n" + right_answer(s)} for s in spec["turnSpecs"]], {})["turnsPassed"] == n
    wrong = []
    for s in spec["turnSpecs"]:
        if s.get("expectNumbers"):
            wrong.append({"text": "Answer: " + " ".join(str(round(v + 1.5, 2)) for v, _ in s["expectNumbers"])})
        else:
            wrong.append({"text": "Answer: " + " ".join(x[::-1] for x in s["expectStrings"])})
    assert grade(spec, wrong, {})["turnsPassed"] == 0
    assert grade(spec, [{"text": ""}] * n, {})["turnsPassed"] == 0
