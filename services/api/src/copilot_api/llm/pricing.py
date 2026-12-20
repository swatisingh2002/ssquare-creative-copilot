"""USD per 1M tokens (input, output). Source: developers.openai.com/api/docs/pricing, checked 2026-12-17.

Override with care: estimates only, used for budgets and reports, never for billing.
"""

PRICES_PER_M: dict[str, tuple[float, float]] = {
    "mock-deterministic-v1": (0.0, 0.0),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-5.4-mini": (0.75, 4.50),
    "text-embedding-3-small": (0.02, 0.0),
}
# Free real models (local testing only). Groq's free plan has no billing at all, and an Ollama model runs on this
# machine, so both cost $0; the daily token budget still applies. Groq: only models with strict json_schema support
# (console.groq.com/docs/structured-outputs, checked 2026-12-20).
GROQ_FREE_MODELS = frozenset({"openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"})

# The model the mock stands in for, used for "projected cost if run live" in eval reports.
PROJECTION_MODEL = "gpt-4.1-mini"


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = PRICES_PER_M.get(model, (0.0, 0.0))
    return round(input_tokens * pin / 1e6 + output_tokens * pout / 1e6, 6)


def estimate_tokens(text: str) -> int:
    """~4 characters per token. Used by the mock provider and for pre-flight budget checks."""
    return max(1, (len(text) + 3) // 4)
