"""Does automatic caching reuse a growing conversation? Three turns, each adds an assistant reply and a long user note.

  python scripts/probe_openai_growth.py <env-file> <model> [model ...]
"""

import json
import sys
import uuid

import httpx

sys.path.insert(0, ".")
from scripts.probe_litellm import load_env  # noqa: E402


def main() -> None:
    env = load_env(sys.argv[1])
    base, key = env["LITELLM_BASE"].rstrip("/"), env["LITELLM_KEY"]
    http = httpx.Client(timeout=180)
    for model in sys.argv[2:]:
        salt = uuid.uuid4().hex[:8]
        msgs = [{"role": "system", "content": f"[{salt}] Answer in one word. " + "Reference material. " * 1200}]
        for turn in range(3):
            msgs.append({"role": "user", "content": f"Note {turn}: " + "A long note to grow the conversation. " * 250 + " Reply OK."})
            r = http.post(f"{base}/v1/chat/completions", json={"model": model, "max_tokens": 256, "messages": msgs},
                          headers={"Authorization": f"Bearer {key}"})
            out = r.json()
            u = out.get("usage") or {}
            d = u.get("prompt_tokens_details") or {}
            print(model, f"turn {turn + 1}", r.status_code, "prompt", u.get("prompt_tokens"), "read", d.get("cached_tokens"),
                  "write", d.get("cache_write_tokens"), "out", u.get("completion_tokens"),
                  "reasoning", (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                  str(out.get("error"))[:200] if "error" in out else "")
            msgs.append({"role": "assistant", "content": (out.get("choices") or [{}])[0].get("message", {}).get("content") or "OK"})


if __name__ == "__main__":
    print(json.dumps(sys.argv[2:]))
    main()
