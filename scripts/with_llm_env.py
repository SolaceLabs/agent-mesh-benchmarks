"""Run a command with the benchmark's LLM credentials in its environment.

  python scripts/with_llm_env.py <env-file> -- <command> [args...]

The env file holds ANTHROPIC_API_KEY for Anthropic's API, or LITELLM_BASE and LITELLM_KEY for an
OpenAI- or Anthropic-compatible proxy such as LiteLLM (optional). The key
is exported as ANTHROPIC_API_KEY and the upstream as BENCH_LLM_UPSTREAM, so it
never appears on a command line, in a script, or in a results file.
"""

import os
import pathlib
import sys


def main() -> None:
    env_file, sep, *cmd = sys.argv[1:]
    if sep != "--" or not cmd:
        raise SystemExit(__doc__)
    for line in pathlib.Path(env_file).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip().strip('"')
    if "LITELLM_KEY" in os.environ:
        os.environ["ANTHROPIC_API_KEY"] = os.environ["LITELLM_KEY"]
    if "LITELLM_BASE" in os.environ:
        os.environ["BENCH_LLM_UPSTREAM"] = os.environ["LITELLM_BASE"].rstrip("/")
    if "GEMINI_API_KEY" in os.environ:
        os.environ["ANTHROPIC_API_KEY"] = os.environ["GEMINI_API_KEY"]
        os.environ["BENCH_LLM_UPSTREAM"] = "https://generativelanguage.googleapis.com"
    if "BASETEN_API_KEY" in os.environ:
        os.environ["ANTHROPIC_API_KEY"] = os.environ["BASETEN_API_KEY"]
        os.environ["BENCH_LLM_UPSTREAM"] = "https://inference.baseten.co"
    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main()
