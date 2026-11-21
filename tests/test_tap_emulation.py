from common.anthropic_tap import emulate_automatic_caching

MARK = {"type": "ephemeral"}


def test_emulation_moves_top_level_mark_to_last_block():
    req = {"cache_control": MARK,
           "system": [{"type": "text", "text": "s", "cache_control": MARK}],
           "messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"},
                        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "r"}]}]}
    assert emulate_automatic_caching(req)
    assert "cache_control" not in req
    assert req["messages"][-1]["content"][-1]["cache_control"] == MARK


def test_emulation_wraps_a_string_message():
    req = {"cache_control": MARK, "messages": [{"role": "user", "content": "hi"}]}
    assert emulate_automatic_caching(req)
    assert req["messages"][-1]["content"] == [{"type": "text", "text": "hi", "cache_control": MARK}]


def test_emulation_respects_the_four_mark_limit():
    req = {"cache_control": MARK, "system": [{"type": "text", "text": "s", "cache_control": MARK}] * 4,
           "messages": [{"role": "user", "content": "hi"}]}
    assert not emulate_automatic_caching(req)
    assert "cache_control" not in req and req["messages"][-1]["content"] == "hi"
