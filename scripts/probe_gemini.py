"""Probe a Gemini API key: which endpoint serves the model, and whether implicit caching reuses a growing
conversation. Three turns, each adding a long note; prints the raw usageMetadata of each. The key is never
printed.

  python scripts/probe_gemini.py <env-file with GEMINI_API_KEY> <model>
"""

import json
import sys
import uuid

import httpx

sys.path.insert(0, ".")
from scripts.probe_litellm import load_env  # noqa: E402

ENDPOINTS = {
    "agent-platform-global": "https://aiplatform.googleapis.com/v1beta1/publishers/google/models/{m}:generateContent",
    "gemini-api": "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
}


def main() -> None:
    key = load_env(sys.argv[1])["GEMINI_API_KEY"]
    model = sys.argv[2]
    http = httpx.Client(timeout=180)
    salt = uuid.uuid4().hex[:8]
    system = {"parts": [{"text": f"[{salt}] Answer in one word. " + "Reference material for the probe. " * 900}]}
    for name, url in ENDPOINTS.items():
        r = http.post(url.format(m=model), headers={"x-goog-api-key": key},
                      json={"systemInstruction": system, "contents": [{"role": "user", "parts": [{"text": "Reply OK."}]}]})
        print(name, r.status_code, (r.json().get("error") or {}).get("message", "")[:200] if r.status_code != 200 else "ok")
        if r.status_code != 200:
            continue
        contents = []
        for turn in range(3):
            contents.append({"role": "user", "parts": [{"text": f"Note {turn}: " + "A long note to grow the conversation. " * 250 + " Reply OK."}]})
            r = http.post(url.format(m=model), headers={"x-goog-api-key": key},
                          json={"systemInstruction": system, "contents": contents})
            out = r.json()
            print(f"  turn {turn + 1}", r.status_code, json.dumps(out.get("usageMetadata")),
                  str(out.get("error"))[:200] if "error" in out else "")
            cand = (out.get("candidates") or [{}])[0].get("content") or {"role": "model", "parts": [{"text": "OK"}]}
            contents.append(cand)
        return


if __name__ == "__main__":
    main()
