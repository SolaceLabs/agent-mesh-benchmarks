"""Debug: which model calls does UsageRecorder see, and what usage does each carry?

  BENCH_ANTHROPIC_BASE_URL=... python scripts/with_llm_env.py <env> -- python scripts/debug_da_usage.py
"""

import json
import pathlib
import tempfile
import uuid

from langchain_core.callbacks import BaseCallbackHandler

from arms.da.agent import UsageRecorder, build_agent


class Spy(BaseCallbackHandler):
    def on_chat_model_start(self, serialized, messages, *, run_id=None, metadata=None, **kw):
        print("START", run_id, (metadata or {}).get("langgraph_checkpoint_ns"))

    def on_llm_end(self, response, *, run_id=None, **kw):
        try:
            m = response.generations[0][0].message
            print("END", run_id, "usage_metadata=", json.dumps(m.usage_metadata),
                  "raw=", json.dumps((m.response_metadata or {}).get("usage")))
        except Exception as e:
            print("END", run_id, "unreadable:", type(e).__name__, e)

    def on_llm_error(self, error, *, run_id=None, **kw):
        print("ERROR", run_id, type(error).__name__, str(error)[:200])


root = pathlib.Path(tempfile.mkdtemp())
(root / "data").mkdir()
(root / "data" / "hello.txt").write_text("hello world\n")
agent = build_agent("claude-haiku-5-5", "stock", root, 10, 4000)
rec = UsageRecorder()
agent.invoke({"messages": [{"role": "user", "content": "List /data, read hello.txt, then reply DONE."}]},
             config={"configurable": {"thread_id": str(uuid.uuid4())}, "callbacks": [rec, Spy()]})
print("recorder calls:", len(rec.calls), [vars(c) for c in rec.calls], rec.sources)
