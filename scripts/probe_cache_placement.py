"""Does a cache marker survive the proxy? Two conversations of three growing turns.

  python scripts/probe_cache_placement.py <env-file> <model>

A: top-level `cache_control` (Anthropic automatic caching, how Deep Agents' caching
   middleware marks the conversation).
B: an explicit `cache_control` on the last message block (how SAM marks it).
If the proxy forwards the marker, turns 2 and 3 read the earlier turns from
cache; if it drops it, only the system-prompt mark caches.
"""

import json
import sys

import httpx

sys.path.insert(0, ".")
from scripts.probe_litellm import load_env  # noqa: E402


def main() -> None:
    env = load_env(sys.argv[1])
    model = sys.argv[2]
    base, key = env["LITELLM_BASE"].rstrip("/"), env["LITELLM_KEY"]
    http = httpx.Client(timeout=120)
    system = [{"type": "text", "text": "You are terse. " * 400, "cache_control": {"type": "ephemeral"}}]
    filler = "Here is a long note to grow the conversation. " * 300
    for mode in ("top_level", "last_message"):
        messages = []
        for turn in range(3):
            messages.append({"role": "user", "content": [{"type": "text", "text": f"{filler} Turn {turn} ({mode}). Say OK."}]})
            body = {"model": model, "max_tokens": 16, "system": system, "messages": json.loads(json.dumps(messages))}
            if mode == "top_level":
                body["cache_control"] = {"type": "ephemeral"}
            else:
                body["messages"][-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
            r = http.post(f"{base}/v1/messages", json=body, headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
            u = r.json().get("usage", {})
            print(mode, "turn", turn, r.status_code, "uncached", u.get("input_tokens"), "read",
                  u.get("cache_read_input_tokens"), "write", u.get("cache_creation_input_tokens"))
            messages.append({"role": "assistant", "content": [{"type": "text", "text": "OK"}]})


if __name__ == "__main__":
    main()
