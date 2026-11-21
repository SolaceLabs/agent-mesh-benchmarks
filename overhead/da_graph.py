"""The stock Deep Agents agent, as LangGraph's server loads it (overhead/langgraph.json).

Mirrors arms/da/agent.py's stock arm: streaming ChatAnthropic with max_tokens 128,000, a local
shell backend over a real workspace folder, the default subagent. The model URL points at the
mock in overhead/mock_anthropic.py.
"""

import os
import pathlib

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, LocalShellBackend
from langchain_anthropic import ChatAnthropic

ROOT = pathlib.Path(os.environ.get("OVERHEAD_DA_ROOT", "/tmp/agent-mesh-benchmarks/overhead-da"))
ROOT.mkdir(parents=True, exist_ok=True)

llm = ChatAnthropic(model=os.environ.get("BENCH_MODEL", "claude-sonnet-5-5"), max_tokens=128000, timeout=600,
                    max_retries=0, streaming=True, api_key="mock", base_url=os.environ["MOCK_URL"])
shell = LocalShellBackend(root_dir=str(ROOT), virtual_mode=False, env={"PATH": "/usr/bin:/bin", "HOME": str(ROOT)})
graph = create_deep_agent(model=llm, tools=[], system_prompt="You are a data analyst agent.",
                          backend=CompositeBackend(default=shell, routes={}, artifacts_root=str(ROOT)))
