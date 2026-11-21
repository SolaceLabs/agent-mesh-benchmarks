"""Microsoft Agent Framework arm (agent-framework-core 1.25.0, Python).

Variants:
  stock   - the Harness agent (create_harness_agent) on MAF's Anthropic client
            (agent-framework-anthropic, beta), as installed: in-memory history,
            todos, agent mode, file memory and tool auto-approval on; no prompt
            caching and no compaction (both off unless configured). Web search is
            disabled (the other arms have none). The agent starts in execute mode
            (the Harness defaults to plan mode, which stops for approval). The workspace tools of
            arms/fs_tools.py, since the Harness's own file access is opt-in
            experimental and its shell tool ships in a separate pre-release package.
            max_tokens is set to 128,000 (MAF defaults to 1,024).
  matched - stock plus the SQL and JMESPath tools (tables family).
  tuned   - stock with manual cache_control on the system prompt (MAF's only
            Claude caching option) and, on the long-session families, MAF's
            ContextWindowCompactionStrategy for a 200,000-token window with a
            32,000-token output reserve (an input budget of 168,000, close to Deep
            Agents' 85% trigger). MAF compaction evicts and truncates; it makes no
            model calls.

The 40-call budget: MAF's function loop allows max_iterations tool round trips
and then one final no-tools call, so max_iterations is set to 39 for 40 calls in
all. The forced final call is recorded as a cap hit.
"""

import os
import pathlib
import tempfile

from agent_framework import (
    AgentModeProvider,
    ChatContext,
    ChatMiddleware,
    ContextWindowCompactionStrategy,
    FileSystemAgentFileStore,
    create_harness_agent,
)
from agent_framework.anthropic import AnthropicClient
from anthropic import AsyncAnthropic

from arms.fs_tools import all_tools
from common.pricing import CallUsage

ARM = "maf"
VARIANTS = ["stock", "matched", "tuned"]
SYSTEM_PROMPT = "You are a data analyst agent."
COMPACTION_FAMILIES = {"longsession", "logsession", "uploadsession"}
COMPACTION_WINDOW = 200_000
COMPACTION_OUTPUT_RESERVE = 32_000
CACHE_CONTROL = {"type": "ephemeral"}
# The Harness starts in "plan" mode, which presents a plan and waits for approval; every other
# arm executes the task as asked, so the agent starts in "execute" (its other built-in mode).
START_MODE = "execute"


def _cache_marked(instructions):
    if isinstance(instructions, str):
        return [{"type": "text", "text": instructions, "cache_control": CACHE_CONTROL}]
    blocks = [{"type": "text", "text": b} if isinstance(b, str) else dict(b) for b in instructions]
    if blocks:
        blocks[-1]["cache_control"] = CACHE_CONTROL
    return blocks


class Meter(ChatMiddleware):
    """Records each model call's usage and model; on the tuned arm, marks the
    system prompt for caching. Runs once per model call (inside the function loop)."""

    def __init__(self, session: "Session", cache_system: bool):
        self.session = session
        self.cache_system = cache_system

    async def process(self, context: ChatContext, call_next):
        if context.options is not None and context.options.get("tool_choice") == "none":
            self.session.forced_final = True
        if self.cache_system and context.options and context.options.get("instructions"):
            context.options["instructions"] = _cache_marked(context.options["instructions"])
        await call_next()
        r = context.result
        u = getattr(r, "usage_details", None) or {}
        read = u.get("cache_read_input_token_count") or 0
        written = u.get("cache_creation_input_token_count") or 0
        self.session.calls.append(CallUsage(uncached=(u.get("input_token_count") or 0) - read - written,
                                            cache_read=read, cache_write=written,
                                            output=u.get("output_token_count") or 0))
        if model := getattr(r, "model_id", None) or getattr(r, "model", None):
            self.session.models.add(model)
        for m in getattr(r, "messages", None) or []:
            for c in m.contents or []:
                if getattr(c, "type", None) == "function_call":
                    self.session.tool_counts[c.name] = self.session.tool_counts.get(c.name, 0) + 1


class Session:
    def __init__(self, model, variant, root: pathlib.Path, max_calls, max_tokens, tag):
        self.calls: list[CallUsage] = []
        self.models: set[str] = set()
        self.tool_counts: dict[str, int] = {}
        self.forced_final = False
        self.extra = {"cacheSystem": variant == "tuned"}
        self._anthropic = AsyncAnthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"),
                                         base_url=os.environ.get("BENCH_ANTHROPIC_BASE_URL") or None,
                                         timeout=600, max_retries=4, default_headers={"x-bench-tag": tag})
        client = AnthropicClient(model=model, anthropic_client=self._anthropic,
                                 function_invocation_configuration={"max_iterations": max_calls - 1})
        self._memory_dir = tempfile.mkdtemp(prefix="maf_mem_")
        kwargs = {}
        if variant == "tuned" and os.environ.get("BENCH_DATASET") in COMPACTION_FAMILIES:
            strategy = ContextWindowCompactionStrategy(max_context_window_tokens=COMPACTION_WINDOW,
                                                       max_output_tokens=COMPACTION_OUTPUT_RESERVE)
            kwargs.update(before_compaction_strategy=strategy, after_compaction_strategy=strategy)
            self.extra["compaction"] = True
        self.agent = create_harness_agent(
            client=client, name="analyst", agent_instructions=SYSTEM_PROMPT,
            tools=all_tools(root, variant), max_output_tokens=max_tokens, disable_web_search=True,
            file_memory_store=FileSystemAgentFileStore(self._memory_dir),
            mode_provider=AgentModeProvider(default_mode=START_MODE),
            middleware=[Meter(self, cache_system=variant == "tuned")], **kwargs)
        self.thread = self.agent.create_session()

    async def turn(self, text: str) -> tuple[str, bool]:
        self.forced_final = False
        response = await self.agent.run(text, session=self.thread)
        return response.text or "", self.forced_final

    async def close(self):
        await self._anthropic.close()


async def open_session(model, variant, root, max_calls, max_tokens, tag):
    return Session(model, variant, root, max_calls, max_tokens, tag)
