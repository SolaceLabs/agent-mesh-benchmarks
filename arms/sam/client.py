"""HTTP client for a locally running SAM (WebUI entrypoint), as a user's browser uses it.

Facts this relies on (verified against Agent Mesh's source):
  - POST /api/v1/artifacts/upload (multipart: uploadFile, filename, sessionId) -> 201
    {uri, sessionId, ...}; without sessionId the gateway mints a session.
  - An upload is invisible to the agent until a message carries it as a file part
    {kind:"file", file:{uri, name, mimeType}}, the shape the WebUI sends.
  - POST /api/v1/message:send returns {result:{id: taskId, contextId, traceId}} at once.
  - GET /api/v1/sse/subscribe/{taskId} replays from sequence 1, then streams, then
    closes after final_response. Late embeds and templates are resolved on the
    status-update events only; final_response keeps the raw markers. What the user
    sees is therefore the concatenated status-update text, which is what we grade.
  - token_spend_ledger (platform.db) has one row per LLM call with trace_id, when
    SAM_FEATURE_TOKEN_GOVERNANCE=true.
"""

import json
import mimetypes
import os
import pathlib
import sqlite3
import time
import uuid

import httpx

from common.pricing import CallUsage


class SamClient:
    def __init__(self, base_url: str, agent: str, platform_db: pathlib.Path):
        # BENCH_CLIENT_SURFACE=ui declares the web UI surface (X-Sam-Client-Surface),
        # which this client is in effect: it reads the streamed, rendered status text.
        # Unset keeps the earlier runs' behaviour (the gateway treats it as "api").
        surface = os.environ.get("BENCH_CLIENT_SURFACE")
        headers = {"X-Sam-Client-Surface": surface} if surface else {}
        self.http = httpx.Client(base_url=base_url, headers=headers, timeout=httpx.Timeout(600.0, connect=10.0))
        self.agent = agent
        self.platform_db = platform_db

    def upload(self, path: str, session_id: str | None) -> dict:
        name = pathlib.Path(path).name
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            data = {"filename": name}
            if session_id:
                data["sessionId"] = session_id
            r = self.http.post("/api/v1/artifacts/upload", data=data, files={"uploadFile": (name, f, mime)})
        r.raise_for_status()
        out = r.json()
        return {"sessionId": out["sessionId"], "uri": out["uri"], "name": name, "mimeType": mime}

    def send(self, text: str, session_id: str, files: list[dict], data: dict | None = None) -> dict:
        # A workflow takes its input as a data part matching its input_schema.
        parts = [{"kind": "data", "data": data}] if data is not None else [{"kind": "text", "text": text}]
        parts += [{"kind": "file", "file": {"uri": f["uri"], "name": f["name"], "mimeType": f["mimeType"]}}
                  for f in files]
        body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send",
                "params": {"message": {"role": "user", "kind": "message", "messageId": str(uuid.uuid4()),
                                       "contextId": session_id, "parts": parts,
                                       "metadata": {"agent_name": self.agent}}}}
        r = self.http.post("/api/v1/message:send", json=body)
        r.raise_for_status()
        res = r.json()
        if "error" in res:
            raise RuntimeError(f"message:send: {res['error']}")
        return {"taskId": res["result"]["id"], "traceId": res["result"].get("traceId"),
                "contextId": res["result"].get("contextId")}

    def follow(self, task_id: str, timeout_s: float) -> dict:
        """Replay and follow a task's event stream until final_response."""
        text_parts, tools, final, event = [], {}, None, None
        deadline = time.time() + timeout_s
        with self.http.stream("GET", f"/api/v1/sse/subscribe/{task_id}",
                              timeout=httpx.Timeout(timeout_s, connect=10.0)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if time.time() > deadline:
                    return {"text": "".join(text_parts), "tools": tools, "final": None, "timedOut": True}
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    payload = json.loads(line[5:])
                    result = payload.get("result") or {}
                    if event == "status_update":
                        for p in ((result.get("status") or {}).get("message") or {}).get("parts") or []:
                            if p.get("kind") == "text":
                                text_parts.append(p.get("text") or "")
                            elif p.get("kind") == "data" and (p.get("data") or {}).get("type") == "tool_invocation_start":
                                name = p["data"].get("tool_name") or "?"
                                tools[name] = tools.get(name, 0) + 1
                    elif event == "final_response":
                        final = payload
                        break
        text = "".join(text_parts)
        parts = (((final or {}).get("result") or {}).get("status") or {}).get("message") or {}
        parts = parts.get("parts") or []
        if not text and final:
            text = "".join(p.get("text") or "" for p in parts if p.get("kind") == "text")
        # A workflow answers with its output_mapping as a data part; it is part of
        # what the caller receives.
        for p in parts:
            if p.get("kind") == "data" and p.get("data"):
                text += "\n" + json.dumps(p["data"])
        return {"text": text, "tools": tools, "final": final, "timedOut": False}

    def session_files(self, session_id: str) -> dict[str, str]:
        r = self.http.get(f"/api/v1/artifacts/{session_id}", params={"visibility": "all"})
        if r.status_code != 200:
            return {}
        out = {}
        for a in r.json().get("data") or []:
            if "__user_uploaded" in (a.get("tags") or []):
                continue
            d = self.http.get(f"/api/v1/artifacts/{session_id}/{a['filename']}")
            if d.status_code == 200:
                out["/" + a["filename"]] = d.text[:2_000_000]
        return out

    def ledger_calls(self, trace_ids: list[str], settle_s: float = 20.0) -> list[tuple[CallUsage, str, str]]:
        """Per-call usage, model and trace for the given traces, waiting for the ledger to stop growing."""
        if not trace_ids or not self.platform_db.exists():
            return []
        sql = ("SELECT uncached_input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, model_name, trace_id "
               f"FROM token_spend_ledger WHERE trace_id IN ({','.join('?' * len(trace_ids))}) ORDER BY completed_time")
        started = stable_since = time.time()
        last, rows = -1, []
        while time.time() - started < settle_s:
            db = sqlite3.connect(f"file:{self.platform_db}?mode=ro", uri=True, timeout=10)
            try:
                rows = db.execute(sql, trace_ids).fetchall()
            finally:
                db.close()
            if len(rows) != last:
                last, stable_since = len(rows), time.time()
            elif rows and time.time() - stable_since >= 4:
                break
            time.sleep(1)
        return [(CallUsage(uncached=u or 0, cache_read=r or 0, cache_write=w or 0, output=o or 0), m or "", t or "")
                for u, r, w, o, m, t in rows]
