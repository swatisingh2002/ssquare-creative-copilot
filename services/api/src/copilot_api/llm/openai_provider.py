"""OpenAI provider (opt-in). Uses Responses API structured outputs; the result is re-validated by LLMClient."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from .base import LLMProvider, RawCompletion, Usage, wrap_untrusted


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str) -> None:
        from openai import AsyncOpenAI

        self.model = model
        self._client = AsyncOpenAI(api_key=api_key, max_retries=0)

    async def complete_json(self, *, task: str, system: str, payload: dict[str, Any], schema: type[BaseModel],
                            feedback: str | None) -> RawCompletion:
        user = f"<task>{task}</task>\n<input>{wrap_untrusted(payload)}</input>"
        if feedback:
            user += f"\n<validation_feedback>{feedback}</validation_feedback>"
        resp = await self._client.responses.parse(
            model=self.model, instructions=system, input=user, text_format=schema, temperature=0.2,
            max_output_tokens=2000, store=False)
        u = resp.usage
        return RawCompletion(content=resp.output_text,
                             usage=Usage(input_tokens=u.input_tokens if u else 0, output_tokens=u.output_tokens if u else 0))
