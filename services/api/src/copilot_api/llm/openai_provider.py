"""OpenAI provider (opt-in, paid). Uses Responses API structured outputs; LLMClient re-validates every result.

The JSON schema sent to the API is derived from the Pydantic model, minus the validation keywords that structured
outputs does not accept (lengths, item counts, ranges, defaults). Those limits are still enforced: LLMClient
validates the reply against the full Pydantic model and retries with the validation errors as feedback.
A schema with an open object (a free-form dict field) cannot run in strict mode, so it is sent with strict=false.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import BaseModel

from .base import LLMProvider, RawCompletion, Usage, wrap_untrusted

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

    def __init__(self, api_key: str, model: str, max_output_tokens: int = 2000) -> None:
        from openai import AsyncOpenAI

        self.model = model
        self.max_output_tokens = max_output_tokens
        # Retries and timeouts are owned by LLMClient, so the SDK must not retry on its own.
        self._client = AsyncOpenAI(api_key=api_key, max_retries=0)
        self._formats: dict[type[BaseModel], dict[str, Any]] = {}

    async def complete_json(self, *, task: str, system: str, payload: dict[str, Any], schema: type[BaseModel],
                            feedback: str | None) -> RawCompletion:
        user = f"<task>{task}</task>\n<input>{wrap_untrusted(payload)}</input>"
        if feedback:
            user += f"\n<validation_feedback>{feedback}</validation_feedback>"
        if schema not in self._formats:
            self._formats[schema] = response_format(schema)
        extra: dict[str, Any] = {"temperature": 0.2} if accepts_temperature(self.model) else {}
        resp = await self._client.responses.create(
            model=self.model, instructions=system, input=user, text={"format": self._formats[schema]},
            max_output_tokens=self.max_output_tokens, store=False, **extra)
        u = resp.usage
        # A refusal or a reply cut off at max_output_tokens fails validation in LLMClient, which retries and records
        # the attempt; the tokens are still counted against the budget.
        return RawCompletion(content=resp.output_text or "",
                             usage=Usage(input_tokens=u.input_tokens if u else 0, output_tokens=u.output_tokens if u else 0))
