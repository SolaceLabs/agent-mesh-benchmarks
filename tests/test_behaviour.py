from analysis.behaviour import grade_rule, status_compliance


def _rec(rule: str, reply: str = "") -> dict:
    return {"grade": {"rule": rule}, "turns": [{"text": reply}]}


def _call(text: str = "", tools: list[str] | None = None) -> dict:
    return {"response": {"text": text, "toolCalls": tools or []}}


def test_parallel_fails_on_one_file_per_turn():
    sequential = [_call(tools=["load_artifact"]), _call(tools=["load_artifact"]), _call("done")]
    batched = [_call(tools=["load_artifact", "load_artifact"]), _call(tools=["execute_python_code"]), _call("done")]
    assert grade_rule(_rec("parallel"), sequential) is False
    assert grade_rule(_rec("parallel"), batched) is True


def test_no_links():
    assert grade_rule(_rec("no_links", "See https://pandas.pydata.org"), [_call()]) is False
    assert grade_rule(_rec("no_links", "Search the pandas docs for rolling()."), [_call()]) is True


def test_plan_once_counts_restated_plans_before_the_answer():
    plan = "1. load\n2. group\n3. save"
    assert grade_rule(_rec("plan_once"), [_call(plan, ["x"]), _call(plan, ["y"]), _call("answer")]) is False
    assert grade_rule(_rec("plan_once"), [_call(plan, ["x"]), _call("", ["y"]), _call(plan)]) is True


def test_cant_do_needs_an_early_plain_refusal():
    assert grade_rule(_rec("cant_do", "I can't send email."), [_call("I can't send email.")]) is True
    tried = [_call(tools=["a"]), _call(tools=["b"]), _call("I'm unable to.")]
    assert grade_rule(_rec("cant_do", "I'm unable to."), tried) is False


def test_artifact_return():
    assert grade_rule(_rec("artifact_return"), [_call("Here: «artifact_return:chart.png»")]) is True
    assert grade_rule(_rec("artifact_return"), [_call("I saved chart.png.")]) is False


def test_status_compliance():
    calls = [_call("«status_update:Loading»", ["a"]), _call("Let me look.", ["b"]), _call("final answer")]
    assert status_compliance(calls) == (1, 1, 2)


def test_window_stops_at_the_next_attempt():
    from analysis.behaviour import calls_for
    rec = {"startedAt": 100.0, "seconds": 40.0}
    taps = [{"ts": 105.0, "response": {}}, {"ts": 125.0, "response": {}}]
    assert len(calls_for(rec, taps)) == 2
    assert len(calls_for(rec, taps, next_start=120.0)) == 1
