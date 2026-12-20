"""Free real-model providers (Ollama, Groq), checked offline: no network call, no key used, no spend."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import httpx
import pytest
from copilot_api.config import Settings
from copilot_api.deps import build_deps
from copilot_api.llm.mock_provider import TASKS
from copilot_api.llm.openai_provider import GROQ_BASE_URL, FreeTierLimitError, OpenAIProvider, free_provider
from copilot_api.llm.pricing import GROQ_FREE_MODELS, cost_usd
from copilot_api.schemas import creative
from openai import APIConnectionError, AsyncOpenAI, AuthenticationError, NotFoundError, RateLimitError

from .conftest import GOA, decide, login, make_client, make_settings, new_conversation, pending_approval, send, wait_run

REPLY = '{"intent": "create", "confidence": 0.9, "reason": "asks for a carousel"}'
REQ = httpx.Request("POST", "http://model.test/v1/responses")


def settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def http_error(cls, status: int, headers: dict[str, str] | None = None):
    return cls("error", response=httpx.Response(status, headers=headers or {}, request=REQ), body=None)


class FakeResponses:
    """Raises the queued errors in order, then answers."""

    def __init__(self, *errors: Exception):
        self.errors, self.calls = list(errors), []

    async def create(self, **kw):
        self.calls.append(kw)
        if self.errors:
            raise self.errors.pop(0)
        return SimpleNamespace(output_text=REPLY, usage=SimpleNamespace(input_tokens=100, output_tokens=20))


async def ask(p: OpenAIProvider, *errors: Exception):
    fake = FakeResponses(*errors)
    p._client = SimpleNamespace(responses=fake)
    out = await p.complete_json(task="classify_intent", system="sys", payload={"message": "hi"},
                                schema=creative.IntentClassification, feedback=None)
    return out, fake.calls


def test_mock_stays_the_default():
    assert settings().llm_provider == "mock"


def test_test_suite_stays_on_the_mock_when_env_selects_a_real_model(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    assert Settings().llm_provider == "groq"  # what the API would pick up from the environment
    assert make_settings().llm_provider == "mock"


def test_groq_needs_a_key_and_a_free_structured_output_model():
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        settings(llm_provider="groq")
    with pytest.raises(ValueError, match="not one of the free"):
        settings(llm_provider="groq", groq_api_key="gsk_test", groq_model="llama-3.3-70b-versatile")
    assert settings(llm_provider="groq", groq_api_key="gsk_test").groq_model in GROQ_FREE_MODELS


@pytest.mark.parametrize("provider", ["ollama", "groq"])
def test_free_providers_are_refused_in_production(provider):
    with pytest.raises(ValueError, match="local testing only"):
        settings(llm_provider=provider, groq_api_key="gsk_test", app_env="production",
                 session_secret="x" * 40, cookie_secure=True)


def test_free_models_cost_nothing():
    for model in [*GROQ_FREE_MODELS, "qwen3:8b"]:
        assert cost_usd(model, 100_000, 100_000) == 0.0


@pytest.mark.parametrize(("provider", "base_url", "model"), [
    ("ollama", "http://127.0.0.1:11434/v1/", "qwen3:8b"),
    ("groq", GROQ_BASE_URL + "/", "openai/gpt-oss-20b"),
])
def test_build_deps_wires_the_free_provider(provider, base_url, model):
    d = build_deps(settings(llm_provider=provider, groq_api_key="gsk_test", llm_max_output_tokens=4000))
    p = d.llm.provider
    assert (p.name, p.model, p.max_output_tokens, str(p._client.base_url)) == (provider, model, 4000, base_url)


@pytest.mark.parametrize("provider", ["ollama", "groq"])
async def test_request_shape_for_free_providers(provider):
    p = free_provider(settings(llm_provider=provider, groq_api_key="gsk_test"))
    out, calls = await ask(p)
    assert out.content == REPLY and out.usage.input_tokens == 100
    kw = calls[0]
    assert kw["text"]["format"]["type"] == "json_schema"
    assert "store" not in kw  # Groq rejects it
    if provider == "ollama":
        assert kw["extra_body"] == {"think": False} and "reasoning" not in kw
    else:
        assert kw["reasoning"] == {"effort": "low"} and "extra_body" not in kw


async def test_groq_qwen_gets_no_reasoning_setting():
    p = free_provider(settings(llm_provider="groq", groq_api_key="gsk_test", groq_model="qwen/qwen3.8-27b"))
    _, calls = await ask(p)
    assert "reasoning" not in calls[0]


async def test_openai_still_sends_store_false():
    _, calls = await ask(OpenAIProvider("sk-test-not-real", "gpt-4.1-mini"))
    assert calls[0]["store"] is False


async def test_short_rate_limit_waits_are_absorbed():
    p = free_provider(settings(llm_provider="groq", groq_api_key="gsk_test"))
    out, calls = await ask(p, http_error(RateLimitError, 429, {"retry-after": "0.01"}),
                           http_error(RateLimitError, 429, {"retry-after": "0.01"}))
    assert out.content == REPLY and len(calls) == 3


@pytest.mark.parametrize("headers", [{"retry-after": "3600"}, {}, {"retry-after": "soon"}])
async def test_long_or_unknown_rate_limit_fails_the_step_clearly(headers):
    p = free_provider(settings(llm_provider="groq", groq_api_key="gsk_test"))
    with pytest.raises(FreeTierLimitError, match="groq free plan limit was reached") as err:
        await ask(p, http_error(RateLimitError, 429, headers))
    assert isinstance(err.value, RuntimeError)  # shown to the user as is, and the run can be retried


async def test_rate_limit_waits_are_bounded():
    p = free_provider(settings(llm_provider="groq", groq_api_key="gsk_test"))
    errors = [http_error(RateLimitError, 429, {"retry-after": "0.01"}) for _ in range(3)]
    with pytest.raises(FreeTierLimitError):
        await ask(p, *errors)


async def test_openai_rate_limit_is_not_retried_here():
    with pytest.raises(RateLimitError):
        await ask(OpenAIProvider("sk-test-not-real", "gpt-4.1-mini"), http_error(RateLimitError, 429, {"retry-after": "0.01"}))


async def test_ollama_down_or_model_missing_gives_a_clear_message():
    p = free_provider(settings(llm_provider="ollama"))
    with pytest.raises(RuntimeError, match="Is Ollama running"):
        await ask(p, APIConnectionError(request=REQ))
    with pytest.raises(RuntimeError, match="ollama pull qwen3:8b"):
        await ask(p, http_error(NotFoundError, 404))


async def test_groq_bad_key_gives_a_clear_message_without_the_key():
    p = free_provider(settings(llm_provider="groq", groq_api_key="gsk_secret_value"))
    with pytest.raises(RuntimeError, match="rejected the API key") as err:
        await ask(p, http_error(AuthenticationError, 401))
    assert "gsk_secret_value" not in str(err.value)


class ResponsesServer:
    """A stand-in for the model server's /v1/responses endpoint that answers like the mock model would."""

    def __init__(self):
        self.requests: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append({"path": request.url.path, "body": body})
        m = re.match(r"<task>(.+?)</task>\n<input>(.*?)</input>", body["input"], re.S)
        assert m, body["input"][:200]
        out = json.dumps(TASKS[m.group(1)](json.loads(m.group(2))), ensure_ascii=False)
        return httpx.Response(200, json={
            "id": "resp_test", "object": "response", "created_at": 0, "model": body["model"], "status": "completed",
            "output": [{"type": "message", "id": "msg_test", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": out, "annotations": []}]}],
            "usage": {"input_tokens": 50, "output_tokens": 40, "total_tokens": 90,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}},
            "parallel_tool_calls": False, "tool_choice": "auto", "tools": [],
        })


async def test_goa_carousel_end_to_end_over_the_ollama_http_path():
    s = make_settings(llm_provider="ollama")
    p = free_provider(s)
    server = ResponsesServer()
    p._client = AsyncOpenAI(api_key="ollama", base_url=s.ollama_base_url, max_retries=0,
                            http_client=httpx.AsyncClient(transport=httpx.MockTransport(server)))
    async with make_client(s, provider=p) as c:
        await login(c)
        run = await send(c, await new_conversation(c), GOA)
        assert run["status"] == "awaiting_approval", run
        assert (await decide(c, await pending_approval(c), "approve")).status_code == 200
        assert (await wait_run(c, run["id"]))["status"] == "completed"
        [project] = (await c.get("/api/v1/projects")).json()["projects"]
        assert project["page_count"] == 7
        assert (await c.get("/health/ready")).json()["llm_provider"] == "ollama"
    assert server.requests, "the workflow never reached the model server"
    for r in server.requests:
        assert r["path"] == "/v1/responses"
        assert r["body"]["model"] == "qwen3:8b" and r["body"]["think"] is False and "store" not in r["body"]
        assert r["body"]["text"]["format"]["type"] == "json_schema"
