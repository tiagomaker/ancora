"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from prometheus_client import Counter, Histogram

from ancora import __version__
from ancora.api.routers import admin, chat, collections, conversations, documents, system
from ancora.config import get_settings
from ancora.db.session import get_engine
from ancora.log import configure_logging, get_logger
from ancora.services import events, queue
from ancora.services.embeddings import get_embedder, get_reranker
from ancora.services.llm import get_generator

log = get_logger(__name__)

REQUESTS = Counter("ancora_http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("ancora_http_request_seconds", "HTTP request latency", ["method", "route"])

DESCRIPTION = """
**Ancora** answers questions using only the documents you give it.

1. Create a **collection** (a knowledge base: a product catalog, a policy manual...).
2. **Upload documents**; they are parsed, chunked and embedded in the background.
3. **Chat** with the collection, from the web app or from your own bot through this API.

Authenticate with `Authorization: Bearer <api key>` or `X-API-Key: <api key>`.
"""


async def _warm_models() -> None:
    try:
        await asyncio.to_thread(get_embedder)
        reranker = await asyncio.to_thread(get_reranker)
        await get_embedder().embed_query("warm up")
        if reranker:
            await reranker.score("warm up", ["warm up"])
        log.info("models.ready")
    except Exception:
        log.exception("models.warmup_failed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings = get_settings()
    log.info("api.start", version=__version__, env=settings.env, llm_provider=settings.llm_provider)
    if not get_generator().configured():
        log.warning(
            "llm.not_configured",
            provider=settings.llm_provider,
            hint="Set ANTHROPIC_API_KEY or OPENAI_API_KEY (and ANCORA_LLM_PROVIDER) to get written answers.",
        )
    # Load embedding/reranker models in the background so the first question isn't slow.
    warmup = asyncio.create_task(_warm_models())
    yield
    warmup.cancel()
    await events.close_redis()
    await queue.close_queue()
    await get_engine().dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Ancora API",
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        REQUESTS.labels(request.method, path, response.status_code).inc()
        LATENCY.labels(request.method, path).observe(time.perf_counter() - start)
        response.headers["X-Request-ID"] = request_id
        return response

    for router in (system, collections, documents, chat, conversations, admin):
        app.include_router(router.router)
    return app


app = create_app()
