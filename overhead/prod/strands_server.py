"""AWS Strands Agents served self-hosted, the way its session-management and FastAPI guides describe.

A FastAPI app on uvicorn workers. Conversation history lives in S3 through Strands' own
S3SessionManager, so any worker can serve any turn: each request builds the agent from the
conversation's session, which the session manager loads and saves. Strands ships file, S3 and
custom-repository session stores (no SQL or Redis store); S3 is the one its guides recommend for
more than one process. It runs here on a local S3-compatible server (SeaweedFS; MinIO no longer
publishes images), outside the app's CPU cap like the other frameworks' databases.
The agent is Strands' stock Agent on its Anthropic provider, pointed at the mock model, with the
workspace tools of arms/fs_tools.py wrapped by Strands' @tool (the mock calls `ls`), max_tokens
128,000. Each turn streams Strands' own events (`stream_async`) as SSE: text as it is written,
each tool call as it starts and each finished message, then an `end` event.

  python strands_server.py setup        # once: create the bucket
  uvicorn strands_server:app --workers N
"""

import json
import os
import pathlib
import sys
import time
import uuid

import boto3
from fastapi import Body, FastAPI
from fastapi.responses import StreamingResponse
from strands import Agent, tool
from strands.models.anthropic import AnthropicModel
from strands.session.s3_session_manager import S3SessionManager

from arms.fs_tools import workspace_tools

ROOT = pathlib.Path(os.environ.get("WORK_ROOT", "/work"))
ROOT.mkdir(parents=True, exist_ok=True)
BUCKET = os.environ.get("S3_BUCKET", "strands-sessions")
ENDPOINT = os.environ["S3_ENDPOINT"]
BOTO = boto3.Session(region_name=os.environ.get("AWS_REGION", "us-east-1"))


def setup() -> None:
    s3 = BOTO.client("s3", endpoint_url=ENDPOINT)
    deadline = time.time() + 120
    while True:
        try:
            s3.create_bucket(Bucket=BUCKET)
            return
        except s3.exceptions.BucketAlreadyOwnedByYou:
            return
        except Exception:
            if time.time() > deadline:
                raise
            time.sleep(1)


if __name__ == "__main__" and sys.argv[1:] == ["setup"]:
    setup()
    sys.exit(0)

MODEL = AnthropicModel(
    client_args={"api_key": "mock", "base_url": os.environ["MOCK_URL"], "timeout": 600, "max_retries": 0},
    model_id=os.environ.get("BENCH_MODEL", "claude-sonnet-5-5"), max_tokens=128000)
TOOLS = [tool(f) for f in workspace_tools(ROOT)]

app = FastAPI()


@app.get("/ok")
async def ok() -> dict:
    return {"ok": True}


@app.post("/conversations")
async def new_conversation() -> dict:
    return {"id": uuid.uuid4().hex}


def sse(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/turn")
async def turn(body: dict = Body(...)) -> StreamingResponse:
    session = S3SessionManager(session_id=body["conversation"], bucket=BUCKET, boto_session=BOTO, endpoint_url=ENDPOINT)
    agent = Agent(model=MODEL, tools=TOOLS, system_prompt="You are a data analyst agent.",
                  session_manager=session, callback_handler=None)

    async def events():
        tools_seen = set()
        async for ev in agent.stream_async(body["input"]):
            if "data" in ev:
                yield sse("text", ev["data"])
            elif "current_tool_use" in ev:
                use = ev["current_tool_use"] or {}
                if use.get("toolUseId") and use["toolUseId"] not in tools_seen:
                    tools_seen.add(use["toolUseId"])
                    yield sse("tool", use.get("name"))
            elif "message" in ev:
                yield sse("message", ev["message"].get("role"))
        yield sse("end", None)
    return StreamingResponse(events(), media_type="text/event-stream")
