"""Provider-neutral LLM client with structured-output validation, retries, timeouts and usage capture."""

from __future__ import annotations

import asyncio
import json
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..observability.tracing import span
from .pricing import cost_usd
from .prompts import get_prompt

T = TypeVar("T", bound=BaseModel)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class RawCompletion:
    content: str  # JSON text
    usage: Usage


@dataclass
class LLMCallRecord:
    node: str
    task: str
    provider: str
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int
    attempts: int
    status: str


@dataclass
class CallContext:
    """Per-workflow context: where usage records go and which node is calling."""

    node: str = "unknown"
    on_record: Callable[[LLMCallRecord], Awaitable[None]] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class StructuredOutputError(Exception):
    def __init__(self, task: str, attempts: int, last_error: str):
        super().__init__(f"{task}: model output failed validation after {attempts} attempts")
        self.task, self.attempts, self.last_error = task, attempts, last_error


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    async def complete_json(self, *, task: str, system: str, payload: dict[str, Any],
                            schema: type[BaseModel], feedback: str | None) -> RawCompletion: ...


def wrap_untrusted(payload: dict[str, Any]) -> str:
    """Serialise the payload, fencing user/retrieved/tool text so the model treats it as data."""
    return json.dumps(payload, ensure_ascii=False, default=str)


class LLMClient:
    def __init__(self, provider: LLMProvider, timeout_s: float = 30.0, max_retries: int = 2):
        self.provider = provider
        self.timeout_s = timeout_s
        self.max_retries = max_retries

    @property
    def model(self) -> str:
        return self.provider.model

    async def structured(self, task: str, schema: type[T], payload: dict[str, Any], ctx: CallContext) -> T:
        prompt = get_prompt(task)
        feedback: str | None = None
        usage = Usage()
        start = time.perf_counter()
        attempts = 0
        status = "failed"
        last_err = ""
        with span(f"llm.{task}", {"llm.provider": self.provider.name, "llm.model": self.provider.model,
                                  "llm.prompt_version": prompt.version, "agent.node": ctx.node}) as sp:
            try:
                for attempts in range(1, self.max_retries + 2):  # noqa: B007 (read in finally)
                    try:
                        raw = await asyncio.wait_for(
                            self.provider.complete_json(task=task, system=prompt.system, payload=payload,
                                                        schema=schema, feedback=feedback),
                            timeout=self.timeout_s)
                    except TimeoutError:
                        last_err = "timeout"
                        feedback = None
                        continue
                    usage.input_tokens += raw.usage.input_tokens
                    usage.output_tokens += raw.usage.output_tokens
                    try:
                        out = schema.model_validate_json(raw.content)
                        status = "succeeded"
                        return out
                    except ValidationError as e:
                        last_err = e.errors(include_url=False, include_input=False).__repr__()[:800]
                        feedback = f"Your previous output was invalid: {last_err}. Return valid JSON only."
                raise StructuredOutputError(task, attempts, last_err)
            finally:
                sp.set_attribute("llm.attempts", attempts)
                sp.set_attribute("llm.input_tokens", usage.input_tokens)
                sp.set_attribute("llm.output_tokens", usage.output_tokens)
                sp.set_attribute("llm.status", status)
                if ctx.on_record:
                    await ctx.on_record(LLMCallRecord(
                        node=ctx.node, task=task, provider=self.provider.name, model=self.provider.model,
                        prompt_version=prompt.version, input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        cost_usd=cost_usd(self.provider.model, usage.input_tokens, usage.output_tokens),
                        latency_ms=int((time.perf_counter() - start) * 1000), attempts=attempts, status=status))
