import asyncio
import http.server
import json
import threading

import httpx

from datasets_registry import grade, load_specs
from overflow import api
from overflow.window_tap import WindowTap
from common import anthropic_tap

TEST_PORTS = (11591, 11592)


def spec():
    return load_specs("overflow", "all", "sam")[0]


def right(s):
    return " ".join(s["expectStrings"] + [str(v) for v, _ in s["expectNumbers"]])


def test_session_shape_and_reference_distances():
    s = spec()
    assert 40 <= len(s["turns"]) <= 80 and len(s["turns"]) == len(s["turnSpecs"])
    kinds = [t["type"] for t in s["turnSpecs"]]
    assert kinds.count("early_data") >= 5 and kinds.count("early_fact") >= 5 and kinds.count("fetch") >= 25
    for t in s["turnSpecs"]:
        if t["type"] == "early_data":
            assert t["distance"] >= 12
        if t["type"] == "early_fact":
            assert t["distance"] >= 15
    total = sum(t.get("bytes", 0) for t in s["turnSpecs"])
    assert total / 2.45 > 4 * 200_000  # ~2.45 bytes per token: whole history is several windows


def test_each_question_has_exactly_one_answer_in_its_batch():
    for t in spec()["turnSpecs"]:
        if "batch" not in t:
            continue
        b = api.batch(*t["batch"])
        levels = [e["level"] for e in b["entries"]]
        assert levels.count("FATAL") == 1
        assert sum("circuit breaker" in e["msg"] for e in b["entries"]) == 1
        assert sum("config reloaded" in e["msg"] for e in b["entries"]) == 1
        ids = [e["request_id"] for e in b["entries"]]
        assert len(ids) == len(set(ids))
        text = api.get_service_logs(*t["batch"])
        for s in t["expectStrings"]:
            assert s in text


def test_batch_sizes_are_30_to_150_kb():
    sizes = [len(api.get_service_logs(s, f"2026-11-03T{h:02d}")) for s in api.SERVICES for h in range(24)]
    assert 29_000 <= min(sizes) and max(sizes) <= 150_000


def test_known_right_passes_wrong_and_null_fail():
    s = spec()
    turns = [{"text": right(t)} for t in s["turnSpecs"]]
    g = grade(s, turns, {})
    assert g["pass"] and g["early"] == [g["early"][1], g["early"][1]]
    assert grade(s, [], {})["turnsPassed"] == 0
    assert grade(s, [{"text": ""}] * len(turns), {})["turnsPassed"] == 0
    wrong = [{"text": "not sure, maybe " + " ".join(x[:-1] for x in t["expectStrings"])} for t in s["turnSpecs"]]
    assert grade(s, wrong, {})["turnsPassed"] == 0


def test_first_n_set_truncates():
    s = load_specs("overflow", "first25", "da")[0]
    assert len(s["turns"]) == len(s["turnSpecs"]) == 25


def test_both_arms_advertise_identical_tool_specs():
    from langchain_anthropic import convert_to_anthropic_tool

    from overflow.mcp_server import build, native_tools

    mcp = {t.name: (t.description, t.input_schema) for t in asyncio.run(build().list_tools())}
    da = {t.name: convert_to_anthropic_tool(t) for t in native_tools()}
    assert mcp.keys() == da.keys() == {"get_service_logs", "list_services"}
    for n, d in da.items():
        assert (d["description"], d["input_schema"]) == mcp[n]
    assert json.loads(native_tools()[0].invoke({"service": "auth", "hour": "2026-11-03T01"}))["count"] > 100


class FakeUpstream(http.server.BaseHTTPRequestHandler):
    """Answers /v1/messages with a prompt of `tokens` tokens, streamed or not."""

    protocol_version = "HTTP/1.1"
    tokens = 0

    def log_message(self, *a):
        return

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        usage = {"input_tokens": 10, "cache_read_input_tokens": FakeUpstream.tokens - 10, "output_tokens": 1}
        if body.get("stream"):
            events = [{"type": "message_start", "message": {"usage": usage}},
                      {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "ok"}},
                      {"type": "message_delta", "usage": {"output_tokens": 1}}]
            raw = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
            ctype = "text/event-stream"
        else:
            raw = json.dumps({"type": "message", "content": [{"type": "text", "text": "ok"}], "usage": usage}).encode()
            ctype = "application/json"
        self.send_response(200)
        self.send_header("content-length", str(len(raw)))
        self.send_header("content-type", ctype)
        self.end_headers()
        self.wfile.write(raw)


def test_window_tap_rejects_over_window_and_relays_under(tmp_path):
    up = anthropic_tap.Server(("127.0.0.1", TEST_PORTS[0]), FakeUpstream)
    threading.Thread(target=up.serve_forever, daemon=True).start()

    class T(WindowTap):
        pass

    T.window, T.upstream = 1000, f"http://127.0.0.1:{TEST_PORTS[0]}"
    T.log_path, T.side_path = tmp_path / "tap.jsonl", tmp_path / "tap.window.jsonl"
    tap = anthropic_tap.Server(("127.0.0.1", TEST_PORTS[1]), T)
    threading.Thread(target=tap.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{TEST_PORTS[1]}/v1/messages"
    try:
        with httpx.Client() as c:  # one keep-alive connection across requests
            msg = {"model": "m", "max_tokens": 5, "messages": [{"role": "user", "content": "hi"}]}
            FakeUpstream.tokens = 1500
            r = c.post(url, json=msg)
            assert r.status_code == 400 and "prompt is too long: 1500 tokens > 1000 maximum" in r.text
            r = c.post(url, json={**msg, "stream": True})
            assert r.status_code == 400 and "prompt is too long" in r.text
            FakeUpstream.tokens = 900
            r = c.post(url, json={**msg, "stream": True})
            assert r.status_code == 200 and "message_delta" in r.text
            summ = {**msg, "messages": [{"role": "user", "content": "Context Extraction Assistant"}]}
            r = c.post(url, json=summ)
            assert r.status_code == 200 and json.loads(r.text)["usage"]["cache_read_input_tokens"] == 890
        for _ in range(50):  # sidecar lines land after the response is relayed
            if len(T.side_path.read_text().splitlines()) == 4:
                break
            threading.Event().wait(0.05)
        side = [json.loads(l) for l in T.side_path.read_text().splitlines()]
        assert [s["rejected"] for s in side] == [True, True, False, False]
        assert [s["promptTokens"] for s in side] == [1500, 1500, 900, 900]
        assert side[3]["summarizer"] == "da" and side[0]["rejectedUsage"]["cache_read_input_tokens"] == 1490
        logged = [json.loads(l) for l in T.log_path.read_text().splitlines()]
        assert [l["status"] for l in logged] == [400, 400, 200, 200]
        assert logged[2]["usage"]["output_tokens"] == 1
    finally:
        tap.shutdown()
        up.shutdown()
