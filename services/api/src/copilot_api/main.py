"""FastAPI application factory."""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import func, select, text

from . import __version__
from .agents.runner import WorkflowRunner
from .api import routes_auth, routes_conversations, routes_memory, routes_misc, routes_runs
from .config import Settings, get_settings
from .db.models import TemplateDocument
from .deps import AppDeps, build_deps
from .logging_config import configure_logging
from .observability.tracing import configure_tracing
from .rag.indexer import index_catalogue
from .services.seed import seed_demo_users

log = logging.getLogger("copilot_api")


def create_app(settings: Settings | None = None, deps: AppDeps | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        headers = None
        if settings.langsmith_api_key:
            headers = {"x-api-key": settings.langsmith_api_key.get_secret_value(),
                       "Langsmith-Project": settings.langsmith_project}
        configure_tracing("ssquare-copilot-api", settings.otel_exporter_otlp_endpoint, settings.otel_console,
                          in_memory=settings.app_env == "test", headers=headers)
        d = deps or build_deps(settings)
        # check= tests a connection before lending it out, so the checkpointer survives a serverless database
        # (such as Neon) suspending its compute and closing idle connections.
        pool = AsyncConnectionPool(conninfo=settings.psycopg_url, max_size=10, open=False,
                                   check=AsyncConnectionPool.check_connection, max_idle=300,
                                   kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
        await pool.open()
        checkpointer = AsyncPostgresSaver(pool)
        await checkpointer.setup()
        d.runner = WorkflowRunner(d, checkpointer)
        app.state.deps = d
        if settings.seed_demo_users:
            await seed_demo_users(d)
        if settings.index_on_startup:
            async with d.db.transaction() as s:
                stats = await index_catalogue(s, d.embedder)
            log.info("catalogue indexed", extra={"stats": stats.__dict__})
        from .services.guests import purge_expired_guests

        await purge_expired_guests(d, checkpointer)
        recovered = await d.runner.recover_after_restart()
        if recovered:
            log.warning("marked interrupted runs as failed", extra={"count": recovered})
        yield
        for t in list(d.runner.tasks.values()):
            t.cancel()
        await pool.close()
        await d.db.dispose()

    app = FastAPI(title="ssquare Creative Copilot API", version=__version__, lifespan=lifespan,
                  docs_url="/docs", openapi_url="/openapi.json",
                  description="Agentic creative workflow API: briefs, template RAG, plans, approvals and drafts.")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["content-type", "x-requested-with", "last-event-id", "authorization"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > settings.max_request_bytes:
            return JSONResponse({"error": {"code": "payload_too_large", "message": "Request body is too large."}},
                                status_code=413)
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["referrer-policy"] = "same-origin"
        response.headers["x-frame-options"] = "DENY"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        body = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
        return JSONResponse({"error": body}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        errs = [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse({"error": {"code": "invalid_request", "message": "Request validation failed.",
                                       "details": errs}}, status_code=422)

    @app.get("/health", tags=["health"])
    async def health():
        return {"status": "ok", "version": __version__}

    @app.get("/health/ready", tags=["health"])
    async def ready(request: Request):
        d: AppDeps = request.app.state.deps
        async with d.db.session() as s:
            await s.execute(text("select 1"))
            docs = (await s.execute(select(func.count()).select_from(TemplateDocument).where(
                TemplateDocument.is_active))).scalar_one()
        return {"status": "ready" if docs else "degraded", "database": "ok", "indexed_documents": docs,
                "llm_provider": d.llm.provider.name, "embedding_model": d.embedder.model_id,
                "ssquare_adapter": d.adapter.info().name, "adapter_is_mock": d.adapter.info().is_mock}

    if settings.app_env == "test":
        from .api import routes_testing

        app.include_router(routes_testing.router)
    for r in (routes_auth, routes_conversations, routes_runs, routes_memory, routes_misc):
        app.include_router(r.router)
    return app
