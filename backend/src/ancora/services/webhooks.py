"""Outgoing webhooks, signed with HMAC-SHA256.

Each event becomes one envelope with a stable id; each subscribed endpoint gets its own
worker job, retried with backoff on failure. Receivers can deduplicate on `id`.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx
from sqlalchemy import select

from ancora.db.models import Webhook
from ancora.db.session import session_scope
from ancora.log import get_logger
from ancora.services.jsonbytes import dumps
from ancora.services.security import sign_payload

log = get_logger(__name__)

EVENTS = {
    "document.ready": "A document finished processing and can be queried",
    "document.failed": "A document could not be processed",
    "message.created": "The assistant answered a question",
}


class DeliveryError(Exception):
    pass


def envelope(event: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "event": event, "created_at": int(time.time()), "data": data}


async def subscribers(event: str) -> list[uuid.UUID]:
    async with session_scope() as session:
        rows = await session.scalars(
            select(Webhook.id).where(Webhook.active.is_(True), Webhook.events.any(event))
        )
        return list(rows)


async def deliver(webhook_id: uuid.UUID, body: dict[str, Any]) -> int:
    async with session_scope() as session:
        hook = await session.get(Webhook, webhook_id)
    if hook is None or not hook.active:
        return 0
    raw = dumps(body)
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Ancora-Webhooks/1.0",
        "X-Ancora-Event": str(body.get("event")),
        "X-Ancora-Delivery": str(body.get("id")),
        "X-Ancora-Timestamp": timestamp,
        "X-Ancora-Signature": sign_payload(hook.secret, raw, timestamp),
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(hook.url, content=raw, headers=headers)
    except httpx.HTTPError as exc:
        raise DeliveryError(f"{type(exc).__name__} delivering to {hook.url}") from exc
    if response.status_code >= 300:
        log.warning("webhook.rejected", webhook_id=str(hook.id), status=response.status_code)
        if response.status_code >= 500 or response.status_code == 429:
            raise DeliveryError(f"endpoint answered {response.status_code}")
    return response.status_code
