"""Logging reverse proxy in front of the Anthropic API, shared by both arms.

  python -m common.anthropic_tap --port 8711 --log results/tap/sam.jsonl

Each request is forwarded unchanged (streaming passes through chunk by chunk)
and one JSON line is written per response: request size, message count, model,
and the provider's own usage block. Summed per task, this is the independent
check on each harness's accounting, and it is where per-call prompt size and
peak context come from. Request bodies and API keys are never logged.

Point Deep Agents at it with ChatAnthropic(base_url="http://127.0.0.1:<port>")
and SAM with the model block's api_base.
"""

import argparse
import http.server
import json
import os
import pathlib
import socket
import socketserver
import threading
import time
import zlib

import httpx

UPSTREAM = "https://api.anthropic.com"
HOP_HEADERS = {"host", "content-length", "connection", "transfer-encoding", "accept-encoding"}


class Tap(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log_path: pathlib.Path
    upstream: str = UPSTREAM
    emulate_auto_cache: bool = False
    dump_dir: pathlib.Path | None = None
    dump_limit = 0
    dumped = 0
    lock = threading.Lock()
    client = httpx.Client(timeout=httpx.Timeout(900.0, connect=30.0))

    def log_message(self, *args) -> None:
        return

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
        try:
            req = json.loads(body)
        except ValueError:
            req = {}
        started = time.time()
        usage: dict = {}
        emulated = False
        if self.emulate_auto_cache and "cache_control" in req:
            emulated = emulate_automatic_caching(req)
            body = json.dumps(req).encode()
        with self.client.stream("POST", self.upstream + self.path, content=body, headers=headers) as up:
            self.send_response(up.status_code)
            for k, v in up.headers.items():
                if k.lower() not in HOP_HEADERS:
                    self.send_header(k, v)
            self.send_header("transfer-encoding", "chunked")
            self.end_headers()
            buf = b""
            # ttfb is the provider's time to the first byte; relay_s is time spent
            # blocked writing to the client, so a slow-reading client cannot pass
            # for a slow provider.
            ttfb, relay_s = None, 0.0
            for chunk in up.iter_raw():
                if ttfb is None:
                    ttfb = time.time() - started
                w0 = time.time()
                self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                relay_s += time.time() - w0
                buf += chunk
            self.wfile.write(b"0\r\n\r\n")
            # The client gets the raw (possibly gzip) bytes; the summary needs them decoded.
            # The API compresses, the LiteLLM proxy did not, so this only matters direct.
            buf = decoded(buf, up.headers.get("content-encoding", ""))
        streamed = bool(req.get("stream")) or ":streamGenerateContent" in self.path
        usage = self._usage(buf, streamed)
        try:
            response = self._response(buf, streamed)
        except Exception:  # noqa: BLE001 - a summary must never break proxying
            response = {}
        record = {"ts": started, "seconds": round(time.time() - started, 3),
                  "ttfb": round(ttfb, 3) if ttfb is not None else None, "relaySeconds": round(relay_s, 3),
                  "path": self.path.split("?", 1)[0],
                  "status": up.status_code, "model": req.get("model") or gemini_model(self.path), "requestBytes": len(body),
                  "messages": len(req.get("messages") or req.get("contents") or []), "tools": tool_count(req),
                  "toolNames": [t.get("name") or (t.get("function") or {}).get("name")
                                for t in req.get("tools") or [] if isinstance(t, dict)],
                  "systemHead": system_head(req.get("system")),
                  "maxTokens": req.get("max_tokens") or req.get("max_completion_tokens"),
                  "thinking": req.get("thinking") or req.get("reasoning_effort") or req.get("reasoning"),
                  "hasTemperature": "temperature" in req, "usage": usage,
                  "cacheControlTopLevel": "cache_control" in req or emulated, "autoCacheEmulated": emulated,
                  "cacheMarks": {part: json.dumps(req.get(part) or []).count('"cache_control"')
                                 for part in ("system", "tools", "messages")},
                  "tag": self.headers.get("x-bench-tag"), "response": response,
                  "toolResults": tool_results(req)}
        with self.lock, self.log_path.open("a") as f:
            f.write(json.dumps(record) + "\n")
            # The counter lives on the class: the server builds a new handler per request.
            if self.dump_dir and Tap.dumped < self.dump_limit:
                Tap.dumped += 1
                (self.dump_dir / f"request-{Tap.dumped:03d}.json").write_text(json.dumps(req, indent=1))

    @staticmethod
    def _response(raw: bytes, streamed: bool) -> dict:
        """What the model produced in this call, for the behaviour graders: the
        visible text (capped) and the names of the tools it called, in order."""
        if b'"choices"' in raw:
            return openai_response(raw, streamed)
        if b'"candidates"' in raw or b'"usageMetadata"' in raw:
            return gemini_response(raw)
        text, tools, inputs = [], [], []
        if not streamed:
            for block in json.loads(raw).get("content") or []:
                if block.get("type") == "text":
                    text.append(block.get("text") or "")
                elif block.get("type") == "tool_use":
                    tools.append(block.get("name"))
                    inputs.append(json.dumps(block.get("input") or {}))
        else:
            partial: dict[int, list[str]] = {}
            for line in raw.decode(errors="replace").splitlines():
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:])
                except ValueError:
                    continue
                if ev.get("type") == "content_block_start":
                    block = ev.get("content_block") or {}
                    if block.get("type") == "tool_use":
                        tools.append(block.get("name"))
                        partial[ev.get("index", len(partial))] = []
                    elif block.get("type") == "text":
                        text.append(block.get("text") or "")
                elif ev.get("type") == "content_block_delta":
                    delta = ev.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        text.append(delta.get("text") or "")
                    elif delta.get("type") == "input_json_delta" and ev.get("index") in partial:
                        partial[ev["index"]].append(delta.get("partial_json") or "")
            inputs = ["".join(parts) for _, parts in sorted(partial.items())]
        return {"text": "".join(text)[:RESPONSE_TEXT_CAP], "toolCalls": tools,
                "toolInputs": [i[:TOOL_INPUT_CAP] for i in inputs]}

    @staticmethod
    def _usage(raw: bytes, streamed: bool) -> dict:
        """Provider usage for the response: input/cache fields from message_start,
        output from the last message_delta (both cumulative per Anthropic's spec)."""
        if b'"choices"' in raw:
            return openai_usage(raw, streamed)
        if b'"usageMetadata"' in raw:
            return gemini_usage(raw)
        if not streamed:
            try:
                return json.loads(raw).get("usage") or {}
            except ValueError:
                return {}
        usage: dict = {}
        for line in raw.decode(errors="replace").splitlines():
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:])
            except ValueError:
                continue
            if ev.get("type") == "message_start":
                usage.update((ev.get("message") or {}).get("usage") or {})
            elif ev.get("type") == "message_delta":
                usage.update({k: v for k, v in (ev.get("usage") or {}).items() if v is not None})
        return usage


MAX_CACHE_MARKS = 4
RESPONSE_TEXT_CAP = 20000
TOOL_INPUT_CAP = 8000
TOOL_RESULT_CAP = 600


def decoded(raw: bytes, encoding: str) -> bytes:
    """Undo a gzip/deflate content-encoding for parsing; anything else is returned as is."""
    if encoding.strip().lower() not in ("gzip", "deflate", "x-gzip"):
        return raw
    try:
        return zlib.decompressobj(wbits=47).decompress(raw)
    except zlib.error:
        try:
            return zlib.decompress(raw, -zlib.MAX_WBITS)
        except zlib.error:
            return raw


def tool_results(req: dict) -> list[dict]:
    """The tool results this request carries back (its last user message), so a
    grader can tell a call that worked from one the tool rejected."""
    messages = req.get("messages") or []
    if not messages or messages[-1].get("role") != "user" or not isinstance(messages[-1].get("content"), list):
        return []
    out = []
    for block in messages[-1]["content"]:
        if isinstance(block, dict) and block.get("type") == "tool_result":
            content = block.get("content")
            if isinstance(content, list):
                content = "".join(c.get("text") or "" for c in content if isinstance(c, dict))
            out.append({"isError": bool(block.get("is_error")), "text": str(content or "")[:TOOL_RESULT_CAP]})
    return out
SYSTEM_HEAD_CHARS = 80


def system_head(system) -> str:
    """The start of the system prompt, enough to tell which agent of a multi-agent
    arm made the call; the configured instruction comes first on both frameworks."""
    if isinstance(system, list):
        system = "".join(b.get("text") or "" for b in system if isinstance(b, dict))
    return (system or "")[:SYSTEM_HEAD_CHARS]


def _openai_events(raw: bytes, streamed: bool) -> list[dict]:
    if not streamed:
        try:
            return [json.loads(raw)]
        except ValueError:
            return []
    events = []
    for line in raw.decode(errors="replace").splitlines():
        if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]"):
            try:
                events.append(json.loads(line[5:]))
            except ValueError:
                continue
    return events


def openai_usage(raw: bytes, streamed: bool) -> dict:
    """OpenAI chat-completions usage in the Anthropic field names the accounting
    gate compares. prompt_tokens is the whole prompt: cached tokens are cache
    reads, and a provider that bills cache writes (Bedrock, behind LiteLLM)
    reports them as cache_write_tokens; the rest is uncached input."""
    usage = {}
    for ev in _openai_events(raw, streamed):
        if ev.get("usage"):
            usage = ev["usage"]
    if not usage:
        return {}
    details = usage.get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens") or 0
    written = details.get("cache_write_tokens") or usage.get("cache_creation_input_tokens") or 0
    return {"input_tokens": (usage.get("prompt_tokens") or 0) - cached - written, "cache_read_input_tokens": cached,
            "cache_creation_input_tokens": written, "output_tokens": usage.get("completion_tokens") or 0,
            "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0}


def gemini_model(path: str) -> str | None:
    """The model of a Gemini API call, which names it in the path: /v1beta/models/<model>:generateContent."""
    tail = path.split("?", 1)[0].rsplit("/models/", 1)
    return tail[1].split(":", 1)[0] if len(tail) == 2 else None


def tool_count(req: dict) -> int:
    tools = req.get("tools") or []
    declared = sum(len(t.get("functionDeclarations") or t.get("function_declarations") or [])
                   for t in tools if isinstance(t, dict))
    return declared or len(tools)


def _gemini_events(raw: bytes) -> list[dict]:
    """A Gemini response: one JSON object, a JSON array of chunks, or server-sent events (alt=sse)."""
    try:
        body = json.loads(raw)
        return body if isinstance(body, list) else [body]
    except ValueError:
        pass
    events = []
    for line in raw.decode(errors="replace").splitlines():
        if line.startswith("data:"):
            try:
                events.append(json.loads(line[5:]))
            except ValueError:
                continue
    return events


def gemini_usage(raw: bytes) -> dict:
    """Gemini usageMetadata in the Anthropic field names the accounting gate compares. promptTokenCount is
    the whole prompt and includes the implicitly cached tokens; thinking tokens are billed as output."""
    meta = {}
    for ev in _gemini_events(raw):
        if isinstance(ev, dict) and ev.get("usageMetadata"):
            meta = ev["usageMetadata"]
    if not meta:
        return {}
    cached = meta.get("cachedContentTokenCount") or 0
    thoughts = meta.get("thoughtsTokenCount") or 0
    return {"input_tokens": (meta.get("promptTokenCount") or 0) - cached, "cache_read_input_tokens": cached,
            "cache_creation_input_tokens": 0, "output_tokens": (meta.get("candidatesTokenCount") or 0) + thoughts,
            "reasoning_tokens": thoughts}


def gemini_response(raw: bytes) -> dict:
    """Visible text and function-call names of a Gemini response."""
    text, tools = [], []
    for ev in _gemini_events(raw):
        for cand in (ev.get("candidates") or []) if isinstance(ev, dict) else []:
            for part in (cand.get("content") or {}).get("parts") or []:
                if part.get("text") and not part.get("thought"):
                    text.append(part["text"])
                if part.get("functionCall"):
                    tools.append(part["functionCall"].get("name"))
    return {"text": "".join(text)[:RESPONSE_TEXT_CAP], "toolCalls": tools}


def openai_response(raw: bytes, streamed: bool) -> dict:
    """Visible text and tool-call names of an OpenAI chat-completions response."""
    text, tools = [], {}
    for ev in _openai_events(raw, streamed):
        for choice in ev.get("choices") or []:
            part = choice.get("delta") if streamed else choice.get("message")
            part = part or {}
            if part.get("content"):
                text.append(part["content"])
            for call in part.get("tool_calls") or []:
                name = (call.get("function") or {}).get("name")
                if name:
                    tools[call.get("index", len(tools))] = name
    return {"text": "".join(text)[:RESPONSE_TEXT_CAP], "toolCalls": [tools[k] for k in sorted(tools)]}


def emulate_automatic_caching(req: dict) -> bool:
    """Apply a top-level `cache_control` the way the Anthropic API does.

    Anthropic's automatic caching puts the breakpoint on the last cacheable block
    of the request. A proxy that forwards only explicit block-level marks (LiteLLM
    does) silently drops the top-level field, so a client relying on it — Deep
    Agents' caching middleware — loses its conversation caching. Moving the mark
    onto the last content block restores what the client gets from the API
    directly. Returns False (and leaves the request alone apart from dropping the
    field) when the request already carries the API's maximum of four marks.
    """
    mark = req.pop("cache_control")
    used = sum(json.dumps(req.get(p) or []).count('"cache_control"') for p in ("system", "tools", "messages"))
    messages = req.get("messages") or []
    if used >= MAX_CACHE_MARKS or not messages:
        return False
    last = messages[-1]
    if isinstance(last.get("content"), str):
        last["content"] = [{"type": "text", "text": last["content"]}]
    blocks = [b for b in last.get("content") or [] if isinstance(b, dict) and b.get("type") not in ("thinking", "redacted_thinking")]
    if not blocks:
        return False
    blocks[-1]["cache_control"] = mark
    return True


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--upstream", default=UPSTREAM,
                    help="Anthropic-compatible base URL, e.g. a LiteLLM proxy exposing /v1/messages")
    ap.add_argument("--emulate-auto-cache", action="store_true",
                    help="apply a top-level cache_control as the API would, for proxies that drop it")
    ap.add_argument("--dump-bodies", type=int, default=0,
                    help="save the first N request bodies next to the log, for prompt-composition analysis")
    args = ap.parse_args()
    Tap.log_path = pathlib.Path(args.log)
    Tap.upstream = args.upstream.rstrip("/")
    Tap.emulate_auto_cache = args.emulate_auto_cache
    if args.dump_bodies:
        Tap.dump_dir = Tap.log_path.with_suffix(".bodies")
        Tap.dump_dir.mkdir(parents=True, exist_ok=True)
        Tap.dump_limit = args.dump_bodies
    Tap.log_path.parent.mkdir(parents=True, exist_ok=True)
    host = listen_host()
    if loopback_taken(args.port):
        raise SystemExit(f"port {args.port} already answers on 127.0.0.1; a tap on {host} would not receive the clients' requests")
    print(f"tap listening on {host}:{args.port} -> {Tap.upstream}, log {args.log}", flush=True)
    Server((host, args.port), Tap).serve_forever()


def loopback_taken(port: int) -> bool:
    """Whether something already accepts connections on 127.0.0.1:port. On macOS a process bound to
    127.0.0.1 keeps receiving loopback connections even after another binds 0.0.0.0 on the same
    port, so a container-mode tap can start cleanly while the clients reach a stale listener."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def listen_host() -> str:
    """The address taps listen on: loopback, unless Agent Mesh runs in a container (arms/sam/container),
    which reaches the host's taps through the container gateway and so needs them on every interface."""
    return os.environ.get("BENCH_TAP_HOST", "127.0.0.1")


if __name__ == "__main__":
    main()
