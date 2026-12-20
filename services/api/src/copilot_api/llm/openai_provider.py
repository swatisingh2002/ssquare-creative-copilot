"""OpenAI provider (opt-in, paid). Uses Responses API structured outputs; LLMClient re-validates every result.

The same class talks to OpenAI-compatible servers that offer the Responses API with json_schema output: Ollama (a
model on this machine) and Groq (free plan). `free_provider` builds those; they are for local testing only.

The JSON schema sent to the API is derived from the Pydantic model, minus the validation keywords that structured
outputs does not accept (lengths, item counts, ranges, defaults). Those limits are still enforced: LLMClient
validates the reply against the full Pydantic model and retries with the validation errors as feedback.
A schema with an open object (a free-form dict field) cannot run in strict mode, so it is sent with strict=false.
"""

from __future__ import annotations

import asyncio
import copy
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from .base import LLMProvider, RawCompletion, Usage, wrap_untrusted

if TYPE_CHECKING:
    from ..config import Settings

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
# A free plan answers 429 when its per-minute quota is used up. Short waits are absorbed here; a longer one (a daily
# quota) fails the step with a clear message instead of holding the workflow.
MAX_RATE_LIMIT_WAIT_S = 10.0
MAX_RATE_LIMIT_WAITS = 2


class FreeTierLimitError(RuntimeError):
    """The free provider's quota is used up for now; the step can be retried later."""


def _retry_after_s(err: Exception) -> float | None:
    resp = getattr(err, "response", None)
    value = resp.headers.get("retry-after") if resp is not None else None
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None

# Keywords structured outputs may reject. Pydantic re-validation enforces them after the call.
UNSUPPORTED_KEYWORDS = frozenset({
    "minLength", "maxLength", "pattern", "format", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "multipleOf", "minItems", "maxItems", "uniqueItems", "default", "minProperties", "maxProperties",
})


def _strip(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strip(v) for k, v in node.items() if k not in UNSUPPORTED_KEYWORDS}
    if isinstance(node, list):
        return [_strip(v) for v in node]
    return node


def _all_objects_closed(node: Any) -> bool:
    if isinstance(node, dict):
        if (node.get("type") == "object" or "properties" in node) and node.get("additionalProperties") is not False:
            return False
        return all(_all_objects_closed(v) for v in node.values())
    if isinstance(node, list):
        return all(_all_objects_closed(v) for v in node)
    return True


def response_format(schema: type[BaseModel]) -> dict[str, Any]:
    """The `text.format` parameter for one Pydantic model."""
    from openai.lib._pydantic import to_strict_json_schema

    body = _strip(copy.deepcopy(to_strict_json_schema(schema)))
    return {"type": "json_schema", "name": schema.__name__, "schema": body, "strict": _all_objects_closed(body)}


def accepts_temperature(model: str) -> bool:
    """Reasoning models (o-series, gpt-5 family) reject a temperature setting; the gpt-4 family accepts it."""
    return model.startswith(("gpt-4", "gpt-3.5"))


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str, max_output_tokens: int = 2000, *, base_url: str | None = None,
                 name: str = "openai") -> None:
        from openai import AsyncOpenAI

        self.name = name
        self.model = model
        self.max_output_tokens = max_output_tokens
        # Retries and timeouts are owned by LLMClient, so the SDK must not retry on its own.
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url, max_retries=0)
        self._formats: dict[type[BaseModel], dict[str, Any]] = {}

    async def complete_json(self, *, task: str, system: str, payload: dict[str, Any], schema: type[BaseModel],
                            feedback: str | None) -> RawCompletion:
        user = f"<task>{task}</task>\n<input>{wrap_untrusted(payload)}</input>"
        if feedback:
            user += f"\n<validation_feedback>{feedback}</validation_feedback>"
        if schema not in self._formats:
            self._formats[schema] = response_format(schema)
        extra: dict[str, Any] = {"temperature": 0.2} if accepts_temperature(self.model) else {}
        if self.name == "openai":
            extra["store"] = False  # Groq rejects `store`; Ollama keeps nothing anyway
        elif self.name == "ollama":
            # Thinking on a laptop CPU takes minutes per step and spends the output budget before the JSON.
            extra["extra_body"] = {"think": False}
        elif self.name == "groq" and self.model.startswith("openai/gpt-oss"):
            extra["reasoning"] = {"effort": "low"}  # keeps each step inside the free plan's tokens per minute
        resp = await self._create(model=self.model, instructions=system, input=user,
                                  text={"format": self._formats[schema]}, max_output_tokens=self.max_output_tokens,
                                  **extra)
        u = resp.usage
        # A refusal or a reply cut off at max_output_tokens fails validation in LLMClient, which retries and records
        # the attempt; the tokens are still counted against the budget.
        return RawCompletion(content=resp.output_text or "",
                             usage=Usage(input_tokens=u.input_tokens if u else 0, output_tokens=u.output_tokens if u else 0))

    async def _create(self, **kw: Any) -> Any:
        from openai import APIConnectionError, AuthenticationError, NotFoundError, RateLimitError

        for waits in range(MAX_RATE_LIMIT_WAITS + 1):
            try:
                return await self._client.responses.create(**kw)
            except APIConnectionError as e:
                if self.name == "openai":
                    raise
                hint = " Is Ollama running?" if self.name == "ollama" else ""
                raise RuntimeError(f"Could not reach the {self.name} model server.{hint}") from e
            except NotFoundError as e:
                if self.name == "openai":
                    raise
                hint = f" Run: ollama pull {self.model}" if self.name == "ollama" else ""
                raise RuntimeError(f"The {self.name} model {self.model} was not found.{hint}") from e
            except AuthenticationError as e:
                if self.name == "openai":
                    raise
                raise RuntimeError(f"{self.name} rejected the API key. Check GROQ_API_KEY in .env.") from e
            except RateLimitError as e:
                if self.name == "openai":
                    raise
                wait = _retry_after_s(e)
                if wait is None or wait > MAX_RATE_LIMIT_WAIT_S or waits == MAX_RATE_LIMIT_WAITS:
                    after = f" Try again in about {round(wait)} s." if wait is not None else " Try again later."
                    raise FreeTierLimitError(f"The {self.name} free plan limit was reached.{after}") from e
                await asyncio.sleep(wait)
        raise AssertionError("unreachable")


def free_provider(settings: Settings) -> OpenAIProvider:
    """Ollama or Groq through the same Responses API path. $0: nothing here can spend money."""
    if settings.llm_provider == "ollama":
        # Ollama ignores the key, but the client requires one.
        return OpenAIProvider("ollama", settings.ollama_model, settings.llm_max_output_tokens,
                              base_url=settings.ollama_base_url, name="ollama")
    if settings.llm_provider == "groq":
        assert settings.groq_api_key is not None  # Settings refuses groq without a key
        return OpenAIProvider(settings.groq_api_key.get_secret_value(), settings.groq_model,
                              settings.llm_max_output_tokens, base_url=GROQ_BASE_URL, name="groq")
    raise ValueError(f"{settings.llm_provider} is not a free provider")
