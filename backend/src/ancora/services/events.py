"""Real-time events over Redis pub/sub (worker -> API -> browsers via SSE)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import orjson
import redis.asyncio as aioredis

from ancora.config import get_settings

CHANNEL = "ancora:events"

_redis: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(get_settings().redis_url, decode_responses=False)
    return _redis


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None


async def publish(event_type: str, **payload: Any) -> None:
    message = orjson.dumps({"type": event_type, **payload}, default=str)
    await get_redis().publish(CHANNEL, message)


async def subscribe(heartbeat_seconds: float = 15.0) -> AsyncIterator[dict[str, Any] | None]:
    """Yield events as they arrive; yields None as a heartbeat when idle."""
    pubsub = get_redis().pubsub()
    await pubsub.subscribe(CHANNEL)
    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=heartbeat_seconds)
            if message is None:
                yield None
                continue
            try:
                yield orjson.loads(message["data"])
            except orjson.JSONDecodeError:
                continue
    finally:
        await asyncio.shield(pubsub.aclose())


def sse(event: str, data: Any) -> bytes:
    """Format one Server-Sent Event."""
    return b"event: " + event.encode() + b"\ndata: " + orjson.dumps(data, default=str) + b"\n\n"
