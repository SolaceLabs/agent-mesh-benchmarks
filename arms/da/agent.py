"""LangChain Deep Agents arm.

Two variants:
  stock   - create_deep_agent defaults: filesystem tools, `execute` through
            LocalShellBackend, write_todos, the general-purpose `task` subagent,
            tool-result eviction over 20k tokens, summarization at 85% of the
            window, Anthropic prompt caching (applied because the model is a
            direct ChatAnthropic).
  matched - stock plus SQL and JMESPath tools with the same preview limits as
            SAM's query_data_with_sql / transform_data_with_jmespath (50 rows,
            2,048 bytes), so a SAM win that is only "SAM ships a SQL tool" shows
            up as DA-matched closing the gap.

The model-call cap and the parent/subagent usage split were validated against
deepagents 0.6.12 and 0.7.0.
"""

import io
import json
import os
import pathlib
import threading
from typing import Annotated, Any, NotRequired

import duckdb
import jmespath
import pandas as pd
from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, LocalShellBackend
from deepagents.middleware.subagents import GENERAL_PURPOSE_SUBAGENT
from langchain.agents.middleware.types import AgentMiddleware, AgentState, PrivateStateAttr, hook_config
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.channels.untracked_value import UntrackedValue

from common.chat_models import chat_model
from common.pricing import CallUsage

SYSTEM_PROMPT = "You are a data analyst agent."
# Multi-agent arms (da-delegate, sam-mesh) share these words.
ORCHESTRATOR_PROMPT = ("You are an orchestrator. You do not analyze data yourself: delegate any data work "
                       "to the data analyst, then present its result to the user.")
DATA_ANALYST_DESCRIPTION = ("Data analyst: queries CSV and JSON files with SQL, JMESPath and Python, and builds "
                            "the tables and reports the user asks for.")
# The three-tier chain (da-chain, sam-chain in arms/sam/config/agent-chain.yaml)
# shares these words.
CHAIN_ORCHESTRATOR_PROMPT = ("You are an orchestrator. You do not answer from data yourself: delegate every "
                             "question to the sales lead, then present its result to the user.")
SALES_LEAD_PROMPT = ("You are the sales lead. You do not query data yourself: delegate the data work to the "
                     "orders analyst, then return its result.")
SALES_LEAD_DESCRIPTION = "Sales lead: answers sales and orders questions by directing the orders analyst."
ORDERS_ANALYST_DESCRIPTION = ("Orders analyst: fetches orders from the orders API and computes answers and tables "
                              "over them.")
PREVIEW_ROWS = 50
PREVIEW_BYTES = 2048
BENCH_BIN = str(pathlib.Path(__file__).resolve().parents[2] / ".venv" / "bin")

LAST_CALL_WARNING = (
    "## Important\n\n"
    "This is your LAST allowed response. You must provide a final "
    "answer now. Do not request any more tool calls."
)


class TurnBudgetState(AgentState):
    da_llm_calls: NotRequired[Annotated[int, UntrackedValue, PrivateStateAttr]]
    da_turn_cap_hit: NotRequired[Annotated[bool, UntrackedValue, PrivateStateAttr]]
    da_sub_llm_calls: NotRequired[Annotated[int, UntrackedValue, PrivateStateAttr]]
    da_sub_turn_cap_hit: NotRequired[Annotated[bool, UntrackedValue, PrivateStateAttr]]


def accumulated_ai_text(state) -> str:
    parts = []
    for m in (state or {}).get("messages", []):
        if not isinstance(m, AIMessage):
            continue
        c = m.content
        if isinstance(c, str) and c.strip():
            parts.append(c)
        elif isinstance(c, list):
            parts += [b["text"] for b in c if isinstance(b, dict) and b.get("type") == "text"
                      and (b.get("text") or "").strip()]
    return "\n\n".join(parts)


class TurnBudgetMiddleware(AgentMiddleware):
    """Caps model invocations per agent invocation with SAM's terminal behaviour:
    halt without a synthetic message, and warn on the last allowed call."""

    state_schema = TurnBudgetState
    calls_key = "da_llm_calls"
    cap_key = "da_turn_cap_hit"
    append_accumulated_on_cap = False

    def __init__(self, max_calls: int) -> None:
        super().__init__()
        self.max_calls = max_calls

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime) -> dict[str, Any] | None:
        if state.get(self.calls_key, 0) < self.max_calls:
            return None
        update: dict[str, Any] = {"jump_to": "end", self.cap_key: True}
        if self.append_accumulated_on_cap and (text := accumulated_ai_text(state)):
            update["messages"] = [AIMessage(content=text)]
        return update

    def after_model(self, state, runtime) -> dict[str, Any] | None:
        return {self.calls_key: state.get(self.calls_key, 0) + 1}

    def wrap_model_call(self, request, handler):
        used = request.state.get(self.calls_key, 0)
        if used == self.max_calls - 1 and used > 0:
            content = getattr(request.system_message, "content", "") if request.system_message else ""
            if isinstance(content, list):
                merged = list(content) + [{"type": "text", "text": "\n\n" + LAST_CALL_WARNING}]
            else:
                merged = (content or "") + "\n\n" + LAST_CALL_WARNING
            request = request.override(system_message=SystemMessage(content=merged))
        return handler(request)


class SubagentTurnBudgetState(AgentState):
    # Private, so a subagent's counter never flows back into its parent's state:
    # in the chain arm the parent (the sales lead) counts its own calls under the
    # same key, and two analysts returning in one step would also collide there.
    da_sub_llm_calls: NotRequired[Annotated[int, UntrackedValue, PrivateStateAttr]]
    da_sub_turn_cap_hit: NotRequired[Annotated[bool, UntrackedValue, PrivateStateAttr]]


class SubagentTurnBudgetMiddleware(TurnBudgetMiddleware):
    state_schema = SubagentTurnBudgetState
    calls_key = "da_sub_llm_calls"
    cap_key = "da_sub_turn_cap_hit"
    append_accumulated_on_cap = True


def call_usage_from_message(message) -> tuple[CallUsage, str]:
    """Usage of one model response, preferring Anthropic's raw usage block.

    Raw Anthropic `input_tokens` is the uncached part only. langchain's
    usage_metadata.input_tokens is the TOTAL prompt (uncached + reads + writes)
    and moves cache writes into ephemeral_5m/1h when that breakdown is present.
    Returns the source used so the accounting probe can compare the two.
    """
    meta = getattr(message, "response_metadata", None) or {}
    openai_raw = meta.get("token_usage") or {}
    if "prompt_tokens" in openai_raw:
        details = openai_raw.get("prompt_tokens_details") or {}
        read = details.get("cached_tokens") or 0
        write = details.get("cache_write_tokens") or openai_raw.get("cache_creation_input_tokens") or 0
        return CallUsage(uncached=max(0, (openai_raw.get("prompt_tokens") or 0) - read - write), cache_read=read,
                         cache_write=write, output=openai_raw.get("completion_tokens") or 0), "raw_openai"
    raw = meta.get("usage") or {}
    if "input_tokens" in raw:
        return CallUsage(uncached=raw.get("input_tokens") or 0,
                         cache_read=raw.get("cache_read_input_tokens") or 0,
                         cache_write=raw.get("cache_creation_input_tokens") or 0,
                         output=raw.get("output_tokens") or 0), "raw"
    um = getattr(message, "usage_metadata", None) or {}
    det = um.get("input_token_details", {}) or {}
    read = det.get("cache_read") or 0
    write = ((det.get("cache_creation") or 0) + (det.get("ephemeral_5m_input_tokens") or 0)
             + (det.get("ephemeral_1h_input_tokens") or 0))
    total = um.get("input_tokens") or 0
    return CallUsage(uncached=max(0, total - read - write), cache_read=read, cache_write=write,
                     output=um.get("output_tokens") or 0), "usage_metadata"


class UsageRecorder(BaseCallbackHandler):
    """Every model request's usage, parent loop and subagents alike.

    Registered in the parent's run config, so langgraph propagates it into the
    `task` subagent's nested invocation. A call is a subagent call when its
    checkpoint namespace is nested ("tools:<id>|model:<id>") or it carries
    lc_agent_name.
    """

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._scope: dict = {}
        self.calls: list[CallUsage] = []
        self.subagent_calls = 0
        self.sources: set[str] = set()
        self.models: set[str] = set()

    def on_chat_model_start(self, serialized, messages, *, metadata=None, **kw) -> None:
        md = metadata or {}
        ns = str(md.get("langgraph_checkpoint_ns") or "")
        with self._lock:
            self._scope[kw.get("run_id")] = bool(md.get("lc_agent_name")) or ns.startswith("tools:") or "|" in ns

    def on_llm_end(self, response, **kw) -> None:
        try:
            message = response.generations[0][0].message
        except (IndexError, AttributeError):
            return
        usage, source = call_usage_from_message(message)
        with self._lock:
            if self._scope.pop(kw.get("run_id"), False):
                self.subagent_calls += 1
            self.calls.append(usage)
            self.sources.add(source)
            if model := (message.response_metadata or {}).get("model_name") or (message.response_metadata or {}).get("model"):
                self.models.add(model)


def _preview(df: pd.DataFrame) -> str:
    text = df.head(PREVIEW_ROWS).to_csv(index=False)
    return text[:PREVIEW_BYTES]


def matched_tools(root: pathlib.Path):
    data = root / "data"
    results = root / "results"

    def resolve(name: str) -> pathlib.Path:
        # The backend runs on real paths, so an absolute name inside the workspace
        # (a data file from the prompt, an output_file from an earlier call) is used
        # as is; any other absolute name is read as workspace-relative.
        if name.startswith("/") and pathlib.Path(name).resolve().is_relative_to(root.resolve()):
            p = pathlib.Path(name)
        else:
            p = (root / name.lstrip("/")) if name.startswith("/") else (data / name)
        if not p.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"path outside the workspace: {name}")
        return p

    def load_table(path: pathlib.Path) -> pd.DataFrame:
        if path.suffix == ".csv":
            return pd.read_csv(path)
        obj = json.loads(path.read_text())
        return pd.json_normalize(obj) if isinstance(obj, list) else pd.json_normalize([obj])

    def save(df: pd.DataFrame, output_filename: str | None) -> pathlib.Path:
        results.mkdir(exist_ok=True)
        out = results / (output_filename or f"result_{len(list(results.iterdir())) + 1}.csv")
        df.to_csv(out, index=False)
        return out

    @tool
    def query_data_with_sql(sql_query: str, input_files: dict[str, str], output_filename: str | None = None) -> str:
        """Run a read-only SQL query (DuckDB dialect) over CSV or JSON files.

        input_files maps a table name to a file path (relative to /data or absolute,
        e.g. {"payments": "payments.csv"}). The full result is saved as a CSV under
        /results; the reply carries its path, row count and a preview of up to 50
        rows / 2,048 bytes."""
        try:
            con = duckdb.connect()
            for table, name in input_files.items():
                con.register(table, load_table(resolve(name)))
            df = con.execute(sql_query).df()
        except Exception as e:  # the model sees the error and can fix the query
            return json.dumps({"status": "error", "message": str(e)[:2000]})
        out = save(df, output_filename)
        return json.dumps({"status": "success", "output_file": str(out), "result_rows": len(df),
                           "result_preview": _preview(df), "result_truncated": len(df) > PREVIEW_ROWS})

    @tool
    def transform_data_with_jmespath(input_filename: str, jmespath_expression: str,
                                     output_filename: str | None = None) -> str:
        """Apply a JMESPath expression to a JSON or CSV file (CSV rows become a list
        of objects). The full result is saved under /results; the reply carries its
        path and a preview of up to 50 rows / 2,048 bytes."""
        try:
            path = resolve(input_filename)
            obj = (pd.read_csv(path).to_dict("records") if path.suffix == ".csv"
                   else json.loads(path.read_text()))
            result = jmespath.search(jmespath_expression, obj)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)[:2000]})
        results.mkdir(exist_ok=True)
        out = results / (output_filename or f"result_{len(list(results.iterdir())) + 1}.json")
        out.write_text(json.dumps(result, default=str))
        rows = len(result) if isinstance(result, list) else 1
        preview = json.dumps(result[:PREVIEW_ROWS] if isinstance(result, list) else result, default=str)
        return json.dumps({"status": "success", "output_file": str(out), "result_rows": rows,
                           "result_preview": preview[:PREVIEW_BYTES],
                           "result_truncated": len(preview) > PREVIEW_BYTES or rows > PREVIEW_ROWS})

    return [query_data_with_sql, transform_data_with_jmespath]


def api_tools() -> list:
    """The orders API (apisession/api.py) as native tools: the same functions and the
    same JSON text the SAM arm gets from the stdio MCP server."""
    from apisession import api

    return [tool(api.list_orders), tool(api.customer_orders)]


def build_agent(model: str, variant: str, root: pathlib.Path, max_calls: int, max_tokens: int):
    llm = chat_model(model, max_tokens)
    # Real paths, not virtual mode: in virtual mode the file tools see /data/x while
    # `execute` runs a real shell where /data does not exist, so the agent could
    # read a file it could not compute on. The prompt names the real directory.
    shell = LocalShellBackend(root_dir=str(root), virtual_mode=False,
                              env={"PATH": f"{BENCH_BIN}:/usr/bin:/bin", "HOME": str(root)})
    # With real paths the filesystem middleware evicts large tool results to
    # /large_tool_results at the filesystem root, which is read-only, so every
    # eviction failed and the result stayed inline. Rooting its artifacts in the
    # workspace restores Deep Agents' default eviction of results over 20k tokens.
    backend = CompositeBackend(default=shell, routes={}, artifacts_root=str(root))
    tools = matched_tools(root) if variant == "matched" else []
    system_prompt = SYSTEM_PROMPT
    if os.environ.get("BENCH_API_TOOLS") == "1":
        tools = tools + api_tools()
    if module := os.environ.get("BENCH_TOOLS_MODULE"):
        # A family's service API (e.g. logsession.api): its TOOLS as native tools, the
        # same functions the SAM arm reaches over that family's stdio MCP server.
        import importlib

        tools = tools + [tool(fn) for fn in importlib.import_module(module).TOOLS]
    if os.environ.get("BENCH_FEED") == "1":
        # The event-feed monitor: the rules are its whole instruction, as on SAM.
        from feed import api as feed_api
        from feed.rules import RULES

        tools = tools + [tool(feed_api.list_events)]
        system_prompt = RULES
    general_purpose = {**GENERAL_PURPOSE_SUBAGENT, "middleware": [SubagentTurnBudgetMiddleware(max_calls)]}
    if variant == "chain":
        # Three tiers: the orchestrator delegates to a sales lead, itself a deep
        # agent whose only subagent is the orders analyst holding the API tools,
        # mirroring the SAM chain arm's three peer agents.
        analyst = {"name": "orders-analyst", "description": ORDERS_ANALYST_DESCRIPTION,
                   "system_prompt": SYSTEM_PROMPT, "tools": api_tools(),
                   "middleware": [SubagentTurnBudgetMiddleware(max_calls)]}
        lead = create_deep_agent(model=llm, tools=[], system_prompt=SALES_LEAD_PROMPT, backend=backend,
                                 middleware=[SubagentTurnBudgetMiddleware(max_calls)],
                                 subagents=[general_purpose, analyst])
        lead_spec = {"name": "sales-lead", "description": SALES_LEAD_DESCRIPTION, "runnable": lead}
        return create_deep_agent(model=llm, tools=[], system_prompt=CHAIN_ORCHESTRATOR_PROMPT, backend=backend,
                                 middleware=[TurnBudgetMiddleware(max_calls)], subagents=[general_purpose, lead_spec])
    if variant == "delegate":
        # Multi-agent: the parent orchestrates and a data-analyst subagent with the
        # matched data tools does the work, mirroring the SAM mesh arm (an
        # orchestrator and a DataAgent peer given the same two instructions).
        analyst = {"name": "data-analyst", "description": DATA_ANALYST_DESCRIPTION,
                   "system_prompt": SYSTEM_PROMPT, "tools": matched_tools(root),
                   "middleware": [SubagentTurnBudgetMiddleware(max_calls)]}
        return create_deep_agent(model=llm, tools=[], system_prompt=ORCHESTRATOR_PROMPT, backend=backend,
                                 middleware=[TurnBudgetMiddleware(max_calls)], subagents=[general_purpose, analyst])
    return create_deep_agent(model=llm, tools=tools, system_prompt=system_prompt, backend=backend,
                             middleware=[TurnBudgetMiddleware(max_calls)], subagents=[general_purpose])
