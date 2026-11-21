"""The Anthropic tap with a provider context window: a request whose prompt is over
the window gets the provider's own "prompt is too long" error instead of a reply.

  python -m overflow.window_tap --port 11541 --window 200000 --log results/.../tap-sam.jsonl [tap options]

Both arms see the same 200k-token model, the way they would see a provider whose
window is 200k: Deep Agents is also told so through its model profile and
summarizes ahead of it, and SAM compacts when the provider rejects the prompt
(its compaction is reactive).

The size test is the provider's own prompt count: the request is forwarded, and
the tap reads the usage block of the response's first event (message_start, or
the whole body when not streamed). Over the window, it closes the upstream
response and answers 400 with the provider's wording. The proxy's count_tokens
endpoint cannot be used: it undercounts (system and tool tokens by about 2x).
A real provider does not charge for a rejected prompt, so a rejected request's
usage stays out of the arm's records and tap totals; it is logged in the sidecar
so the study's own spend includes it.

Sidecar <log>.window.jsonl, one line per request: size, prompt tokens, whether
rejected (with the rejected usage), and whether it is a summarization request
(SAM's or Deep Agents' summarizer prompt), which is how the analysis counts
compaction events.
"""

import argparse
import json
import pathlib
import time

from common import anthropic_tap as base

SUMMARY_MARKERS = {"sam": b"You are producing a fresh rolling summary", "da": b"Context Extraction Assistant"}


def prompt_tokens(usage: dict) -> int:
    return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def first_event_usage(buf: bytes) -> dict | None:
    """The usage block of a streamed response's message_start event, once it has arrived."""
    for line in buf.decode(errors="replace").splitlines():
        if line.startswith("data:") and '"message_start"' in line:
            try:
                return ((json.loads(line[5:]).get("message") or {}).get("usage")) or {}
            except ValueError:
                return None
    return None


class WindowTap(base.Tap):
    window = 200_000
    side_path: pathlib.Path

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        headers = {k: v for k, v in self.headers.items() if k.lower() not in base.HOP_HEADERS}
        # The window check reads usage from the first streamed event as it arrives, so the
        # response must not be compressed: the Anthropic API compresses unless told not to.
        headers["accept-encoding"] = "identity"
        try:
            req = json.loads(body)
        except ValueError:
            req = {}
        side = {"ts": time.time(), "path": self.path, "bytes": len(body), "promptTokens": None, "rejected": False,
                "summarizer": next((k for k, m in SUMMARY_MARKERS.items() if m in body), None)}
        started = time.time()
        emulated = False
        if self.emulate_auto_cache and "cache_control" in req:
            emulated = base.emulate_automatic_caching(req)
            body = json.dumps(req).encode()
        streamed = bool(req.get("stream", False))
        ttfb, relay_s, buf, status = None, 0.0, b"", 0
        with self.client.stream("POST", self.upstream + self.path, content=body, headers=headers) as up:
            status = up.status_code
            chunks = up.iter_raw()
            if status == 200 and self.path.startswith("/v1/messages"):
                usage = None
                for chunk in chunks:
                    ttfb = ttfb if ttfb is not None else time.time() - started
                    buf += chunk
                    usage = first_event_usage(buf) if streamed else None
                    if usage is not None:
                        break
                if not streamed:
                    try:
                        usage = json.loads(buf).get("usage") or {}
                    except ValueError:
                        usage = {}
                side["promptTokens"] = prompt_tokens(usage or {})
                if side["promptTokens"] > self.window:
                    side.update(rejected=True, rejectedUsage=usage)
                    self._reject(req, body, side["promptTokens"])
                    self._side(side)
                    return
            self.send_response(status)
            for k, v in up.headers.items():
                if k.lower() not in base.HOP_HEADERS:
                    self.send_header(k, v)
            self.send_header("transfer-encoding", "chunked")
            self.end_headers()
            if buf:
                self.wfile.write(f"{len(buf):x}\r\n".encode() + buf + b"\r\n")
            for chunk in chunks:
                ttfb = ttfb if ttfb is not None else time.time() - started
                w0 = time.time()
                self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                relay_s += time.time() - w0
                buf += chunk
            self.wfile.write(b"0\r\n\r\n")
        try:
            response = self._response(buf, streamed)
        except Exception:  # noqa: BLE001 - a summary must never break proxying
            response = {}
        record = {"ts": started, "seconds": round(time.time() - started, 3),
                  "ttfb": round(ttfb, 3) if ttfb is not None else None, "relaySeconds": round(relay_s, 3),
                  "path": self.path, "status": status, "model": req.get("model"), "requestBytes": len(body),
                  "messages": len(req.get("messages") or []), "tools": len(req.get("tools") or []),
                  "toolNames": [t.get("name") for t in req.get("tools") or [] if isinstance(t, dict)],
                  "systemHead": base.system_head(req.get("system")), "maxTokens": req.get("max_tokens"),
                  "thinking": req.get("thinking"), "hasTemperature": "temperature" in req,
                  "usage": self._usage(buf, streamed), "cacheControlTopLevel": "cache_control" in req or emulated,
                  "autoCacheEmulated": emulated, "tag": self.headers.get("x-bench-tag"), "response": response,
                  "toolResults": base.tool_results(req)}
        with self.lock, self.log_path.open("a") as f:
            f.write(json.dumps(record) + "\n")
        self._side(side)

    def _side(self, side: dict) -> None:
        with self.lock, self.side_path.open("a") as f:
            f.write(json.dumps(side) + "\n")

    def _reject(self, req: dict, body: bytes, tokens: int) -> None:
        err = json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                     "message": f"prompt is too long: {tokens} tokens > {self.window} maximum"}}).encode()
        self.send_response(400)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(err)))
        self.end_headers()
        self.wfile.write(err)
        record = {"ts": time.time(), "seconds": 0, "path": self.path, "status": 400, "model": req.get("model"),
                  "requestBytes": len(body), "messages": len(req.get("messages") or []), "tools": len(req.get("tools") or []),
                  "usage": {}, "response": {}, "toolResults": [], "windowRejected": True, "promptTokens": tokens}
        with self.lock, self.log_path.open("a") as f:
            f.write(json.dumps(record) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--window", type=int, default=200_000)
    ap.add_argument("--upstream", default=base.UPSTREAM)
    ap.add_argument("--emulate-auto-cache", action="store_true")
    ap.add_argument("--dump-bodies", type=int, default=0)
    args = ap.parse_args()
    WindowTap.log_path = pathlib.Path(args.log)
    WindowTap.side_path = pathlib.Path(args.log).with_suffix(".window.jsonl")
    WindowTap.window = args.window
    WindowTap.upstream = args.upstream.rstrip("/")
    WindowTap.emulate_auto_cache = args.emulate_auto_cache
    WindowTap.log_path.parent.mkdir(parents=True, exist_ok=True)
    host = base.listen_host()
    print(f"window tap {args.window} tokens on {host}:{args.port} -> {WindowTap.upstream}", flush=True)
    base.Server((host, args.port), WindowTap).serve_forever()


if __name__ == "__main__":
    main()
