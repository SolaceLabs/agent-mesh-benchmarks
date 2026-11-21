import json

from arms.da.agent import call_usage_from_message
from common.anthropic_tap import Tap


def _sse(*events) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def test_streamed_usage_merges_start_and_final_delta():
    raw = _sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 12, "cache_read_input_tokens": 9000,
                                                        "cache_creation_input_tokens": 400, "output_tokens": 1}}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "hi"}},
        {"type": "message_delta", "usage": {"output_tokens": 57}},
    )
    u = Tap._usage(raw, streamed=True)
    assert u == {"input_tokens": 12, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 400,
                 "output_tokens": 57}


def test_non_streamed_usage():
    assert Tap._usage(json.dumps({"usage": {"input_tokens": 5}}).encode(), streamed=False) == {"input_tokens": 5}


def test_streamed_response_summary_keeps_text_and_tool_calls_in_order():
    raw = _sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "«status_update:"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Loading»"}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "name": "load_artifact"}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{}"}},
        {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "name": "load_artifact"}},
    )
    assert Tap._response(raw, streamed=True) == {"text": "«status_update:Loading»",
                                                 "toolCalls": ["load_artifact", "load_artifact"],
                                                 "toolInputs": ["{}", ""]}


def test_openai_streamed_usage_and_response():
    def chunk(**kw):
        return "data: " + json.dumps(kw) + "\n\n"
    raw = (chunk(choices=[{"index": 0, "delta": {"content": "Loading "}}])
           + chunk(choices=[{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"name": "load_artifact", "arguments": ""}}]}}])
           + chunk(choices=[{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}}])
           + chunk(choices=[{"index": 0, "delta": {"tool_calls": [{"index": 1, "function": {"name": "query_data_with_sql"}}]}}])
           + chunk(choices=[], usage={"prompt_tokens": 1200, "completion_tokens": 80,
                                      "prompt_tokens_details": {"cached_tokens": 1000}})
           + "data: [DONE]\n\n").encode()
    assert Tap._usage(raw, streamed=True) == {"input_tokens": 200, "cache_read_input_tokens": 1000,
                                              "cache_creation_input_tokens": 0, "output_tokens": 80,
                                              "reasoning_tokens": 0}
    assert Tap._response(raw, streamed=True) == {"text": "Loading ", "toolCalls": ["load_artifact", "query_data_with_sql"]}


def test_openai_usage_with_bedrock_cache_writes():
    raw = json.dumps({"choices": [{"message": {"content": "OK"}}],
                      "usage": {"prompt_tokens": 1200, "completion_tokens": 30,
                                "completion_tokens_details": {"reasoning_tokens": 12},
                                "prompt_tokens_details": {"cached_tokens": 800, "cache_write_tokens": 300}}}).encode()
    assert Tap._usage(raw, streamed=False) == {"input_tokens": 100, "cache_read_input_tokens": 800,
                                               "cache_creation_input_tokens": 300, "output_tokens": 30,
                                               "reasoning_tokens": 12}


def test_unstreamed_response_summary():
    raw = json.dumps({"content": [{"type": "text", "text": "done"}, {"type": "tool_use", "name": "ls"}]}).encode()
    assert Tap._response(raw, streamed=False) == {"text": "done", "toolCalls": ["ls"], "toolInputs": ["{}"]}


def test_gemini_usage_model_and_response():
    from common.anthropic_tap import gemini_model, gemini_usage, tool_count

    chunks = [{"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "Hello"}]}}]},
              {"candidates": [{"content": {"parts": [{"functionCall": {"name": "load_artifact", "args": {}}}]}}],
               "usageMetadata": {"promptTokenCount": 9000, "cachedContentTokenCount": 7000,
                                 "candidatesTokenCount": 40, "thoughtsTokenCount": 60}}]
    raw = "".join("data: " + json.dumps(c) + "\r\n\r\n" for c in chunks).encode()
    assert gemini_usage(raw) == {"input_tokens": 2000, "cache_read_input_tokens": 7000,
                                 "cache_creation_input_tokens": 0, "output_tokens": 100, "reasoning_tokens": 60}
    assert Tap._response(raw, streamed=True) == {"text": "Hello", "toolCalls": ["load_artifact"]}
    assert gemini_model("/v1beta/models/gemini-4-neon:streamGenerateContent?alt=sse&key=secret") == "gemini-4-neon"
    assert tool_count({"tools": [{"functionDeclarations": [{"name": "a"}, {"name": "b"}]}]}) == 2


class _Msg:
    def __init__(self, response_metadata=None, usage_metadata=None):
        self.response_metadata = response_metadata or {}
        self.usage_metadata = usage_metadata


def test_da_usage_prefers_raw_block():
    m = _Msg({"usage": {"input_tokens": 12, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 400,
                        "output_tokens": 57}})
    u, source = call_usage_from_message(m)
    assert source == "raw" and (u.uncached, u.cache_read, u.cache_write, u.output) == (12, 9000, 400, 57)


def test_da_usage_metadata_total_is_split_into_parts():
    m = _Msg(usage_metadata={"input_tokens": 9412, "output_tokens": 57,
                             "input_token_details": {"cache_read": 9000, "cache_creation": 0,
                                                     "ephemeral_5m_input_tokens": 400}})
    u, source = call_usage_from_message(m)
    assert source == "usage_metadata" and (u.uncached, u.cache_read, u.cache_write) == (12, 9000, 400)
