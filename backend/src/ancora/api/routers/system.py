"""Health, readiness, metrics, server info and the live event stream."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from ancora import __version__
from ancora.api.deps import PrincipalDep, SessionDep, require
from ancora.config import get_settings
from ancora.services import events, queue
from ancora.services.llm import providers_status

router = APIRouter(tags=["system"])


@router.get("/healthz", summary="Liveness probe")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", summary="Readiness probe (database and Redis reachable)")
async def readyz(session: SessionDep, response: Response) -> dict[str, object]:
    checks: dict[str, str] = {}
    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # pragma: no cover
        checks["database"] = f"error: {type(exc).__name__}"
    try:
        await events.get_redis().ping()
        checks["redis"] = "ok"
    except Exception as exc:  # pragma: no cover
        checks["redis"] = f"error: {type(exc).__name__}"
    ok = all(v == "ok" for v in checks.values())
    response.status_code = 200 if ok else 503
    return {"status": "ok" if ok else "degraded", "checks": checks}


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/v1/info", dependencies=[require("read")], summary="Server configuration summary")
async def info() -> dict[str, object]:
    s = get_settings()
    stats: dict[str, int] = {}
    with contextlib.suppress(Exception):
        stats = await queue.queue_stats()
    return {
        "version": __version__,
        "llm": {"default_provider": s.llm_provider, "providers": providers_status()},
        "embeddings": {"provider": s.embedding_provider, "model": s.embedding_model, "dim": s.embedding_dim},
        "reranker": s.reranker_model or None,
        "retrieval": {"top_k": s.top_k, "candidates": s.retrieval_candidates, "fts_config": s.fts_config},
        "limits": {"max_upload_mb": s.max_upload_mb, "rate_limit_per_minute": s.rate_limit_per_minute},
        "supported_extensions": list(s.supported_extensions),
        "queue": stats,
    }


@router.get(
    "/v1/events",
    dependencies=[require("read")],
    summary="Live events (Server-Sent Events)",
    description="Streams `document.created`, `document.progress` and `document.deleted` events. "
    "Filter with `collection_id`. A `ping` event is sent every 15 seconds.",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def event_stream(
    request: Request,
    principal: PrincipalDep,
    collection_id: Annotated[str | None, Query()] = None,
) -> StreamingResponse:
    async def generate() -> AsyncIterator[bytes]:
        yield b"retry: 3000\n\n"
        async for event in events.subscribe():
            if await request.is_disconnected():
                break
            if event is None:
                yield events.sse("ping", {})
                continue
            cid = str(event.get("collection_id", ""))
            if collection_id and cid != collection_id:
                continue
            if principal.collection_ids is not None and cid not in principal.collection_ids:
                continue
            yield events.sse(str(event["type"]), event)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
