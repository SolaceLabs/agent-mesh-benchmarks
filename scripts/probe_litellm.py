"""Probe a LiteLLM proxy for the benchmark: model names, Anthropic /v1/messages
support, and whether usage carries cache read/write counts on a repeated prefix.

  python scripts/probe_litellm.py <env-file> [model ...]

The env file holds LITELLM_BASE and LITELLM_KEY; the key is never printed.
"""

import json
import pathlib
import sys

import httpx


def load_env(path: str) -> dict:
    env = {}
    for line in pathlib.Path(path).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"')
    return env


def main() -> None:
    env = load_env(sys.argv[1])
    base, key = env["LITELLM_BASE"].rstrip("/"), env["LITELLM_KEY"]
    http = httpx.Client(timeout=120)
    models = http.get(f"{base}/v1/models", headers={"Authorization": f"Bearer {key}"}).json()
    ids = [m["id"] for m in models.get("data", [])]
    print("models matching sonnet/haiku 5-5:", [i for i in ids if ("5-5" in i or "5.5" in i)
                                                and ("sonnet" in i or "haiku" in i)])
    padding = "Reference text for caching. " * 900
    for model in sys.argv[2:]:
        for attempt in (1, 2):
            body = {"model": model, "max_tokens": 64,
                    "system": [{"type": "text", "text": padding, "cache_control": {"type": "ephemeral"}}],
                    "messages": [{"role": "user", "content": "Reply with the single word OK."}]}
            r = http.post(f"{base}/v1/messages", json=body,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
            out = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            print(model, f"call {attempt}", r.status_code, "model=", out.get("model"),
                  "usage=", json.dumps(out.get("usage")), "error=", str(out.get("error"))[:200] if "error" in out else "")


if __name__ == "__main__":
    main()
