"""
BidKaro — FastAPI Application Entry Point
"""
import re
import time
import uuid
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.log_privacy import configure_logging
from app.api import (
    account,
    admin,
    admin_messages,
    advanced_ai,
    alerts,
    auth,
    blog,
    boq,
    company,
    compliance,
    corrigendum,
    discovery,
    generation,
    instruments,
    market_intel,
    members,
    messages,
    newsletter,
    notifications,
    plans,
    rag,
    team,
    tenders,
    trial,
    verdicts,
    whatsapp,
    workspaces,
)

configure_logging()
logger = structlog.get_logger(__name__)

REFUSED_VALUES = {  # Postgres error -> what the sender is told
    "22021": "The text has a character we can't save. Remove it and try again.",  # NUL in text
    "22P05": "The text has a character we can't save. Remove it and try again.",  # NUL in JSON
    "22001": "This text is too long. Shorten it and try again.",
    "22003": "This number is too large.",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """App startup / shutdown lifecycle."""
    settings = get_settings()
    logger.info(
        "bidkaro_startup",
        env=settings.app_env,
        storage=settings.storage_backend,
        embedding=settings.embedding_provider,
    )
    # The local search model (about 240 MB) is not loaded here: together with the migrations it would nearly fill a 512 MB
    # server at every start. It loads on first use, in a second or two, and is dropped again when idle.

    # Schema: production runs `alembic upgrade head` (a pre-Alembic DB is stamped once, see
    # app/core/migrations.py) and refuses to start if that fails. Dev keeps create_all + schema patches.
    from app.core.database import Base, get_engine
    from app.core.schema_patches import apply_schema_patches, ensure_extensions
    import app.models  # noqa
    engine = get_engine()
    await ensure_extensions(engine)
    if settings.is_production:
        from app.core.migrations import migrate_database
        await migrate_database(engine)
        from app.services import memory
        logger.info("startup_memory", rss_mb=round(memory.release()))
    else:
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                await apply_schema_patches(conn)
            logger.info("db_schema_ready")
        except Exception as e:
            logger.warning("db_schema_init_warning", error=str(e))

    # Durable job queue workers (ingestion, discovery imports). Not used when Celery handles ingestion.
    job_worker = None
    if settings.job_worker_concurrency > 0:
        from app.services.jobs import JobWorker
        job_worker = JobWorker(settings.job_worker_concurrency, settings.job_poll_interval_seconds)
        await job_worker.start()

    yield

    if job_worker is not None:
        await job_worker.stop()

    # Shutdown: close LLM HTTP clients
    from app.services.llm_router import get_llm_router
    await get_llm_router().close()
    logger.info("bidkaro_shutdown")


# Auth rate limit without Redis: per-process counters. Redis is retried at most once a minute (no log spam).
_memory_hits: dict[str, list[float]] = {}
_redis_down_until = 0.0
_last_sweep = 0.0


def _note_redis_down() -> None:
    global _redis_down_until
    if _redis_down_until <= time.monotonic():
        logger.warning("rate_limit_using_memory_counters", reason="redis unreachable")
    _redis_down_until = time.monotonic() + 60


def _memory_hit(key: str, window_seconds: int) -> int:
    now = time.monotonic()
    hits = [t for t in _memory_hits.get(key, []) if now - t < window_seconds]
    hits.append(now)
    _memory_hits.pop(key, None)
    _memory_hits[key] = hits  # re-inserted last: dict order is recency
    global _last_sweep
    if len(_memory_hits) > 5000 and now - _last_sweep > 15:  # bounded, and the sweep is not run on every request
        _last_sweep = now
        for k in [k for k, v in _memory_hits.items() if not v or now - v[-1] >= window_seconds]:
            _memory_hits.pop(k, None)
        while len(_memory_hits) > 5000:  # still full of active keys: evict the least recently used
            _memory_hits.pop(next(iter(_memory_hits)))
    return len(hits)


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="BidKaro API",
        description="AI Tender Analysis & Bid Preparation Platform",
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # ── 1. Request Correlation ID & Security Headers Middleware ──────
    @app.middleware("http")
    async def request_context_and_security_middleware(request: Request, call_next):
        start_time = time.perf_counter()

        # Extract or generate unique correlation Request ID (client value only if it is a safe token)
        client_rid = request.headers.get("x-request-id") or ""
        request_id = client_rid if re.fullmatch(r"[A-Za-z0-9._-]{8,64}", client_rid) else uuid.uuid4().hex
        request.state.request_id = request_id

        # Bind request_id to structlog context
        structlog.contextvars.bind_contextvars(request_id=request_id)

        try:
            response: Response = await call_next(request)
        except Exception as exc:
            # Catch unhandled exceptions and return structured JSON
            duration_ms = (time.perf_counter() - start_time) * 1000
            import traceback
            tb_str = traceback.format_exc()
            logger.error(
                "unhandled_server_exception",
                request_id=request_id,
                path=request.url.path,
                method=request.method,
                error=str(exc),
                traceback=tb_str,
                duration_ms=round(duration_ms, 2),
            )
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": "Internal server error", "request_id": request_id},
                headers={
                    "X-Request-ID": request_id,
                    "X-Process-Time-Ms": f"{duration_ms:.2f}",
                },
            )

        duration_ms = (time.perf_counter() - start_time) * 1000
        if not request.url.path.startswith("/api/health"):
            route = getattr(request.scope.get("route"), "path", request.url.path)
            logger.info("http_request", method=request.method, route=route, status=response.status_code,
                        ms=round(duration_ms))
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{duration_ms:.2f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response

    # ── 2. Sliding-Window Rate Limiter Middleware for Auth Endpoints ──
    @app.middleware("http")
    async def rate_limiting_middleware(request: Request, call_next):
        path = request.url.path

        # Apply rate limits to sensitive auth actions and anonymous public discovery browsing
        is_auth_limit = request.method == "POST" and any(
            path.startswith(prefix) for prefix in [
                "/api/auth/login",
                "/api/auth/register",
                "/api/auth/otp/send",
                "/api/auth/otp/verify",
                "/api/auth/google",
                "/api/auth/anonymous",
            ]
        )
        is_public_discovery_limit = request.method == "GET" and path.startswith("/api/discovery/public/")

        if is_auth_limit or is_public_discovery_limit:
            from app.core.rate_limiter import get_client_ip
            client_ip = get_client_ip(request)

            bucket = "public_discovery" if is_public_discovery_limit else path.replace("/", "_")
            rate_limit_key = f"ratelimit:{client_ip}:{bucket}"
            max_requests = 30 if is_public_discovery_limit else 20
            window_seconds = 60

            try:
                if _redis_down_until > time.monotonic():
                    raise ConnectionError("redis recently unreachable")
                r = aioredis.from_url(settings.redis_url, decode_responses=True)
                current = await r.incr(rate_limit_key)
                if current == 1:
                    await r.expire(rate_limit_key, window_seconds)
                await r.aclose()

                if current > max_requests:
                    request_id = getattr(request.state, "request_id", uuid.uuid4().hex)
                    logger.warning(
                        "rate_limit_exceeded",
                        ip=client_ip,
                        path=path,
                        current=current,
                        max=max_requests,
                    )
                    return JSONResponse(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        content={
                            "error": "RateLimitExceeded",
                            "message": f"Too many requests. Maximum {max_requests} attempts per minute.",
                            "request_id": request_id,
                        },
                        headers={
                            "Retry-After": str(window_seconds),
                            "X-RateLimit-Limit": str(max_requests),
                            "X-RateLimit-Remaining": "0",
                        },
                    )
            except Exception:
                # No Redis (none is configured on the free host): count in this process instead of not limiting at all.
                _note_redis_down()
                current = _memory_hit(rate_limit_key, window_seconds)
                if current > max_requests:
                    return JSONResponse(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        content={"error": "RateLimitExceeded",
                                 "message": f"Too many requests. Maximum {max_requests} attempts per minute.",
                                 "request_id": getattr(request.state, "request_id", uuid.uuid4().hex)},
                        headers={"Retry-After": str(window_seconds)},
                    )

        return await call_next(request)

    # ── 3. CORS ───────────────────────────────────────────────────────
    origins = settings.cors_origins_list
    # Always allowed besides CORS_ORIGINS; previews go by cors_origin_regex.
    for default_origin in [
        "https://bidbharo.vercel.app",
        "https://bidkaro.vercel.app",
        "https://bidkaro-jade.vercel.app",
        "http://localhost:5173",
        "http://localhost:3000",
    ]:
        if default_origin not in origins:
            origins.append(default_origin)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Renewed-Token", "X-Boq-File"],
    )


    @app.exception_handler(DBAPIError)
    async def refused_by_database(request: Request, exc: DBAPIError):
        """Text the database cannot hold is the sender's to correct, whichever field it came in. Anything else stays a 500."""
        message = REFUSED_VALUES.get(getattr(exc.orig, "sqlstate", None) or "")
        if message is None:
            raise exc
        logger.info("value_refused_by_database", path=request.url.path, sqlstate=exc.orig.sqlstate)
        return JSONResponse(status_code=422, content={"detail": {"code": "value_refused", "message": message}})

    # ── Routers ─────────────────────────────────────────────────────
    app.include_router(auth.router)
    app.include_router(trial.router)
    app.include_router(tenders.router)
    app.include_router(rag.router)
    app.include_router(compliance.router)
    app.include_router(boq.router)
    app.include_router(corrigendum.router)
    app.include_router(company.router)
    app.include_router(generation.router)
    app.include_router(advanced_ai.router)
    app.include_router(plans.router)
    app.include_router(admin.router)
    app.include_router(blog.router)
    app.include_router(newsletter.router)
    app.include_router(discovery.router)
    app.include_router(alerts.router)
    app.include_router(instruments.router)
    app.include_router(notifications.router)
    app.include_router(whatsapp.router)
    app.include_router(messages.router)
    app.include_router(admin_messages.router)
    app.include_router(market_intel.router)
    app.include_router(team.router)
    app.include_router(members.router)
    app.include_router(verdicts.router)
    app.include_router(workspaces.router)
    app.include_router(account.router)

    # No public /storage mount: uploads and generated bids are tenant data. Generated DOCX files are
    # served by the authenticated GET /api/generation/{tender_id}/download/{doc_id}.

    # ── Health check ────────────────────────────────────────────────
    @app.get("/api/health", tags=["health"])
    async def health():
        return {"status": "ok", "service": "BidKaro API", "version": "1.0.0"}

    @app.get("/api/health/ready", tags=["health"])
    async def ready():
        """Database, file storage and job queue. 503 when any of them cannot do its work."""
        from app.services.readiness import check_readiness
        ok, checks = await check_readiness()
        return JSONResponse(status_code=200 if ok else 503, content={"status": "ok" if ok else "unavailable", "checks": checks})

    return app


app = create_app()
