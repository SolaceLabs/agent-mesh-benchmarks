"""Google ADK arm (google-adk 2.14.0, Python).

Variants:
  stock   - ADK as installed: an LlmAgent on ADK's own Claude client
            (AnthropicLlm, direct API), full history, no prompt caching, no
            compaction, in-memory sessions. Files and Python through ADK's own
            EnvironmentToolset (Execute, ReadFile, EditFile, WriteFile) on a
            LocalEnvironment rooted at the workspace, with its defaults: 30 s command
            timeout, output cut at 30,000 characters. PATH points at the bench venv so
            `python` has pandas, as on every arm.
  matched - stock plus the SQL and JMESPath tools (tables family).
  tuned   - stock with ADK's context caching (App.context_cache_config with
            ContextCacheConfig defaults) and, on the long-session families,
            events compaction triggered at 170,000 prompt tokens keeping the
            last 10 events; the summariser is the agent's own model, which is
            ADK's default, given a separate tap tag so its calls are counted.

The 40-call budget is RunConfig.max_llm_calls: ADK raises
LlmCallsLimitExceededError on the 41st call of a run, which the arm records as a
cap hit with the text produced so far.
"""

import os
import pathlib
import uuid

from anthropic import AsyncAnthropic
from google.adk.agents import LlmAgent
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.apps.app import App, EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.models.anthropic_llm import AnthropicLlm
from google.adk.runners import Runner
from google.adk.environment import LocalEnvironment
from google.adk.sessions import InMemorySessionService
from google.adk.tools.environment import EnvironmentToolset
from google.genai import types

from arms.fs_tools import BENCH_BIN, family_tools, matched_tools
from common.pricing import CallUsage

ARM = "adk"
VARIANTS = ["stock", "matched", "tuned"]
SYSTEM_PROMPT = "You are a data analyst agent."
COMPACTION_FAMILIES = {"longsession", "logsession", "uploadsession"}
COMPACTION_TOKEN_THRESHOLD = 170_000
COMPACTION_RETAIN_EVENTS = 10


def _client(tag: str) -> AsyncAnthropic:
    return AsyncAnthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"),
                          base_url=os.environ.get("BENCH_ANTHROPIC_BASE_URL") or None,
                          timeout=600, max_retries=4, default_headers={"x-bench-tag": tag})


def _llm(model: str, max_tokens: int, tag: str) -> AnthropicLlm:
    return AnthropicLlm(model=model, max_tokens=max_tokens, client=_client(tag))


class Session:
    def __init__(self, model, variant, root: pathlib.Path, max_calls, max_tokens, tag):
        self.calls: list[CallUsage] = []
        self.models: set[str] = set()
        self.tool_counts: dict[str, int] = {}
        self.extra = {"cacheConfig": variant == "tuned"}
        self.max_calls = max_calls
        self._clients = []
        llm = _llm(model, max_tokens, tag)
        self._clients.append(llm.client)
        self.env = LocalEnvironment(working_dir=root, env_vars={"PATH": f"{BENCH_BIN}:/usr/bin:/bin", "HOME": str(root)})
        tools = [EnvironmentToolset(environment=self.env), *(matched_tools(root) if variant == "matched" else []),
                 *family_tools()]
        agent = LlmAgent(name="analyst", model=llm, instruction=SYSTEM_PROMPT, tools=tools,
                         after_model_callback=self._record)
        app_kwargs = {}
        if variant == "tuned":
            app_kwargs["context_cache_config"] = ContextCacheConfig()
            if os.environ.get("BENCH_DATASET") in COMPACTION_FAMILIES:
                sum_llm = _llm(model, max_tokens, tag + ":sum")
                self._clients.append(sum_llm.client)
                app_kwargs["events_compaction_config"] = EventsCompactionConfig(
                    summarizer=LlmEventSummarizer(llm=sum_llm),
                    token_threshold=COMPACTION_TOKEN_THRESHOLD, event_retention_size=COMPACTION_RETAIN_EVENTS)
                self.extra["compaction"] = True
        self.app = App(name="bench", root_agent=agent, **app_kwargs)
        self.sessions = InMemorySessionService()
        self.runner = Runner(app=self.app, session_service=self.sessions)
        self.user, self.session_id = "bench", str(uuid.uuid4())

    def _record(self, callback_context, llm_response):
        u = llm_response.usage_metadata
        if u is None or llm_response.partial:
            return None
        cached = u.cached_content_token_count or 0
        written = getattr(u, "cache_creation_input_tokens", None) or 0
        self.calls.append(CallUsage(uncached=(u.prompt_token_count or 0) - cached - written, cache_read=cached,
                                    cache_write=written,
                                    output=(u.candidates_token_count or 0) + (u.thoughts_token_count or 0)))
        if llm_response.model_version:
            self.models.add(llm_response.model_version)
        return None

    async def open(self):
        await self.sessions.create_session(app_name="bench", user_id=self.user, session_id=self.session_id)
        return self

    async def turn(self, text: str) -> tuple[str, bool]:
        texts, final = [], ""
        message = types.Content(role="user", parts=[types.Part(text=text)])
        try:
            async for ev in self.runner.run_async(user_id=self.user, session_id=self.session_id,
                                                  new_message=message,
                                                  run_config=RunConfig(max_llm_calls=self.max_calls)):
                for fc in ev.get_function_calls() or []:
                    self.tool_counts[fc.name] = self.tool_counts.get(fc.name, 0) + 1
                if ev.author != "user" and ev.content and ev.content.parts and not ev.partial:
                    t = "".join(p.text or "" for p in ev.content.parts if not getattr(p, "thought", False))
                    if t.strip():
                        texts.append(t)
                        if ev.is_final_response():
                            final = t
        except LlmCallsLimitExceededError:
            return "\n\n".join(texts), True
        return final or (texts[-1] if texts else ""), False

    async def close(self):
        await self.env.close()
        for c in self._clients:
            await c.close()


async def open_session(model, variant, root, max_calls, max_tokens, tag):
    return await Session(model, variant, root, max_calls, max_tokens, tag).open()
