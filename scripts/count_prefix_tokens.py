"""Count the tokens of each captured request's fixed prefix (system prompt and
tool definitions) with the provider's count_tokens endpoint, replacing the
conversation with one short user message so every framework is measured alike.

  python scripts/with_llm_env.py <env> -- .venv/bin/python scripts/count_prefix_tokens.py \
      name=path/to/request-001.json [name=...]
"""

import json
import os
import sys

import httpx


def main() -> None:
    base = os.environ.get("BENCH_LLM_UPSTREAM", "https://api.anthropic.com")
    headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
               "content-type": "application/json"}
    for arg in sys.argv[1:]:
        name, path = arg.split("=", 1)
        req = json.load(open(path))
        body = {"model": req["model"], "messages": [{"role": "user", "content": "hi"}]}
        for part in ("system", "tools"):
            if req.get(part):
                body[part] = req[part]
        resp = httpx.post(f"{base}/v1/messages/count_tokens", headers=headers, json=body, timeout=60)
        resp.raise_for_status()
        print(f"{name}\t{resp.json()['input_tokens']}")


if __name__ == "__main__":
    main()
