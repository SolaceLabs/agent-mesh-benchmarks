import asyncio
import json

import pytest

from datasets_registry import grade, load_specs
from manytools import grade as mg
from manytools import world as W
from manytools.gen import OUT, skill_body


def specs():
    return load_specs("manytools", "all", "sam")


def right_reply(spec):
    return " ".join(spec["expectStrings"] + [str(v) for v, _ in spec["expectNumbers"]])


def test_tasks_have_unique_ids_and_two_or_three_step_routes():
    s = specs()
    assert 20 <= len(s) <= 30
    assert len({t["taskId"] for t in s}) == len(s)
    for t in s:
        assert 1 <= len(t["required"]) <= 3
        assert t["expectStrings"] or t["expectNumbers"]
        for r in t["required"] + [{"tool": a} for a in t["allowed"]]:
            assert r["tool"] in W.BY_NAME


def test_known_right_passes_known_wrong_and_null_fail():
    for t in specs():
        assert grade(t, [{"text": right_reply(t)}], {})["pass"], t["taskId"]
        assert not grade(t, [{"text": ""}], {})["pass"]
        assert not grade(t, [], {})["pass"]
        wrong = "I could not find it. " + " ".join(s[:-1] + "Z" for s in t["expectStrings"]) + " " + " ".join(
            str(v + 7) for v, _ in t["expectNumbers"])
        assert not grade(t, [{"text": wrong}], {})["pass"], t["taskId"]


def test_dates_and_small_numbers_written_out_in_prose_still_match():
    by_type = {t["type"]: t for t in specs()}
    sub = by_type["subscription"]
    seats, date = sub["expectNumbers"][0][0], sub["expectStrings"][0]
    y, m, d = date.split("-")
    month = mg.MONTHS[int(m) - 1].capitalize()
    assert grade(sub, [{"text": f"{seats} seats, renewing on {month} {int(d)}, {y}."}], {})["pass"]
    assert grade(sub, [{"text": f"{seats} seats, renewing {int(d)} {month[:3]} {y}."}], {})["pass"]
    assert not grade(sub, [{"text": f"{seats} seats, renewing on {month} {int(d) % 28 + 1}, {y}."}], {})["pass"]
    team = by_type["team_size"]
    n = int(team["expectNumbers"][0][0])
    assert grade(team, [{"text": f"{mg.NUMBER_WORDS[n].capitalize()} people report to them."}], {})["pass"]
    assert not grade(team, [{"text": f"{mg.NUMBER_WORDS[n + 1].capitalize()} people report to them."}], {})["pass"]
    assert mg.normalized("4:30 PM and 12:05 am").endswith("16:30 00:05")
    proof = by_type["delivery_proof"]
    place, name = proof["expectStrings"]
    assert grade(proof, [{"text": f"It was signed by {name} at the {place}."}], {})["pass"]


def test_required_calls_with_their_key_arguments_succeed_and_write_tools_return_the_expected_id():
    for t in specs():
        for r in t["required"]:
            if not r["args"]:
                continue
            spec = W.BY_NAME[r["tool"]]
            args = dict(r["args"])
            for k in spec.schema.get("required", []):
                args.setdefault(k, {"reason": "damaged", "text": "note", "subject": "s"}.get(k, "x"))
            out = json.loads(W.call(r["tool"], args))
            assert not (isinstance(out, dict) and "error" in out), (t["taskId"], r, out)
            if r is t["required"][-1] and t["type"] in ("create_ticket", "return_label", "issue_credit", "reschedule",
                                                        "pto_request", "ticket_comment"):
                assert any(str(v) in t["expectStrings"] for v in out.values()), (t["taskId"], out)


def test_lookup_answers_are_reachable_from_the_tools():
    by_type = {t["type"]: t for t in specs()}
    t = by_type["overdue_total"]
    cid = t["required"][1]["args"]["customer_id"]
    rows = json.loads(W.call("billing_list_invoices", {"customer_id": cid, "status": "overdue"}))
    assert round(sum(r["amount"] for r in rows), 2) == pytest.approx(t["expectNumbers"][0][0])
    t = by_type["stock_city"]
    stock = json.loads(W.call("inventory_get_stock", {"sku": t["required"][1]["args"]["sku"]}))["stock"]
    assert t["expectNumbers"][0][0] in stock.values()


def test_bad_calls_return_an_error_object_not_an_exception():
    assert "error" in json.loads(W.call("crm_get_customer", {"customer_id": "C-0"}))
    assert "error" in json.loads(W.call("crm_get_customer", {}))
    assert "error" in json.loads(W.call("crm_get_customer", {"customer_id": "C-2001", "bogus": 1}))


def test_results_stay_under_the_sam_save_threshold():
    big = [W.call("billing_list_overdue_invoices", {}), W.call("tickets_list_for_assignee", {"employee_id": "E-1002"}),
           W.call("crm_list_customers_by_tier", {"tier": "gold"}), W.call("calendar_search_events", {"query": "review"})]
    assert max(len(b) for b in big) < 8192


def test_trace_grading_counts_required_wrong_and_failed_calls():
    t = next(s for s in specs() if s["type"] == "ticket_assignee")
    tid, eid = t["required"][0]["args"]["ticket_id"], t["required"][1]["args"]["employee_id"]
    calls = [
        {"response": {"toolCalls": ["load_skill", "tickets_get"], "toolInputs": ['{"skill_name":"tickets"}', json.dumps({"ticket_id": tid})]}},
        {"response": {"toolCalls": ["crm_get_customer"], "toolInputs": ['{"customer_id":"C-0"}']},
         "toolResults": [{"text": "ok"}, {"text": "{}"}]},
        {"response": {"toolCalls": ["hr_get_employee"], "toolInputs": [json.dumps({"employee_id": eid})]},
         "toolResults": [{"text": '{"mcp_tool_output":{"content":[{"text":{"error":"customer not found"}}]}}'}]},
        {"response": {"toolCalls": []}, "toolResults": [{"text": "{}"}]},
    ]
    g = mg.grade_trace(t, calls)
    assert g["requiredCallsMet"] and g["requiredMet"] == 2
    assert g["wrongToolCalls"] == 1 and g["wrongTools"] == ["crm_get_customer"]
    assert g["failedDomainCalls"] == 1 and g["frameworkCalls"] == 1
    assert not mg.grade_trace(t, calls[1:])["requiredCallsMet"]


def test_both_arms_advertise_identical_tool_specs():
    from langchain_anthropic import convert_to_anthropic_tool

    from manytools.da import native_tools
    from manytools.mcp_server import build

    mcp = {t.name: (t.description, t.input_schema) for t in asyncio.run(build("all").list_tools())}
    da = {t.name: convert_to_anthropic_tool(t) for t in native_tools()}
    assert set(mcp) == set(da) == set(W.BY_NAME)
    for name, d in da.items():
        assert (d["description"], d["input_schema"]) == mcp[name], name
    assert json.loads(native_tools()[0].invoke({"query": "a"}))  # runs through world.call


def test_sam_and_da_skills_carry_the_same_text_and_tools():
    for d in W.DOMAINS:
        sam = (OUT / "skills-sam" / d / "SKILL.md").read_text()
        da = (OUT / "skills-da" / d / "SKILL.md").read_text()
        assert sam.endswith(skill_body(d)) and da.endswith(skill_body(d))
        assert f'"{d}"]' in sam
        names = da.split("include_tools: \"", 1)[1].split("\"", 1)[0].split()
        assert names == [t.name for t in W.TOOLS if t.domain == d]
