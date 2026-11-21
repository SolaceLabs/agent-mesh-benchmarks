"""The LangChain chat model each Python framework arm uses for a benchmark model id.

Claude models get ChatAnthropic, as before. Other models (`gpt-*`) get ChatOpenAI against the same
tap, which forwards to an OpenAI-compatible upstream (the LiteLLM proxy). Either way the model
is the one a user would construct, with no profile or caching changes: Deep Agents applies its
Anthropic cache marks only to ChatAnthropic, and the OpenAI-compatible route caches on its own.
"""

import os

from langchain_anthropic import ChatAnthropic


def is_openai_family(model: str) -> bool:
    return model.startswith("gpt-")


def chat_model(model: str, max_tokens: int):
    key = os.environ.get("ANTHROPIC_API_KEY")
    base = os.environ.get("BENCH_ANTHROPIC_BASE_URL") or None
    if model.startswith("gemini-"):
        from langchain_google_genai import ChatGoogleGenerativeAI

        # The model's own output limit and thinking level (Neon: 65,536 tokens, HIGH), as a user gets them,
        # unless BENCH_THINKING_EFFORT asks for another level (sent as thinkingConfig.thinking_level).
        effort = os.environ.get("BENCH_THINKING_EFFORT")
        return ChatGoogleGenerativeAI(model=model, google_api_key=key, base_url=base, timeout=600, max_retries=4,
                                      **({"reasoning_effort": effort} if effort else {}))
    if is_openai_family(model):
        from langchain_openai import ChatOpenAI

        # Chat Completions, the endpoint Agent Mesh's OpenAI provider calls, so both frameworks take
        # the same route through the proxy (langchain-openai would otherwise pick the Responses API
        # for an unknown model). Not streamed, so the response keeps the provider's whole usage
        # block (cache writes included) for the usage recorder; streaming changes no tokens.
        return ChatOpenAI(model=model, max_completion_tokens=max_tokens, timeout=600, max_retries=4,
                          use_responses_api=False, api_key=key,
                          base_url=f"{base.rstrip('/')}/v1" if base else None)
    # Streaming because the SDK refuses a non-streaming request whose max_tokens could run past
    # ten minutes; max_tokens matches Agent Mesh, which sends the Claude 5 family ceiling (128,000).
    return ChatAnthropic(model=model, max_tokens=max_tokens, timeout=600, max_retries=4, streaming=True,
                         api_key=key, base_url=base)
