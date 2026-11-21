"""Anthropic first-party prices and per-call cost.

Source: https://platform.claude.com/docs/en/about-claude/pricing, read 2026-10-29.
Sonnet 5.5 cache reads are 0.05x input. Haiku 5.5 is priced per request by the
request's whole prompt (uncached + cache reads + cache writes): a request over
100,000 prompt tokens pays the higher row for every token in it, output included.
Both arms run with five-minute caching, so writes use the 5m rate.
"""

from dataclasses import dataclass

HAIKU_TIER_THRESHOLD = 100_000


@dataclass(frozen=True)
class Rates:
    input: float
    cache_write_5m: float
    cache_read: float
    output: float


PRICES = {
    "claude-sonnet-5-5": (Rates(2.00, 2.50, 0.10, 10.00), None),
    "claude-haiku-5-5": (Rates(0.10, 0.125, 0.01, 0.50), Rates(0.50, 0.625, 0.05, 2.50)),
    # OpenAI models on Amazon Bedrock, as the LiteLLM proxy prices them (2026-11-19): Bedrock bills
    # cache writes at 1.25x input, and caching is automatic (no marker needed).
    "gpt-6-sol": (Rates(2.20, 2.75, 0.22, 11.00), None),
    "gpt-6-luna": (Rates(0.11, 0.1375, 0.011, 0.55), None),
    # Gemini API standard tier as published on 2026-11-19: implicit caching bills no writes (cached reads
    # at 5% of input), and thinking tokens bill as output.
    "gemini-4-neon": (Rates(3.00, 3.00, 0.15, 15.00), None),
}


@dataclass
class CallUsage:
    """One model request's usage, in the provider's own terms.

    uncached + cache_read + cache_write is the request's whole prompt.
    """

    uncached: int
    cache_read: int
    cache_write: int
    output: int

    @property
    def prompt(self) -> int:
        return self.uncached + self.cache_read + self.cache_write


def call_cost(model: str, u: CallUsage) -> float:
    base, long_prompt = PRICES[model]
    rates = long_prompt if long_prompt and u.prompt > HAIKU_TIER_THRESHOLD else base
    return (u.uncached * rates.input + u.cache_write * rates.cache_write_5m
            + u.cache_read * rates.cache_read + u.output * rates.output) / 1e6


def summarize(model: str, calls: list[CallUsage]) -> dict:
    return {
        "llmCalls": len(calls),
        "uncachedInput": sum(c.uncached for c in calls),
        "cacheRead": sum(c.cache_read for c in calls),
        "cacheWrite": sum(c.cache_write for c in calls),
        "output": sum(c.output for c in calls),
        "promptTotal": sum(c.prompt for c in calls),
        "peakPrompt": max((c.prompt for c in calls), default=0),
        "medianPrompt": sorted(c.prompt for c in calls)[len(calls) // 2] if calls else 0,
        # Models without published rates here (the Baseten cross-model check) are
        # reported in tokens only; a made-up price would be worse than none.
        "costUsd": round(sum(call_cost(model, c) for c in calls), 6) if model in PRICES else None,
    }
