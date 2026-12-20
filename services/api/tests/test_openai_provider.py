"""The OpenAI provider, checked offline: no network call and no spend. A fake client records the request."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from copilot_api.llm.openai_provider import OpenAIProvider, _all_objects_closed, response_format
from copilot_api.schemas import creative

SCHEMAS = [creative.CreativeBrief, creative.IntentClassification, creative.DesignPlan, creative.CarouselPlan,
           creative.TemplateExplanations, creative.QualityReviewNotes, creative.ToolPlan, creative.AssistantAnswer]


def keywords(node, found=None):
    found = set() if found is None else found
    if isinstance(node, dict):
        found |= set(node)
        for v in node.values():
            keywords(v, found)
    elif isinstance(node, list):
        for v in node:
            keywords(v, found)
    return found


@pytest.mark.parametrize("schema", SCHEMAS, ids=lambda s: s.__name__)
def test_every_schema_converts_without_rejected_keywords(schema):
    fmt = response_format(schema)
    used = keywords(fmt["schema"])
    assert not used & {"minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum", "default", "pattern"}
    # Strict mode only when every object is closed; otherwise the API would reject the schema.
    assert fmt["strict"] == _all_objects_closed(fmt["schema"])


def test_strict_mode_is_used_where_the_schema_allows_it():
    assert response_format(creative.CreativeBrief)["strict"] is True
    assert response_format(creative.CarouselPlan)["strict"] is True


class FakeResponses:
    def __init__(self, text: str):
        self.text, self.calls = text, []

    async def create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(output_text=self.text, usage=SimpleNamespace(input_tokens=120, output_tokens=30))


async def call(model: str):
    p = OpenAIProvider("sk-test-not-real", model)
    fake = FakeResponses('{"intent": "create", "confidence": 0.9, "reason": "asks for a carousel"}')
    p._client = SimpleNamespace(responses=fake)
    out = await p.complete_json(task="classify_intent", system="sys", payload={"message": "hi"},
                                schema=creative.IntentClassification, feedback="fix it")
    return out, fake.calls[0]


async def test_request_shape_usage_and_no_storage():
    out, kw = await call("gpt-4.1-mini")
    assert out.usage.input_tokens == 120 and out.usage.output_tokens == 30
    assert kw["store"] is False and kw["temperature"] == 0.2 and kw["max_output_tokens"] == 2000
    assert kw["text"]["format"]["name"] == "IntentClassification"
    assert "<validation_feedback>fix it</validation_feedback>" in kw["input"]


async def test_reasoning_models_get_no_temperature():
    _, kw = await call("gpt-5.4-mini")
    assert "temperature" not in kw
