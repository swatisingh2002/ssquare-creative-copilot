from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from .base import LLMProvider, RawCompletion, Usage, wrap_untrusted
from .mock_engine import TASKS
from .pricing import estimate_tokens


class MockLLMProvider(LLMProvider):
    """Deterministic provider. Token counts are estimates (chars/4) so budgets and reports still work."""

    name = "mock"
    model = "mock-deterministic-v1"

    async def complete_json(self, *, task: str, system: str, payload: dict[str, Any], schema: type[BaseModel],
                            feedback: str | None) -> RawCompletion:
        out = json.dumps(TASKS[task](payload), ensure_ascii=False)
        return RawCompletion(content=out, usage=Usage(
            input_tokens=estimate_tokens(system) + estimate_tokens(wrap_untrusted(payload)),
            output_tokens=estimate_tokens(out)))


class FaultyProvider(LLMProvider):
    """Test helper: returns invalid output for the first `failures` calls of each listed task."""

    def __init__(self, inner: LLMProvider, failures: dict[str, int], mode: str = "invalid_json") -> None:
        self.inner, self.failures, self.mode = inner, dict(failures), mode
        self.name, self.model = inner.name, inner.model
        self.calls: dict[str, int] = {}

    async def complete_json(self, **kw: Any) -> RawCompletion:
        task = kw["task"]
        self.calls[task] = self.calls.get(task, 0) + 1
        if self.failures.get(task, 0) > 0:
            self.failures[task] -= 1
            if self.mode == "timeout":
                import asyncio
                await asyncio.sleep(3600)
            bad = "{not json" if self.mode == "invalid_json" else json.dumps({"unexpected": "shape"})
            return RawCompletion(content=bad, usage=Usage(10, 5))
        return await self.inner.complete_json(**kw)
