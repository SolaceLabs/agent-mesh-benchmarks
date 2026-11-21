"""Print one attempt's model calls from the tap (tools sent, prompt size, tool calls
with arguments, result heads, reply), for reading transcripts on both sides.

  python -m manytools.transcript <arm.jsonl> <tap-arm.jsonl> <taskId> [repeat]
"""

import json
import pathlib
import sys

from analysis.behaviour import calls_for


def main() -> None:
    rec_path, tap_path, task = sys.argv[1:4]
    repeat = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    recs = sorted((json.loads(l) for l in pathlib.Path(rec_path).read_text().splitlines() if l.strip()),
                  key=lambda r: r["startedAt"])
    taps = [json.loads(l) for l in pathlib.Path(tap_path).read_text().splitlines() if l.strip()]
    for rec, nxt in zip(recs, [r["startedAt"] for r in recs[1:]] + [None]):
        if rec["taskId"] != task or rec["repeat"] != repeat:
            continue
        print("TASK", task, "pass", rec["grade"]["pass"], "status", rec["status"])
        for t in rec["turns"]:
            print("REPLY:", t["text"][:600].replace("\n", " | "))
        for c in calls_for(rec, taps, nxt):
            u = c.get("usage") or {}
            p = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            r = c.get("response") or {}
            print(f"- {c.get('status')} tools={c.get('tools')} prompt={p} out={u.get('output_tokens')}")
            for res in c.get("toolResults") or []:
                print("    result:", res["text"][:160].replace("\n", " "))
            for name, args in zip(r.get("toolCalls") or [], r.get("toolInputs") or []):
                print("    call:", name, args[:200])
            if r.get("text"):
                print("    text:", r["text"][:200].replace("\n", " | "))


if __name__ == "__main__":
    main()
