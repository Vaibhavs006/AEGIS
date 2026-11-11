"""FastAPI application."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1 import benchmarks, catalog, projects, runs
from app.config import get_settings
from app.database.base import create_all, get_engine, session_scope
from app.execution.factory import get_executor
from app.logging import configure_logging, configure_tracing
from app.security.ratelimit import RateLimitMiddleware

log = structlog.get_logger(__name__)


def recover_interrupted_runs() -> int:
    """Mark workflows left `running` by a previous process as paused, so they can be resumed."""
    from sqlalchemy import select

    from app.coordination import bus
    from app.database import models as m

    if get_settings().execution_mode != "inline":
        return 0
    with session_scope() as session:
        stale = list(session.scalars(select(m.Workflow).where(m.Workflow.status.in_(["running", "pending"]))))
        for workflow in stale:
            workflow.status = "paused"
            bus.emit(session, workflow.id, "workflow.status", {"status": "paused", "reason": "server restarted"})
        return len(stale)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings = get_settings()
    if settings.database_url.startswith("sqlite"):
        create_all()  # PostgreSQL schemas are managed by Alembic
    recovered = recover_interrupted_runs()
    log.info("aegis.started", provider=settings.llm_provider, executor=settings.executor,
             mode=settings.execution_mode, recovered_runs=recovered)  # fmt: skip
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AEGIS",
        summary="Autonomous multi-agent research and intelligence system",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(RateLimitMiddleware, per_minute=settings.rate_limit_per_minute)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": "http_error", "detail": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"error": "validation_error", "detail": detail}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.error("api.unhandled", path=request.url.path, error=repr(exc), exc_info=exc)
        return JSONResponse({"error": "internal_error", "detail": "unexpected server error"}, status_code=500)

    api = APIRouter(prefix="/api/v1")

    @api.get("/health", tags=["system"])
    def health() -> dict[str, Any]:
        """Liveness and dependency checks."""
        checks: dict[str, Any] = {}
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:
            checks["database"] = f"error: {type(exc).__name__}"
        ok, detail = get_executor().available()
        checks["sandbox"] = "ok" if ok else f"unavailable: {detail}"
        if settings.execution_mode == "celery":
            try:
                import redis

                redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2).ping()
                checks["redis"] = "ok"
            except Exception as exc:
                checks["redis"] = f"error: {type(exc).__name__}"
        healthy = checks["database"] == "ok"
        return {"status": "ok" if healthy else "degraded", "checks": checks, "version": app.version,
                "llm_provider": settings.llm_provider, "executor": settings.executor}  # fmt: skip

    api.include_router(projects.router)
    api.include_router(runs.router)
    api.include_router(catalog.router)
    api.include_router(benchmarks.router)
    app.include_router(api)
    configure_tracing(app)
    return app


app = create_app()
