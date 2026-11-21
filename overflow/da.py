"""Deep Agents arm for the overflow family.

  stock - create_deep_agent defaults plus the two service-logs tools, with the
          model profile's max_input_tokens set to the 200k window the tap
          enforces. That one profile value is how Deep Agents is told its window:
          summarization then triggers at 85% of it (counted approximately),
          keeps the last 10%, and offloads the full history to
          /conversation_history; tool results over 20k tokens are evicted to files
          and a provider "prompt is too long" error triggers its overflow recovery.
          Everything else is as in arms/da/agent.py.
  out32k - stock with max_tokens 32,000 instead of the bench's 128,000, so the
          output reservation no longer takes most of the window (see build_agent).
"""

import pathlib

from deepagents import create_deep_agent
from deepagents.middleware.subagents import GENERAL_PURPOSE_SUBAGENT

from arms.da.agent import SubagentTurnBudgetMiddleware, TurnBudgetMiddleware
from manytools.da import backend_for, chat_model
from overflow.gen import INSTRUCTION
from overflow.mcp_server import native_tools

WINDOW = 200_000


def build_agent(model: str, variant: str, root: pathlib.Path, max_calls: int, max_tokens: int):
    # Deep Agents reserves the request's max_tokens plus 5% out of the window
    # (SummarizationMiddleware._input_budget): with the bench's 128k max_tokens a 200k
    # window leaves it 62k of input. out32k sends max_tokens 32k instead (158k of input);
    # SAM always sends 128k and the window tap, like the API for Claude 4.5+, checks
    # only the prompt against the window.
    if variant == "out32k":
        max_tokens = 32_000
    elif variant != "stock":
        raise ValueError(f"unknown overflow DA variant {variant}")
    llm = chat_model(model, max_tokens, max_input_tokens=WINDOW)
    general_purpose = {**GENERAL_PURPOSE_SUBAGENT, "middleware": [SubagentTurnBudgetMiddleware(max_calls)]}
    return create_deep_agent(model=llm, tools=native_tools(), system_prompt=INSTRUCTION, backend=backend_for(root),
                             middleware=[TurnBudgetMiddleware(max_calls)], subagents=[general_purpose])
