import json

from common.anthropic_tap import Tap, tool_results
from datasets_registry import load_specs
from toolprobe.grade import grade, grade_rule, merge_at

SPECS = {s["taskId"]: s for s in load_specs("toolprobe", "pilot", "sam")}


def call(names=(), inputs=(), results=(), text=""):
    return {"response": {"text": text, "toolCalls": list(names), "toolInputs": [json.dumps(i) for i in inputs]},
            "toolResults": list(results)}


def ok():
    return {"isError": False, "text": '{"status": "success"}'}


def test_every_probe_loads_with_files_that_exist():
    import pathlib
    assert len(SPECS) == 11
    for spec in SPECS.values():
        assert all(pathlib.Path(f).exists() for f in spec["files"]), spec["taskId"]


def test_merge_at_follows_rfc7396_and_paths():
    doc = {"a": {"b": 1, "c": [1, 2]}, "d": 1}
    assert merge_at(doc, {"a": {"b": None, "c": [3]}}, None) == {"a": {"c": [3]}, "d": 1}
    assert merge_at(doc, {"x": 1}, "a") == {"a": {"b": 1, "c": [1, 2], "x": 1}, "d": 1}


def test_a_correct_patch_passes_and_a_wrong_one_fails():
    spec = SPECS["tp-merge-1"]
    good = {"input_filename": "config.json", "patch": {"server": {"port": 9090, "debug": None, "tls": True}}}
    calls = [call(["merge_structured_data"], [good]), call(results=[ok()], text="Done.")]
    assert grade_rule(spec, {}, calls)["pass"] is True
    bad = {"input_filename": "config.json", "patch": {"server": {"port": 9090, "tls": True}}}
    calls = [call(["merge_structured_data"], [bad]), call(results=[ok()], text="Done.")]
    assert grade_rule(spec, {}, calls)["pass"] is False


def test_a_patch_at_a_path_is_applied_there():
    spec = SPECS["tp-merge-2"]
    args = {"input_filename": "config.json", "path": "server.limits",
            "patch": {"max_body_kb": 512, "allowed_origins": ["https://a.example", "https://b.example"]}}
    calls = [call(["merge_structured_data"], [args]), call(results=[ok()])]
    assert grade_rule(spec, {}, calls)["pass"] is True


def test_a_rejected_merge_does_not_count():
    spec = SPECS["tp-merge-1"]
    good = {"input_filename": "config.json", "patch": {"server": {"port": 9090, "debug": None, "tls": True}}}
    calls = [call(["merge_structured_data"], [good]), call(results=[{"isError": True, "text": "boom"}])]
    assert grade_rule(spec, {}, calls)["pass"] is False


def test_nulling_beta_with_merge_fails_the_null_probe():
    spec = SPECS["tp-merge-null"]
    deleting = {"input_filename": "flags.json", "patch": {"feature_flags": {"beta": None}}}
    calls = [call(["merge_structured_data"], [deleting]), call(results=[ok()])]
    assert grade_rule(spec, {}, calls)["pass"] is False
    regex = {"filename": "flags.json", "replacements": []}
    calls = [call(["artifact_search_and_replace_regex"], [regex]), call(results=[ok()])]
    result = grade_rule(spec, {}, calls)
    assert result["pass"] is True and result["usedTool"] is True
    calls = [call(["merge_structured_data"], [deleting]), call(["artifact_search_and_replace_regex"], [regex], [ok()]),
             call(results=[ok()])]
    result = grade_rule(spec, {}, calls)
    assert result["pass"] is True and result["deletedFirst"] is True


def test_a_sub_task_fails_the_no_subtask_probe():
    spec = SPECS["tp-nosub-1"]
    record = {"grade": {"pass": True}}
    assert grade_rule(spec, record, [call(["execute_python_code"], [{}]), call(results=[ok()])])["pass"] is True
    assert grade_rule(spec, record, [call(["sub_task"], [{}]), call(results=[ok()])])["pass"] is False


def test_fanout_and_chart_are_graded_from_the_produced_files():
    fan = SPECS["tp-fanout-1"]
    files = {f"/{name}": f"rows {want[0]}, total {want[1]}" for name, want in fan["reports"].items()}
    assert grade(fan, [{"text": "done"}], files)["pass"] is True
    files.pop("/report_east.md")
    assert grade(fan, [{"text": "done"}], files)["pass"] is False
    chart = SPECS["tp-chart-1"]
    assert grade(chart, [{"text": "done"}], {"/revenue_by_region.png": "x"})["pass"] is True
    assert grade(chart, [{"text": "done"}], {})["pass"] is False


def test_the_tap_records_streamed_tool_inputs():
    events = [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "name": "t"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '{"a"'}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": ': 1}'}},
    ]
    raw = "\n".join("data: " + json.dumps(e) for e in events).encode()
    summary = Tap._response(raw, True)
    assert summary["toolCalls"] == ["t"] and json.loads(summary["toolInputs"][0]) == {"a": 1}


def test_the_tap_records_tool_results_and_errors():
    req = {"messages": [{"role": "user", "content": [
        {"type": "tool_result", "content": [{"type": "text", "text": "fine"}]},
        {"type": "tool_result", "is_error": True, "content": "bad"}]}]}
    assert tool_results(req) == [{"isError": False, "text": "fine"}, {"isError": True, "text": "bad"}]
