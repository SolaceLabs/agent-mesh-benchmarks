"""Does a LiteLLM-routed non-Anthropic model cache a repeated prefix, and does it need a marker?

  python scripts/probe_openai_cache.py <env-file> <model> [model ...]

Chat Completions calls, each sent twice with the same ~6k-token system prompt:
  none          no cache marker (OpenAI-style automatic caching)
  system_mark   cache_control on the system content block
  last_mark     cache_control on the last user content block
Prints the raw usage of each call; the key is never printed.
"""

import json
import sys
import time
import uuid

import httpx

sys.path.insert(0, ".")
from scripts.probe_litellm import load_env  # noqa: E402


def body(model: str, mode: str, salt: str) -> dict:
    sys_text = f"[{salt}] You answer in one word. " + "Reference material for the probe. " * 900
    sys_block = {"type": "text", "text": sys_text}
    user_block = {"type": "text", "text": "Reply with the single word OK."}
    if mode == "system_mark":
        sys_block["cache_control"] = {"type": "ephemeral"}
    if mode == "last_mark":
        user_block["cache_control"] = {"type": "ephemeral"}
    return {"model": model, "max_tokens": 256,
            "messages": [{"role": "system", "content": [sys_block]}, {"role": "user", "content": [user_block]}]}


def main() -> None:
    env = load_env(sys.argv[1])
    base, key = env["LITELLM_BASE"].rstrip("/"), env["LITELLM_KEY"]
    http = httpx.Client(timeout=180)
    for model in sys.argv[2:]:
        for mode in ("none", "system_mark", "last_mark"):
            salt = uuid.uuid4().hex[:8]
            for attempt in (1, 2):
                r = http.post(f"{base}/v1/chat/completions", json=body(model, mode, salt),
                              headers={"Authorization": f"Bearer {key}"})
                out = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                print(model, mode, f"call {attempt}", r.status_code, json.dumps(out.get("usage")),
                      str(out.get("error"))[:300] if "error" in out else "")
                time.sleep(2)


if __name__ == "__main__":
    main()
