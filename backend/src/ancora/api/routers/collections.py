from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ancora.api.deps import PrincipalDep, SessionDep, load_collection, require
from ancora.api.schemas import CollectionCreate, CollectionOut, CollectionStats, CollectionUpdate
from ancora.db.models import Collection, Conversation, Document, DocumentStatus
from ancora.services.storage import get_storage

router = APIRouter(prefix="/v1/collections", tags=["collections"])


async def _stats(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, CollectionStats]:
    if not ids:
        return {}
    doc_rows = await session.execute(
        select(
            Document.collection_id,
            func.count(),
            func.count().filter(Document.status == DocumentStatus.READY),
            func.count().filter(Document.status.in_([DocumentStatus.QUEUED, DocumentStatus.PROCESSING])),
            func.count().filter(Document.status == DocumentStatus.FAILED),
            func.coalesce(func.sum(Document.chunk_count), 0),
            func.coalesce(func.sum(Document.size_bytes), 0),
        )
        .where(Document.collection_id.in_(ids))
        .group_by(Document.collection_id)
    )
    stats = {cid: CollectionStats() for cid in ids}
    for cid, total, ready, processing, failed, chunks, size in doc_rows:
        stats[cid] = CollectionStats(
            documents=total,
            ready=ready,
            processing=processing,
            failed=failed,
            chunks=chunks,
            size_bytes=size,
        )
    conv_rows = await session.execute(
        select(Conversation.collection_id, func.count())
        .where(Conversation.collection_id.in_(ids))
        .group_by(Conversation.collection_id)
    )
    for cid, count in conv_rows:
        stats[cid].conversations = count
    return stats


def _out(collection: Collection, stats: CollectionStats | None = None) -> CollectionOut:
    out = CollectionOut.model_validate(collection)
    out.stats = stats or CollectionStats()
    return out


@router.get("", response_model=list[CollectionOut], dependencies=[require("read")])
async def list_collections(session: SessionDep, principal: PrincipalDep) -> list[CollectionOut]:
    query = select(Collection).order_by(Collection.updated_at.desc())
    if principal.collection_ids is not None:
        query = query.where(Collection.id.in_([uuid.UUID(c) for c in principal.collection_ids]))
    collections = list(await session.scalars(query))
    stats = await _stats(session, [c.id for c in collections])
    return [_out(c, stats.get(c.id)) for c in collections]


@router.post(
    "",
    response_model=CollectionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[require("collections:write")],
)
async def create_collection(
    body: CollectionCreate, session: SessionDep, principal: PrincipalDep
) -> CollectionOut:
    if principal.collection_ids is not None:
        # A restricted key would create a collection outside its own allowlist, one it
        # then cannot see, and letting it grant itself access would defeat the list.
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This key is restricted to specific collections and cannot create new ones.",
        )
    collection = Collection(
        name=body.name,
        description=body.description,
        instructions=body.instructions,
        settings={k: v for k, v in body.settings.model_dump(exclude_none=True).items() if v != ""},
    )
    session.add(collection)
    await session.commit()
    await session.refresh(collection)
    return _out(collection)


@router.get("/{collection_id}", response_model=CollectionOut, dependencies=[require("read")])
async def get_collection(
    collection_id: uuid.UUID, session: SessionDep, principal: PrincipalDep
) -> CollectionOut:
    collection = await load_collection(collection_id, session, principal)
    stats = await _stats(session, [collection.id])
    return _out(collection, stats[collection.id])


@router.patch("/{collection_id}", response_model=CollectionOut, dependencies=[require("collections:write")])
async def update_collection(
    collection_id: uuid.UUID, body: CollectionUpdate, session: SessionDep, principal: PrincipalDep
) -> CollectionOut:
    collection = await load_collection(collection_id, session, principal)
    if body.name is not None:
        collection.name = body.name
    if body.description is not None:
        collection.description = body.description
    if body.instructions is not None:
        collection.instructions = body.instructions
    if body.settings is not None:
        # Only the fields the caller sent are touched; "" or null clears an override.
        merged = {**collection.settings, **body.settings.model_dump(exclude_unset=True)}
        collection.settings = {k: v for k, v in merged.items() if v not in ("", None)}
    await session.commit()
    await session.refresh(collection)
    stats = await _stats(session, [collection.id])
    return _out(collection, stats[collection.id])


@router.delete(
    "/{collection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[require("collections:write")],
)
async def delete_collection(collection_id: uuid.UUID, session: SessionDep, principal: PrincipalDep) -> None:
    collection = await load_collection(collection_id, session, principal)
    keys = list(
        await session.scalars(select(Document.storage_key).where(Document.collection_id == collection.id))
    )
    await session.delete(collection)
    await session.commit()
    storage = get_storage()
    for key in keys:
        await storage.delete(key)
