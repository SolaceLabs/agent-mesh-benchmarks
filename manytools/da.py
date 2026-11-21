"""Deep Agents arms for the many-tools family.

  stock       - create_deep_agent defaults plus all 80 tools bound directly.
  skills      - the 80 tools behind deepagents' SkillsMiddleware: one skill per
                domain whose SKILL.md lists its tools in metadata.include_tools;
                a tool is bound only after the model reads that SKILL.md
                (deepagents 0.7.32, middleware/skills.py + _skill_tools.py).
  toolsearch  - the 80 tools deferred behind Anthropic's server-side tool search
                (langchain ProviderToolSearchMiddleware, tool_search_tool_bm25).

The model, backend, call cap and general-purpose subagent are built exactly as in
arms/da/agent.py; only the tools and the tool-loading middleware differ.
"""

import os
import pathlib
import shutil

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, LocalShellBackend
from deepagents.middleware.skills import SkillsMiddleware
from deepagents.middleware.subagents import GENERAL_PURPOSE_SUBAGENT
from langchain.agents.middleware import ProviderToolSearchMiddleware
from langchain_core.tools import StructuredTool

from common.chat_models import chat_model as base_chat_model
from arms.da.agent import BENCH_BIN, SubagentTurnBudgetMiddleware, TurnBudgetMiddleware
from manytools import world as W
from manytools.gen import INSTRUCTION, OUT

SKILLS_DA = OUT / "skills-da"


def native_tools() -> list[StructuredTool]:
    """Each world tool with its exact spec schema; calls go through world.call like the MCP server's."""

    def bind(spec: W.ToolSpec) -> StructuredTool:
        def run(**kwargs) -> str:
            return W.call(spec.name, {k: v for k, v in kwargs.items() if v is not None})

        return StructuredTool.from_function(func=run, name=spec.name, description=spec.description,
                                            args_schema=spec.schema, infer_schema=False)

    return [bind(s) for s in W.TOOLS]


def chat_model(model: str, max_tokens: int, **profile_overrides):
    llm = base_chat_model(model, max_tokens)
    if profile_overrides:
        llm.profile = {**(llm.profile or {}), **profile_overrides}
    return llm


def backend_for(root: pathlib.Path) -> CompositeBackend:
    shell = LocalShellBackend(root_dir=str(root), virtual_mode=False,
                              env={"PATH": f"{BENCH_BIN}:/usr/bin:/bin", "HOME": str(root)})
    return CompositeBackend(default=shell, routes={}, artifacts_root=str(root))


def build_agent(model: str, variant: str, root: pathlib.Path, max_calls: int, max_tokens: int):
    general_purpose = {**GENERAL_PURPOSE_SUBAGENT, "middleware": [SubagentTurnBudgetMiddleware(max_calls)]}
    budget = TurnBudgetMiddleware(max_calls)
    tools = native_tools()
    backend = backend_for(root)
    if variant == "stock":
        llm = chat_model(model, max_tokens)
        return create_deep_agent(model=llm, tools=tools, system_prompt=INSTRUCTION, backend=backend,
                                 middleware=[budget], subagents=[general_purpose])
    if variant == "toolsearch":
        llm = chat_model(model, max_tokens)
        search = ProviderToolSearchMiddleware(searchable_tools=[t.name for t in tools])
        return create_deep_agent(model=llm, tools=tools, system_prompt=INSTRUCTION, backend=backend,
                                 middleware=[budget, search], subagents=[general_purpose])
    if variant == "skills":
        # The provider route (LiteLLM -> Bedrock) rejects an inline tool definition in a
        # mid-conversation tool_addition block, so the profile says it cannot take one and
        # deepagents falls back to binding each disclosed tool to the request's tool list.
        llm = chat_model(model, max_tokens, mid_conversation_tools=False)
        shutil.copytree(SKILLS_DA, root / "skills")
        skills = SkillsMiddleware(backend=backend, sources=[str(root / "skills")], tools=tools)
        return create_deep_agent(model=llm, tools=[], system_prompt=INSTRUCTION, backend=backend,
                                 middleware=[budget, skills], subagents=[general_purpose])
    raise ValueError(f"unknown manytools DA variant {variant}")
