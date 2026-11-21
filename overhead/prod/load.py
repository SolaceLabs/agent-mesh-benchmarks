"""Load generator for the production-style overhead test; runs inside the driver container.

  python -m overhead.prod.load --framework sam|da --sessions N --turns T
  python -m overhead.prod.load --framework sam|da --sessions N --duration S --ramp R

N concurrent closed-loop sessions. With --turns each runs T turns; with --duration each keeps
taking turns until S seconds have passed, and session i starts i*R/N seconds in, so the start is
a ramp rather than a burst. Every SESSION_TURNS turns a session starts a new conversation, so
per-turn work does not grow with run length. Prints one JSON object with a record per turn: wall-clock start and
end, and on Agent Mesh when the send returned and when the first streamed event arrived.
"""

import argparse
import concurrent.futures as cf
import functools
import json
import pathlib
import sys
import time

import httpx

sys.path.insert(0, "/bench")

PROMPT = "Turn {k}: list the files you can see, then say you are done."
SAM_URL, DA_URL = "http://sam:8800", "http://da:8000"
SESSION_TURNS = 5  # a user's conversation length; then they start a new one, so history stays bounded


def sam_session(turns: int, deadline: float, delay: float) -> list[dict]:
    from arms.sam.client import SamClient
    time.sleep(delay)
    client = SamClient(SAM_URL, "BenchAgent", pathlib.Path("/dev/null"))
    session, out, k = None, [], 0
    while k < turns and time.time() < deadline:
        if k and k % SESSION_TURNS == 0:
            session = None
        k += 1
        t0 = time.time()
        sent = client.send(PROMPT.format(k=(k - 1) % SESSION_TURNS + 1), session, [])
        t1 = time.time()
        session = session or sent["contextId"]
        first, final = None, False
        with client.http.stream("GET", f"/api/v1/sse/subscribe/{sent['taskId']}",
                                timeout=httpx.Timeout(600.0, connect=10.0)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.startswith("event:"):
                    if first is None:
                        first = time.time()
                    if line[6:].strip() == "final_response":
                        final = True
                        break
        if not final:
            raise RuntimeError("Agent Mesh turn did not finish")
        out.append({"k": (k - 1) % SESSION_TURNS + 1, "s": t0, "sent": t1, "first": first, "e": time.time()})
    return out


def da_session(turns: int, deadline: float, delay: float, stream: bool = False) -> list[dict]:
    time.sleep(delay)
    with httpx.Client(base_url=DA_URL, timeout=httpx.Timeout(600.0, connect=10.0)) as http:
        tid, out, k = None, [], 0
        while k < turns and time.time() < deadline:
            if k % SESSION_TURNS == 0:
                tid = http.post("/threads").json()["thread_id"]
            k += 1
            t0 = time.time()
            body = {"message": PROMPT.format(k=(k - 1) % SESSION_TURNS + 1)}
            if not stream:
                r = http.post(f"/threads/{tid}/runs/wait", json=body)
                r.raise_for_status()
                if not r.json().get("text"):
                    raise RuntimeError("Deep Agents turn returned no text")
                out.append({"k": (k - 1) % SESSION_TURNS + 1, "s": t0, "e": time.time()})
                continue
            first, ended, tokens = None, False, 0
            with http.stream("POST", f"/threads/{tid}/runs/stream", json=body) as r:
                r.raise_for_status()
                event = None
                for line in r.iter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                        if first is None:
                            first = time.time()
                        if event == "end":
                            ended = True
                            break
                    elif line.startswith("data:") and event == "messages":
                        msg = (json.loads(line[5:]) or [{}])[0] or {}
                        tokens += bool(msg.get("content"))
            if not ended or not tokens:
                raise RuntimeError("Deep Agents stream ended without text")
            out.append({"k": (k - 1) % SESSION_TURNS + 1, "s": t0, "first": first, "e": time.time()})
    return out


ADK_URL, MAF_URL, STRANDS_URL = "http://adk:8000", "http://maf:8000", "http://strands:8000"


def adk_session(turns: int, deadline: float, delay: float) -> list[dict]:
    """Google ADK's API server: a session created outside the timed region every
    SESSION_TURNS turns, each turn streamed with POST /run_sse and streaming on. The turn
    ends when the server closes the stream; it must have carried model text."""
    time.sleep(delay)
    with httpx.Client(base_url=ADK_URL, timeout=httpx.Timeout(600.0, connect=10.0)) as http:
        sid, out, k = None, [], 0
        while k < turns and time.time() < deadline:
            if k % SESSION_TURNS == 0:
                sid = http.post("/apps/bench_agent/users/u/sessions", json={}).json()["id"]
            k += 1
            t0, first, text = time.time(), None, 0
            body = {"appName": "bench_agent", "userId": "u", "sessionId": sid, "streaming": True,
                    "newMessage": {"role": "user", "parts": [{"text": PROMPT.format(k=(k - 1) % SESSION_TURNS + 1)}]}}
            with http.stream("POST", "/run_sse", json=body) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    if first is None:
                        first = time.time()
                    ev = json.loads(line[5:])
                    if ev.get("error"):
                        raise RuntimeError(f"ADK turn failed: {str(ev['error'])[:200]}")
                    text += any(p.get("text") for p in ((ev.get("content") or {}).get("parts") or []))
            if not text:
                raise RuntimeError("ADK stream ended without text")
            out.append({"k": (k - 1) % SESSION_TURNS + 1, "s": t0, "first": first, "e": time.time()})
    return out


def maf_session(turns: int, deadline: float, delay: float) -> list[dict]:
    """Microsoft Agent Framework: a conversation created outside the timed region every
    SESSION_TURNS turns, each turn streamed as the agent's own updates over SSE (see
    maf_server.py). The turn ends at the `end` event; it must have carried model text."""
    time.sleep(delay)
    with httpx.Client(base_url=MAF_URL, timeout=httpx.Timeout(600.0, connect=10.0)) as http:
        cid, out, k = None, [], 0
        while k < turns and time.time() < deadline:
            if k % SESSION_TURNS == 0:
                cid = http.post("/conversations").json()["id"]
            k += 1
            t0, first, text, ended = time.time(), None, 0, False
            body = {"input": PROMPT.format(k=(k - 1) % SESSION_TURNS + 1), "conversation": cid, "stream": True}
            with http.stream("POST", "/responses", json=body) as r:
                r.raise_for_status()
                event = None
                for line in r.iter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                        if first is None:
                            first = time.time()
                        if event == "end":
                            ended = True
                            break
                    elif line.startswith("data:") and event == "update":
                        upd = json.loads(line[5:])
                        text += any(c.get("type") == "text" and c.get("text") for c in upd.get("contents") or [])
            if not ended or not text:
                raise RuntimeError("MAF stream ended without text")
            out.append({"k": (k - 1) % SESSION_TURNS + 1, "s": t0, "first": first, "e": time.time()})
    return out


def strands_session(turns: int, deadline: float, delay: float) -> list[dict]:
    """AWS Strands Agents: a conversation created outside the timed region every SESSION_TURNS
    turns, each turn streamed as Strands' own events over SSE (see strands_server.py). The turn
    ends at the `end` event; it must have carried model text."""
    time.sleep(delay)
    with httpx.Client(base_url=STRANDS_URL, timeout=httpx.Timeout(600.0, connect=10.0)) as http:
        cid, out, k = None, [], 0
        while k < turns and time.time() < deadline:
            if k % SESSION_TURNS == 0:
                cid = http.post("/conversations").json()["id"]
            k += 1
            t0, first, text, ended = time.time(), None, 0, False
            body = {"input": PROMPT.format(k=(k - 1) % SESSION_TURNS + 1), "conversation": cid}
            with http.stream("POST", "/turn", json=body) as r:
                r.raise_for_status()
                event = None
                for line in r.iter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                        if first is None:
                            first = time.time()
                        if event == "end":
                            ended = True
                            break
                    elif line.startswith("data:") and event == "text":
                        text += bool(json.loads(line[5:]))
            if not ended or not text:
                raise RuntimeError("Strands stream ended without text")
            out.append({"k": (k - 1) % SESSION_TURNS + 1, "s": t0, "first": first, "e": time.time()})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--framework", choices=["sam", "da", "adk", "maf", "strands"], required=True)
    ap.add_argument("--sessions", type=int, default=1)
    ap.add_argument("--turns", type=int, default=5)
    ap.add_argument("--duration", type=float, default=0, help="seconds; overrides --turns")
    ap.add_argument("--ramp", type=float, default=0)
    ap.add_argument("--offset", type=int, default=0, help="this process's first session index")
    ap.add_argument("--total", type=int, default=0, help="sessions across all driver processes")
    ap.add_argument("--start-at", type=float, default=0, help="shared wall-clock start")
    ap.add_argument("--da-stream", action="store_true", help="Deep Agents streams the turn over SSE")
    args = ap.parse_args()
    session = {"sam": sam_session, "adk": adk_session, "maf": maf_session, "strands": strands_session}.get(
        args.framework) or functools.partial(da_session, stream=args.da_stream)
    start = args.start_at or time.time()
    if start > time.time():
        time.sleep(start - time.time())
    total = args.total or args.sessions
    turns = 10**9 if args.duration else args.turns
    deadline = start + args.duration if args.duration else float("inf")
    records, errors = [], []
    with cf.ThreadPoolExecutor(max_workers=args.sessions) as pool:
        futs = [pool.submit(session, turns, deadline, (args.offset + i) * args.ramp / total)
                for i in range(args.sessions)]
        for fut in cf.as_completed(futs):
            try:
                records += fut.result()
            except Exception as e:  # noqa: BLE001 - counted and reported
                errors.append(str(e)[:200])
    print(json.dumps({"start": start, "end": time.time(), "turns": records, "errors": errors}))


if __name__ == "__main__":
    main()
