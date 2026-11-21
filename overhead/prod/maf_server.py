"""Microsoft Agent Framework served the self-hosted way its hosting packages describe.

A FastAPI app (the hosting packages own no routes): agent-framework-hosting-responses parses the
OpenAI Responses-shaped request and mints conversation ids, and each turn streams the agent's own
updates (`agent.run(..., stream=True)`, each update's `to_json()`) as SSE, then an `end` event --
the same shape as the Deep Agents server. The package's `responses_from_streaming_run` is not used:
in 1.0.0a261106 it fails every streamed turn that calls a tool ("Responses output messages require
the `assistant` role; received 'tool'"), and the bench does not patch frameworks. History lives in
Redis through RedisHistoryProvider (beta), MAF's only durable store, so any uvicorn worker can
serve any turn of a conversation: each request rebuilds the session from its conversation id
and the provider loads the history. The agent is the token arm's stock agent
(arms/maf/agent.py): the Harness agent on MAF's Anthropic client with the workspace tools of
arms/fs_tools.py, max_tokens 128,000 and web search off, pointed at the mock model.

  uvicorn maf_server:app --workers N
"""

import os
import pathlib
import tempfile

from agent_framework import AgentModeProvider, FileSystemAgentFileStore, create_harness_agent
from agent_framework.anthropic import AnthropicClient
from agent_framework_hosting_responses import create_conversation_id, responses_session_id, responses_to_run
from agent_framework_redis import RedisHistoryProvider
from anthropic import AsyncAnthropic
from fastapi import Body, FastAPI
from fastapi.responses import StreamingResponse

from arms.fs_tools import workspace_tools

ROOT = pathlib.Path(os.environ.get("WORK_ROOT", "/work"))
ROOT.mkdir(parents=True, exist_ok=True)

_client = AnthropicClient(
    model=os.environ.get("BENCH_MODEL", "claude-sonnet-5-5"),
    anthropic_client=AsyncAnthropic(api_key="mock", base_url=os.environ["MOCK_URL"], timeout=600, max_retries=0))
agent = create_harness_agent(
    client=_client, name="analyst", agent_instructions="You are a data analyst agent.",
    tools=workspace_tools(ROOT), max_output_tokens=128000, disable_web_search=True,
    history_provider=RedisHistoryProvider(redis_url=os.environ["REDIS_URL"], application_id="bench"),
    mode_provider=AgentModeProvider(default_mode="execute"),
    file_memory_store=FileSystemAgentFileStore(tempfile.mkdtemp(prefix="maf_mem_")))

app = FastAPI()


@app.get("/ok")
async def ok() -> dict:
    return {"ok": True}


@app.post("/conversations")
async def new_conversation() -> dict:
    return {"id": create_conversation_id()}


@app.post("/responses")
async def responses(body: dict = Body(...)) -> StreamingResponse:
    run = responses_to_run(body)
    conversation_id, _ = responses_session_id(body)
    session = agent.create_session(session_id=conversation_id)

    async def events():
        async for update in agent.run(run["messages"], session=session, stream=True):
            yield f"event: update\ndata: {update.to_json()}\n\n"
        yield "event: end\ndata: null\n\n"
    return StreamingResponse(events(), media_type="text/event-stream")
