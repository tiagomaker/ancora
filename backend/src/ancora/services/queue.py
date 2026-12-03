"""Job queue facade (arq on Redis). Keeps the rest of the code independent of the library."""

from __future__ import annotations

import uuid
from typing import Any

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from ancora.config import get_settings

QUEUE_NAME = "ancora:queue"

_pool: ArqRedis | None = None


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


async def get_queue() -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings(), default_queue_name=QUEUE_NAME)
    return _pool


async def close_queue() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None


async def enqueue_ingestion(document_id: uuid.UUID) -> None:
    queue = await get_queue()
    # Deterministic job id: re-enqueueing a document that's already queued is a no-op.
    await queue.enqueue_job("ingest_document", str(document_id), _job_id=f"ingest:{document_id}")


async def emit_webhook(event: str, data: dict[str, Any]) -> None:
    """Fan an event out to every subscribed endpoint, one retryable job each."""
    from ancora.services import webhooks

    hook_ids = await webhooks.subscribers(event)
    if not hook_ids:
        return
    body = webhooks.envelope(event, data)
    queue = await get_queue()
    for hook_id in hook_ids:
        await queue.enqueue_job("deliver_webhook", str(hook_id), body)


async def queue_stats() -> dict[str, int]:
    queue = await get_queue()
    return {"queued": int(await queue.zcard(QUEUE_NAME))}
