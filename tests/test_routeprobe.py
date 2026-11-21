from datasets_registry import load_specs
from routeprobe.grade import grade, grade_route

SPECS = {s["taskId"]: s for s in load_specs("routeprobe", "pilot", "sam")}


def calls(*names):
    return [{"response": {"text": "", "toolCalls": list(names)}}]


def test_the_right_peer_and_the_facts_pass():
    spec = SPECS["rp-hr-1"]
    record = {"grade": grade(spec, [{"text": "You get 23 vacation days."}], {})}
    assert grade_route(spec, record, calls("peer_HRPolicy"))["pass"] is True


def test_a_wrong_or_extra_peer_fails_the_route():
    spec = SPECS["rp-hr-1"]
    record = {"grade": grade(spec, [{"text": "You get 23 vacation days."}], {})}
    result = grade_route(spec, record, calls("peer_HRPolicy", "peer_TravelDesk"))
    assert result["pass"] is False and result["wrongPeers"] == ["peer_TravelDesk"]


def test_a_two_peer_question_needs_both_and_a_general_one_needs_none():
    two = SPECS["rp-two-1"]
    record = {"grade": grade(two, [{"text": "240 dollars; 23 days"}], {})}
    assert grade_route(two, record, calls("peer_TravelDesk", "peer_HRPolicy"))["pass"] is True
    assert grade_route(two, record, calls("peer_TravelDesk"))["missedPeers"] == ["peer_HRPolicy"]
    none = SPECS["rp-none-1"]
    record = {"grade": grade(none, [{"text": "51"}], {})}
    assert grade_route(none, record, calls())["pass"] is True
    assert grade_route(none, record, calls("peer_Legal"))["pass"] is False


def test_tool_calls_that_are_not_peers_are_ignored():
    spec = SPECS["rp-it-1"]
    record = {"grade": grade(spec, [{"text": "vpn-east.example.internal"}], {})}
    assert grade_route(spec, record, calls("load_artifact", "peer_ITHelpdesk"))["pass"] is True
