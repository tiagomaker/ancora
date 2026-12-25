"""API keys and webhooks (admin scope)."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from ancora.api.deps import SessionDep, require
from ancora.api.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    WebhookCreate,
    WebhookCreated,
    WebhookOut,
)
from ancora.db.models import ApiKey, Webhook
from ancora.services.security import SCOPES, generate_key
from ancora.services.webhooks import EVENTS

router = APIRouter(prefix="/v1", tags=["admin"], dependencies=[require("admin")])


@router.get("/scopes", summary="Available API key scopes")
async def list_scopes() -> dict[str, str]:
    return SCOPES


@router.get("/api-keys", response_model=list[ApiKeyOut])
async def list_keys(session: SessionDep) -> list[ApiKeyOut]:
    rows = await session.scalars(select(ApiKey).order_by(ApiKey.created_at.desc()))
    return [ApiKeyOut.model_validate(k) for k in rows]


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
async def create_key(body: ApiKeyCreate, session: SessionDep) -> ApiKeyCreated:
    unknown = set(body.scopes) - SCOPES.keys()
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown scopes: {sorted(unknown)}")
    key, prefix, key_hash = generate_key()
    row = ApiKey(
        name=body.name,
        prefix=prefix,
        key_hash=key_hash,
        scopes=body.scopes,
        collection_ids=None if body.collection_ids is None else [str(c) for c in body.collection_ids],
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ApiKeyCreated(**ApiKeyOut.model_validate(row).model_dump(), key=key)


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_key(key_id: uuid.UUID, session: SessionDep) -> None:
    row = await session.get(ApiKey, key_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found.")
    if row.revoked_at is None:  # revoking twice keeps the first revocation time
        row.revoked_at = datetime.now(UTC)
        await session.commit()


@router.get("/webhooks/events", summary="Events a webhook can subscribe to")
async def webhook_events() -> dict[str, str]:
    return EVENTS


@router.get("/webhooks", response_model=list[WebhookOut])
async def list_webhooks(session: SessionDep) -> list[WebhookOut]:
    rows = await session.scalars(select(Webhook).order_by(Webhook.created_at.desc()))
    return [WebhookOut.model_validate(w) for w in rows]


@router.post("/webhooks", response_model=WebhookCreated, status_code=status.HTTP_201_CREATED)
async def create_webhook(body: WebhookCreate, session: SessionDep) -> WebhookCreated:
    unknown = set(body.events) - EVENTS.keys()
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown events: {sorted(unknown)}")
    # Checked here, not in the schema: what is stored is the normalized URL, which can be
    # longer than the one sent (accents become %XX).
    url = str(body.url)
    if len(url) > Webhook.url.type.length:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"The webhook URL can have up to {Webhook.url.type.length} characters.",
        )
    secret = "whsec_" + secrets.token_urlsafe(24)
    row = Webhook(url=url, events=body.events, description=body.description, secret=secret)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return WebhookCreated(**WebhookOut.model_validate(row).model_dump(), secret=secret)


@router.delete("/webhooks/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(webhook_id: uuid.UUID, session: SessionDep) -> None:
    row = await session.get(Webhook, webhook_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Webhook not found.")
    await session.delete(row)
    await session.commit()
