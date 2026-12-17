"""Check the Agent Mesh container a setup script built, with a simulated model and no API key.

  uv run --with aiohttp==3.14.5 python -m scripts.setup_smoke

Starts the container as the cost study does (arms/sam/up.sh), sends one task, and has the simulated
model call execute_python_code. Passes when the Python sandbox's answer reaches the model and the
model's reply reaches the client, so it covers the gateway, the agent, the tool runtime and the proxy path.
"""

import json
import multiprocessing
import os
import pathlib
import subprocess
import sys
import tempfile
import time

import httpx

from arms.sam.client import SamClient
from overhead import mock_anthropic

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOCK_PORT, SAM_PORT = 11950, 12950
BOOT_TIMEOUT_S, TURN_TIMEOUT_S = 180, 180
CODE = "print('sandbox says', 6 * 7)"
EXPECTED = "sandbox says 42"


def serve_mock(results: pathlib.Path) -> None:
    """The overhead study's mock, asking for Python and keeping each request that carries a tool result."""
    mock_anthropic.TOOL_PREFERENCE = ("execute_python_code",)
    mock_anthropic.TOOL_INPUT = {"execute_python_code": {"python_code": CODE}}
    is_tool_result = mock_anthropic._last_is_tool_result

    def record(req: dict) -> bool:
        found = is_tool_result(req)
        if found:
            with results.open("a") as f:
                f.write(json.dumps(req["messages"][-1]) + "\n")
        return found

    mock_anthropic._last_is_tool_result = record
    mock_anthropic.serve("0.0.0.0", MOCK_PORT, None, False)


def portal_env() -> dict[str, str]:
    lines = (ROOT / ".portal.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def wait_until_up(base_url: str, stack: subprocess.Popen) -> None:
    deadline = time.time() + BOOT_TIMEOUT_S
    while time.time() < deadline:
        if stack.poll() is not None:
            raise RuntimeError(f"the container exited with {stack.returncode} while starting")
        try:
            if httpx.get(f"{base_url}/api/v1/version", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise RuntimeError(f"Agent Mesh did not answer within {BOOT_TIMEOUT_S} s")


def ask(client: SamClient) -> dict:
    """Send the task, retrying while the agent has not registered with the gateway yet."""
    deadline = time.time() + BOOT_TIMEOUT_S
    while True:
        try:
            sent = client.send("Run the check.", "", [])
            got = client.follow(sent["taskId"], TURN_TIMEOUT_S)
            if got["tools"] or time.time() > deadline:
                return got
        except (httpx.HTTPError, RuntimeError):
            if time.time() > deadline:
                raise
        time.sleep(3)


def main() -> int:
    (ROOT / ".state").mkdir(exist_ok=True)
    state = pathlib.Path(tempfile.mkdtemp(prefix="smoke-", dir=ROOT / ".state"))
    results, log = state / "tool-results.jsonl", state / "sam.log"
    mock = multiprocessing.Process(target=serve_mock, args=(results,), daemon=True)
    mock.start()
    env = {**os.environ, **portal_env(), "BENCH_STATE_DIR": str(state), "BENCH_MODEL": "claude-sonnet-5-5",
           "ANTHROPIC_API_KEY": "mock", "BENCH_SAM_PORT": str(SAM_PORT),
           "BENCH_ANTHROPIC_BASE_URL": f"http://127.0.0.1:{MOCK_PORT}",
           "BENCH_GATEWAY_LLM_BASE_URL": f"http://127.0.0.1:{MOCK_PORT}"}
    ok = False
    with log.open("w") as out:
        stack = subprocess.Popen(["bash", str(ROOT / "arms/sam/up.sh")], env=env, stdout=out, stderr=out)
        try:
            base_url = f"http://127.0.0.1:{SAM_PORT}"
            wait_until_up(base_url, stack)
            got = ask(SamClient(base_url, "BenchAgent", state / "home/data/platform.db"))
            tool_results = results.read_text() if results.exists() else ""
            ok = EXPECTED in tool_results and "check is complete" in got["text"]
            print(f"tools called: {got['tools']}\nreply: {got['text'][:120]!r}\ntool result: {tool_results[:600]}")
        finally:
            subprocess.run(["docker", "rm", "-f", f"bench-sam-{SAM_PORT}"], capture_output=True)
            stack.wait(timeout=60)
            mock.terminate()
    if not ok:
        print(f"FAILED; the end of {log}:\n" + "\n".join(log.read_text(errors="replace").splitlines()[-60:]))
        return 1
    print(f"OK: {env['SAM_CONTAINER_IMAGE']} ran Python in its sandbox and answered")
    return 0


if __name__ == "__main__":
    sys.exit(main())
