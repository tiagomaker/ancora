"""Shared request dependencies: database session, authentication, scopes, rate limiting."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ancora.config import get_settings
from ancora.db.models import ApiKey, Collection
from ancora.db.session import get_sessionmaker
from ancora.services.events import get_redis
from ancora.services.security import constant_time_equals, hash_key


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


@dataclass(slots=True)
class Principal:
    key_id: str  # "admin" for the bootstrap key
    name: str
    scopes: frozenset[str]
    collection_ids: frozenset[str] | None  # None = unrestricted

    def has(self, scope: str) -> bool:
        return "admin" in self.scopes or scope in self.scopes

    def can_access(self, collection_id: uuid.UUID) -> bool:
        return self.collection_ids is None or str(collection_id) in self.collection_ids


def _extract_key(authorization: str | None, x_api_key: str | None) -> str | None:
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


async def authenticate(
    request: Request,
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Principal:
    settings = get_settings()
    key = _extract_key(authorization, x_api_key)
    if not key:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Missing API key. Send 'Authorization: Bearer <key>' or 'X-API-Key: <key>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if constant_time_equals(key, settings.admin_api_key.get_secret_value()):
        principal = Principal("admin", "admin", frozenset({"admin"}), None)
    else:
        row = await session.scalar(select(ApiKey).where(ApiKey.key_hash == hash_key(key)))
        if row is None or row.revoked_at is not None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or revoked API key.")
        principal = Principal(
            str(row.id),
            row.name,
            frozenset(row.scopes),
            frozenset(row.collection_ids) if row.collection_ids is not None else None,
        )
        # Cheap, non-blocking "last used" bookkeeping (at most once a minute per key).
        if row.last_used_at is None or (datetime.now(UTC) - row.last_used_at).total_seconds() > 60:
            await session.execute(
                update(ApiKey).where(ApiKey.id == row.id).values(last_used_at=datetime.now(UTC))
            )
            await session.commit()

    await _rate_limit(principal, settings.rate_limit_per_minute)
    request.state.principal = principal
    return principal


async def _rate_limit(principal: Principal, per_minute: int) -> None:
    if per_minute <= 0 or principal.key_id == "admin":
        return
    window = int(time.time() // 60)
    key = f"ancora:ratelimit:{principal.key_id}:{window}"
    redis = get_redis()
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 90)
    if count > per_minute:
        retry = 60 - int(time.time() % 60)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Rate limit exceeded.",
            headers={"Retry-After": str(retry)},
        )


PrincipalDep = Annotated[Principal, Depends(authenticate)]


def require(scope: str):  # type: ignore[no-untyped-def]
    async def checker(principal: PrincipalDep) -> Principal:
        if not principal.has(scope):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This key lacks the '{scope}' scope.")
        return principal

    return Depends(checker)


async def load_collection(
    collection_id: uuid.UUID, session: AsyncSession, principal: Principal
) -> Collection:
    if not principal.can_access(collection_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Collection not found.")
    collection = await session.get(Collection, collection_id)
    if collection is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Collection not found.")
    return collection
