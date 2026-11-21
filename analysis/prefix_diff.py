"""How much of each request repeats the previous request's prefix: the part a prefix cache can reuse.

  python -m analysis.prefix_diff results/prefix-probe/gpt-6-luna/tap-sam.bodies

Each body is a Chat Completions request. For every request after the first: whether the system prompt and the
tools changed, the first message that differs from the previous request, and the shared prefix in characters
(system, tools and messages serialized in order) as a share of the previous request. A drop below 100% means an
earlier part of the prompt was rewritten, which a prefix cache must read again (or write) from that point.
"""

import json
import pathlib
import sys


def normalized(message: dict) -> dict:
    """The message as the model reads it: a list of text blocks becomes its joined text, and cache markers drop
    out, since moving a cache breakpoint changes the request's JSON but not its tokens."""
    m = {k: v for k, v in message.items() if k not in ("cache_control", "prompt_cache_breakpoint")}
    content = m.get("content")
    if isinstance(content, list) and all(isinstance(b, dict) and b.get("type") == "text" for b in content):
        m["content"] = "".join(b.get("text") or "" for b in content)
    return m


def messages(body: dict) -> list:
    """Chat Completions messages, or Gemini contents behind its system instruction."""
    if "contents" in body:
        return [{"role": "system", "content": body.get("systemInstruction")}] + body["contents"]
    return body["messages"]


def serialized(body: dict) -> str:
    return json.dumps(body.get("tools"), sort_keys=True) + "".join(
        json.dumps(normalized(m), sort_keys=True) for m in messages(body))


def common_prefix(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def main() -> None:
    bodies = [json.loads(p.read_text()) for p in sorted(pathlib.Path(sys.argv[1]).glob("request-*.json"))]
    rewrites, total_lost = 0, 0
    print(f"{'req':>4} {'msgs':>5} {'sys':>4} {'tools':>5} {'first diff':>10} {'shared of prev':>14} {'lost chars':>10}")
    for i in range(1, len(bodies)):
        prev, cur = bodies[i - 1], bodies[i]
        pm, cm = messages(prev), messages(cur)
        sys_changed = pm[0] != cm[0]
        tools_changed = prev.get("tools") != cur.get("tools")
        first = next((k for k, (a, b) in enumerate(zip(pm, cm))
                      if normalized(a) != normalized(b)), None)
        a, b = serialized(prev), serialized(cur)
        shared = common_prefix(a, b)
        lost = len(a) - shared
        if lost:
            rewrites += 1
            total_lost += lost
        print(f"{i + 1:4} {len(cm):5} {'yes' if sys_changed else '':>4} {'yes' if tools_changed else '':>5} "
              f"{'' if first is None else first:>10} {shared / len(a):13.0%} {lost:10,}")
    print(f"requests that rewrite earlier content: {rewrites} of {len(bodies) - 1}; characters re-read: {total_lost:,}")


if __name__ == "__main__":
    main()
