"""Google ADK served its own production way: `get_fast_api_app` + uvicorn workers + PostgreSQL sessions.

The ADK API server (the one `adk api_server` and ADK's GKE/Cloud Run guides run), with the
database session service, so any worker can serve any turn of a session. The agent is the
token arm's stock agent (arms/adk/agent.py): an LlmAgent on ADK's own Claude client and ADK's
EnvironmentToolset on a LocalEnvironment (the mock calls its Execute tool), pointed at the mock model through ANTHROPIC_BASE_URL.
Turns stream with `POST /run_sse` and `"streaming": true`.

Start with `python adk_server.py setup` once (creates the session tables, so the workers do not
race to create them), then `uvicorn adk_server:app --workers N`.
"""

import asyncio
import os
import pathlib
import sys

AGENTS = pathlib.Path(os.environ.get("ADK_AGENTS_DIR", "/app/agents"))
DB = os.environ["DATABASE_URL"]


def _write_agent() -> None:
    pkg = AGENTS / "bench_agent"
    if (pkg / "agent.py").exists():  # written by `setup`, before the workers start
        return
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("from . import agent\n")
    (pkg / "agent.py").write_text(
        "import os, pathlib\n"
        "from google.adk.agents import LlmAgent\n"
        "from google.adk.environment import LocalEnvironment\n"
        "from google.adk.models.anthropic_llm import AnthropicLlm\n"
        "from google.adk.tools.environment import EnvironmentToolset\n"
        "root_agent = LlmAgent(name='bench_agent',\n"
        "    model=AnthropicLlm(model=os.environ.get('BENCH_MODEL', 'claude-sonnet-5-5'), max_tokens=128000),\n"
        "    instruction='You are a data analyst agent.',\n"
        "    tools=[EnvironmentToolset(environment=LocalEnvironment(\n"
        "        working_dir=pathlib.Path(os.environ.get('WORK_ROOT', '/work'))))])\n")


async def _setup() -> None:
    from google.adk.sessions import DatabaseSessionService

    svc = DatabaseSessionService(db_url=DB)
    s = await svc.create_session(app_name="bench_agent", user_id="setup")
    await svc.delete_session(app_name="bench_agent", user_id="setup", session_id=s.id)


_write_agent()

if __name__ == "__main__" and sys.argv[1:] == ["setup"]:
    asyncio.run(_setup())
else:
    from google.adk.cli.fast_api import get_fast_api_app

    app = get_fast_api_app(agents_dir=str(AGENTS), session_service_uri=DB, web=False)

    @app.get("/ok")
    async def ok() -> dict:
        return {"ok": True}
