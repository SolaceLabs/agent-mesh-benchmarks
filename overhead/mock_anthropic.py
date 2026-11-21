"""A mock Anthropic Messages API with fixed, known latency, for measuring framework overhead.

  python -m overhead.mock_anthropic --port 11900 --log results/overhead/mock.jsonl

Every conversation turn costs the same model time on both frameworks: when the last message
carries a tool result the model answers with text, otherwise it calls one cheap built-in tool
(list_artifacts on Agent Mesh, ls on Deep Agents). Streaming and non-streaming both work.
Latency: TTFT_MS before the first byte, then TEXT_CHUNKS text deltas CHUNK_MS apart.
"""

import argparse
import asyncio
import json
import multiprocessing
import os
import time
import uuid

from aiohttp import web

TTFT_MS = int(os.environ.get("TTFT_MS", "300"))
TEXT_CHUNKS = int(os.environ.get("TEXT_CHUNKS", "20"))
CHUNK_MS = int(os.environ.get("CHUNK_MS", "10"))
# The one listing tool each framework ships: Agent Mesh's list_artifacts, Deep Agents' ls (also the
# shared tools MAF gets), Google ADK's EnvironmentToolset Execute. Same timing for all.
TOOL_PREFERENCE = ("list_artifacts", "ls", "Execute")
TOOL_INPUT = {"list_artifacts": {}, "ls": {"path": "/"}, "Execute": {"command": "ls /"}}
WORDS = "The files are listed above and the check is complete. ".split()

LOG = None


def _last_is_tool_result(req: dict) -> bool:
    last = (req.get("messages") or [{}])[-1]
    content = last.get("content")
    return last.get("role") == "user" and isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def _pick_tool(req: dict) -> str | None:
    names = {t.get("name") for t in req.get("tools") or []}
    return next((n for n in TOOL_PREFERENCE if n in names), None)


def _text() -> list[str]:
    return [" ".join(WORDS[i % len(WORDS)] for i in range(k * 3, k * 3 + 3)) + " " for k in range(TEXT_CHUNKS)]


def _usage(req: dict, out_tokens: int) -> dict:
    return {"input_tokens": len(json.dumps(req)) // 4, "output_tokens": out_tokens,
            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}


def _sse(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


async def messages(request: web.Request) -> web.StreamResponse:
    t0 = time.monotonic()
    req = await request.json()
    tool = None if _last_is_tool_result(req) else _pick_tool(req)
    kind = "tool" if tool else "text"
    msg_id = "msg_" + uuid.uuid4().hex[:20]
    model = req.get("model", "mock")
    await asyncio.sleep(TTFT_MS / 1000)
    chunks = [] if tool else _text()
    out_tokens = 20 if tool else 3 * TEXT_CHUNKS
    if req.get("stream"):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(_sse("message_start", {"type": "message_start", "message": {
            "id": msg_id, "type": "message", "role": "assistant", "model": model, "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": _usage(req, 1)}}))
        if tool:
            tid = "toolu_" + uuid.uuid4().hex[:20]
            await resp.write(_sse("content_block_start", {"type": "content_block_start", "index": 0,
                                  "content_block": {"type": "tool_use", "id": tid, "name": tool, "input": {}}}))
            await resp.write(_sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                                  "delta": {"type": "input_json_delta", "partial_json": json.dumps(TOOL_INPUT[tool])}}))
        else:
            await resp.write(_sse("content_block_start", {"type": "content_block_start", "index": 0,
                                  "content_block": {"type": "text", "text": ""}}))
            for c in chunks:
                await asyncio.sleep(CHUNK_MS / 1000)
                await resp.write(_sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                                      "delta": {"type": "text_delta", "text": c}}))
        await resp.write(_sse("content_block_stop", {"type": "content_block_stop", "index": 0}))
        await resp.write(_sse("message_delta", {"type": "message_delta",
                              "delta": {"stop_reason": "tool_use" if tool else "end_turn", "stop_sequence": None},
                              "usage": {"output_tokens": out_tokens}}))
        await resp.write(_sse("message_stop", {"type": "message_stop"}))
        await resp.write_eof()
    else:
        for _ in chunks:
            await asyncio.sleep(CHUNK_MS / 1000)
        content = ([{"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:20], "name": tool, "input": TOOL_INPUT[tool]}]
                   if tool else [{"type": "text", "text": "".join(chunks)}])
        resp = web.json_response({"id": msg_id, "type": "message", "role": "assistant", "model": model,
                                  "content": content, "stop_reason": "tool_use" if tool else "end_turn",
                                  "stop_sequence": None, "usage": _usage(req, out_tokens)})
    if LOG:
        system = req.get("system")
        head = system[:60] if isinstance(system, str) else (json.dumps(system)[:60] if system else "")
        LOG.write(json.dumps({"t": time.time(), "seconds": round(time.monotonic() - t0, 4), "kind": kind,
                              "stream": bool(req.get("stream")), "messages": len(req.get("messages") or []),
                              "tools": len(req.get("tools") or []), "requestBytes": len(json.dumps(req)),
                              "systemHead": head}) + "\n")
        LOG.flush()
    return resp


async def count_tokens(request: web.Request) -> web.Response:
    req = await request.json()
    return web.json_response({"input_tokens": len(json.dumps(req)) // 4})


async def models(_: web.Request) -> web.Response:
    return web.json_response({"data": [{"id": "claude-sonnet-5-5", "type": "model"}], "has_more": False})


def serve(host: str, port: int, log: str | None, reuse_port: bool) -> None:
    global LOG
    if log:
        LOG = open(log, "a")
    app = web.Application(client_max_size=64 * 1024 * 1024)
    app.router.add_post("/v1/messages", messages)
    app.router.add_post("/v1/messages/count_tokens", count_tokens)
    app.router.add_get("/v1/models", models)
    web.run_app(app, host=host, port=port, access_log=None, print=None, backlog=1024, reuse_port=reuse_port)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--log")
    ap.add_argument("--workers", type=int, default=1,
                    help="processes sharing the port (SO_REUSEPORT), so the mock never caps throughput")
    args = ap.parse_args()
    if args.workers == 1:
        serve(args.host, args.port, args.log, False)
        return
    procs = [multiprocessing.Process(target=serve, args=(args.host, args.port, args.log, True))
             for _ in range(args.workers)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()


if __name__ == "__main__":
    main()
