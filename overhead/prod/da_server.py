"""Deep Agents served the self-hosted, open-source way: FastAPI + uvicorn workers + Postgres checkpointer.

Same stock graph as overhead/da_graph.py (and arms/da/agent.py's stock arm), with LangGraph's
MIT-licensed AsyncPostgresSaver so any worker can serve any turn of a thread. Start with
`python da_server.py setup` once (creates the checkpoint tables), then
`uvicorn da_server:app --workers N`. /runs/wait returns only the final answer; /runs/stream
streams tokens and node updates over SSE.
"""

import asyncio
import contextlib
import json
import os
import pathlib
import sys
import uuid

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, LocalShellBackend
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from langchain_anthropic import ChatAnthropic
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

DB = os.environ["DATABASE_URL"]
ROOT = pathlib.Path(os.environ.get("DA_ROOT", "/work"))
POOL_SIZE = int(os.environ.get("PG_POOL_SIZE", "20"))
STATE: dict = {}


def _pool() -> AsyncConnectionPool:
    return AsyncConnectionPool(DB, min_size=2, max_size=POOL_SIZE, open=False,
                               kwargs={"autocommit": True, "prepare_threshold": 0})


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    ROOT.mkdir(parents=True, exist_ok=True)
    pool = _pool()
    await pool.open()
    llm = ChatAnthropic(model=os.environ.get("BENCH_MODEL", "claude-sonnet-5-5"), max_tokens=128000, timeout=600,
                        max_retries=0, streaming=True, api_key="mock", base_url=os.environ["MOCK_URL"])
    shell = LocalShellBackend(root_dir=str(ROOT), virtual_mode=False, env={"PATH": "/usr/bin:/bin", "HOME": str(ROOT)})
    STATE["graph"] = create_deep_agent(model=llm, tools=[], system_prompt="You are a data analyst agent.",
                                       backend=CompositeBackend(default=shell, routes={}, artifacts_root=str(ROOT)),
                                       checkpointer=AsyncPostgresSaver(pool))
    yield
    await pool.close()


app = FastAPI(lifespan=lifespan)


class Turn(BaseModel):
    message: str


@app.get("/ok")
async def ok() -> dict:
    return {"ok": True}


@app.post("/threads")
async def create_thread() -> dict:
    return {"thread_id": str(uuid.uuid4())}


@app.post("/threads/{thread_id}/runs/wait")
async def run_turn(thread_id: str, turn: Turn) -> dict:
    out = await STATE["graph"].ainvoke({"messages": [{"role": "user", "content": turn.message}]},
                                       config={"configurable": {"thread_id": thread_id}, "recursion_limit": 1000})
    last = out["messages"][-1]
    return {"messages": len(out["messages"]), "text": last.content if isinstance(last.content, str) else str(last.content)}


def _jsonable(obj):
    """Messages and other LangChain objects as plain dicts, the way an SSE client receives them."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    return str(obj)


def _sse(event: str, data) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, default=_jsonable)}\n\n".encode()


@app.post("/threads/{thread_id}/runs/stream")
async def stream_turn(thread_id: str, turn: Turn) -> StreamingResponse:
    """One turn streamed to the client, as a chat UI needs it: model tokens as they arrive
    ("messages") and each node's state update ("updates", which carries the tool calls and tool
    results). This is LangGraph's own streaming, the same modes its server exposes on runs/stream."""
    async def events():
        async for mode, chunk in STATE["graph"].astream(
                {"messages": [{"role": "user", "content": turn.message}]},
                config={"configurable": {"thread_id": thread_id}, "recursion_limit": 1000},
                stream_mode=["messages", "updates"]):
            yield _sse(mode, chunk)
        yield _sse("end", None)
    return StreamingResponse(events(), media_type="text/event-stream")


async def _setup() -> None:
    async with AsyncPostgresSaver.from_conn_string(DB) as saver:
        await saver.setup()


if __name__ == "__main__" and sys.argv[1:] == ["setup"]:
    asyncio.run(_setup())
