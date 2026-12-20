"""Validated runtime configuration. The process refuses to start with an unsafe config."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://copilot:copilot@localhost:5432/copilot"
    session_secret: SecretStr = SecretStr("dev-only-session-secret-change-me-0000000000")
    session_ttl_hours: int = Field(default=24, ge=1, le=24 * 30)
    cookie_secure: bool = False
    cors_origins: list[str] = ["http://localhost:3000"]

    # Models. "mock" is deterministic and free; "openai" needs OPENAI_API_KEY and explicit opt-in (paid).
    # "ollama" (a model on this machine) and "groq" (Groq's free plan) are free real models for local testing only.
    llm_provider: Literal["mock", "openai", "ollama", "groq"] = "mock"
    embedding_provider: Literal["hash", "openai"] = "hash"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4.1-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 384
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_model: str = "qwen3:8b"
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-20b"
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 2
    llm_max_output_tokens: int = Field(default=2000, ge=256, le=16_000)

    # ssquare studio integration
    ssquare_adapter: Literal["mock", "api"] = "mock"
    ssquare_api_base_url: str | None = None

    # Guardrails, usage and cost limits
    max_message_chars: int = 4000
    max_request_bytes: int = 64_000
    rate_limit_per_minute: int = 30
    workflow_rate_limit_per_hour: int = 30
    daily_token_budget_per_user: int = 200_000
    daily_cost_budget_usd_per_user: float = 0.50
    max_concurrent_workflows_per_user: int = 2
    approval_ttl_minutes: int = 30
    workflow_timeout_s: float = 120.0
    node_timeout_s: float = 45.0
    tool_timeout_s: float = 10.0
    max_quality_revisions: int = 2
    allow_registration: bool = True
    allow_guest_sessions: bool = True
    guest_ttl_hours: int = Field(default=24, ge=1, le=168)
    guests_per_hour_per_ip: int = 10
    registrations_per_hour_per_ip: int = 5
    # Client IP for the per-IP limits above (login, guest, registration). X-Forwarded-For entries written by the
    # caller cannot be trusted, so the API takes the entry appended by its own load balancer: TRUSTED_PROXY_HOPS
    # counts those trusted proxies from the right (0 = use the TCP peer). The web app's proxy sends the browser's
    # IP in X-Copilot-Client-IP, which the API accepts only with the matching PROXY_SHARED_SECRET.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    proxy_shared_secret: SecretStr | None = None

    # Observability
    otel_exporter_otlp_endpoint: str | None = None
    otel_console: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "ssquare-creative-copilot"
    seed_demo_users: bool = True
    demo_user_password: SecretStr = SecretStr("copilot-demo-2026")
    index_on_startup: bool = True

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        if self.llm_provider == "openai" or self.embedding_provider == "openai":
            if not self.openai_api_key or not self.openai_api_key.get_secret_value().strip():
                raise ValueError("LLM_PROVIDER/EMBEDDING_PROVIDER=openai requires OPENAI_API_KEY")
        from .llm.pricing import PRICES_PER_M

        # An unpriced model would count as free, so the daily cost budget would never stop it.
        if self.llm_provider == "openai" and self.openai_model not in PRICES_PER_M:
            raise ValueError(f"OPENAI_MODEL={self.openai_model} has no price in llm/pricing.py; add it first")
        if self.embedding_provider == "openai" and self.openai_embedding_model not in PRICES_PER_M:
            raise ValueError(f"OPENAI_EMBEDDING_MODEL={self.openai_embedding_model} has no price in llm/pricing.py")
        if self.llm_provider == "groq":
            from .llm.pricing import GROQ_FREE_MODELS

            if not self.groq_api_key or not self.groq_api_key.get_secret_value().strip():
                raise ValueError("LLM_PROVIDER=groq requires GROQ_API_KEY (free key from console.groq.com)")
            if self.groq_model not in GROQ_FREE_MODELS:
                raise ValueError(f"GROQ_MODEL={self.groq_model} is not one of the free structured-output models: "
                                 f"{', '.join(sorted(GROQ_FREE_MODELS))}")
        if self.llm_provider in ("ollama", "groq") and self.app_env == "production":
            # Ollama needs a model on the same machine; a Groq key is a developer's personal free key.
            raise ValueError(f"LLM_PROVIDER={self.llm_provider} is for local testing only, not production")
        if self.ssquare_adapter == "api" and not self.ssquare_api_base_url:
            raise ValueError("SSQUARE_ADAPTER=api requires SSQUARE_API_BASE_URL")
        if self.app_env == "production":
            secret = self.session_secret.get_secret_value()
            if len(secret) < 32 or secret.startswith("dev-only"):
                raise ValueError("production requires a random SESSION_SECRET of at least 32 characters")
            if not self.cookie_secure:
                raise ValueError("production requires COOKIE_SECURE=true")
            if any(o == "*" for o in self.cors_origins):
                raise ValueError("production CORS origins must be explicit")
            proxy_secret = self.proxy_shared_secret.get_secret_value() if self.proxy_shared_secret else ""
            if proxy_secret and len(proxy_secret) < 32:
                raise ValueError("PROXY_SHARED_SECRET must be at least 32 characters")
        return self

    @property
    def async_database_url(self) -> str:
        url = self.database_url
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url

    @property
    def psycopg_url(self) -> str:
        return self.async_database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
