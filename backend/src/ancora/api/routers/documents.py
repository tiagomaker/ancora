from __future__ import annotations

import mimetypes
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ancora.api.deps import PrincipalDep, SessionDep, load_collection, require
from ancora.api.schemas import ChunkOut, DocumentOut, Page, UploadResult
from ancora.config import get_settings
from ancora.db.models import Chunk, Document, DocumentStatus
from ancora.services import events, queue
from ancora.services.storage import FileTooLargeError, get_storage

router = APIRouter(prefix="/v1/collections/{collection_id}/documents", tags=["documents"])


@router.post(
    "",
    response_model=list[UploadResult],
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[require("documents:write")],
    summary="Upload one or more files",
    description="Files are stored and queued for processing right away; this call does not "
    "wait for indexing. Follow progress with GET /v1/events (SSE) or by polling the document.",
)
async def upload_documents(
    collection_id: uuid.UUID,
    session: SessionDep,
    principal: PrincipalDep,
    files: Annotated[list[UploadFile], File(description="PDF, DOCX, TXT, MD, HTML, CSV, JSON")],
) -> list[UploadResult]:
    settings = get_settings()
    await load_collection(collection_id, session, principal)
    storage = get_storage()
    results: list[UploadResult] = []

    # Check every file name, then every size, before creating any document, so a rejected
    # request leaves nothing behind.
    filenames = [Path(upload.filename or "file").name for upload in files]
    for upload, filename in zip(files, filenames, strict=True):
        if (
            len(filename) > Document.filename.type.length
            or len(upload.content_type or "") > Document.content_type.type.length
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"'{filename[:60]}...': a file name can have up to {Document.filename.type.length} "
                f"characters and a content type up to {Document.content_type.type.length}.",
            )
        if Path(filename).suffix.lower() not in settings.supported_extensions:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                f"'{filename}': unsupported type. Allowed: {', '.join(settings.supported_extensions)}",
            )

    stored: list[tuple[str, int, str]] = []
    for upload, filename in zip(files, filenames, strict=True):
        try:
            stored.append(
                await storage.save(
                    upload.file, suffix=Path(filename).suffix.lower(), max_bytes=settings.max_upload_bytes
                )
            )
        except FileTooLargeError:
            for key, _, _ in stored:
                await storage.delete(key)
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                f"'{filename}' is larger than {settings.max_upload_mb} MB.",
            ) from None

    for upload, filename, (key, size, digest) in zip(files, filenames, stored, strict=True):
        same_content = select(Document).where(
            Document.collection_id == collection_id, Document.sha256 == digest
        )
        existing = await session.scalar(same_content)
        if existing is None:
            doc = Document(
                collection_id=collection_id,
                filename=filename,
                content_type=upload.content_type
                or mimetypes.guess_type(filename)[0]
                or "application/octet-stream",
                size_bytes=size,
                sha256=digest,
                storage_key=key,
                status=DocumentStatus.QUEUED,
                stage="queued",
                progress=0,
            )
            session.add(doc)
            try:
                await session.commit()
            except IntegrityError:
                # The same file is being uploaded twice at once and the other request won.
                await session.rollback()
                existing = await session.scalar(same_content)
                if existing is None:
                    await storage.delete(key)
                    raise
        if existing is not None:
            await storage.delete(key)
            results.append(UploadResult(document=DocumentOut.model_validate(existing), duplicate=True))
            continue

        await session.refresh(doc)
        await queue.enqueue_ingestion(doc.id)
        await events.publish(
            "document.created",
            document_id=doc.id,
            collection_id=collection_id,
            status=doc.status.value,
            stage="queued",
            progress=0,
        )
        results.append(UploadResult(document=DocumentOut.model_validate(doc)))
    return results


@router.get("", response_model=Page[DocumentOut], dependencies=[require("read")])
async def list_documents(
    collection_id: uuid.UUID,
    session: SessionDep,
    principal: PrincipalDep,
    status_filter: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(description="Filter by file name")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[DocumentOut]:
    await load_collection(collection_id, session, principal)
    query = select(Document).where(Document.collection_id == collection_id)
    if status_filter:
        query = query.where(Document.status == status_filter)
    if q:
        query = query.where(Document.filename.icontains(q, autoescape=True))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = await session.scalars(query.order_by(Document.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[DocumentOut.model_validate(d) for d in rows], total=total, limit=limit, offset=offset)


async def _get_doc(collection_id: uuid.UUID, document_id: uuid.UUID, session, principal) -> Document:  # type: ignore[no-untyped-def]
    await load_collection(collection_id, session, principal)
    doc = await session.get(Document, document_id)
    if doc is None or doc.collection_id != collection_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    return doc


@router.get("/{document_id}", response_model=DocumentOut, dependencies=[require("read")])
async def get_document(
    collection_id: uuid.UUID, document_id: uuid.UUID, session: SessionDep, principal: PrincipalDep
) -> DocumentOut:
    return DocumentOut.model_validate(await _get_doc(collection_id, document_id, session, principal))


@router.get("/{document_id}/chunks", response_model=Page[ChunkOut], dependencies=[require("read")])
async def list_chunks(
    collection_id: uuid.UUID,
    document_id: uuid.UUID,
    session: SessionDep,
    principal: PrincipalDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ChunkOut]:
    doc = await _get_doc(collection_id, document_id, session, principal)
    rows = await session.scalars(
        select(Chunk).where(Chunk.document_id == doc.id).order_by(Chunk.ordinal).limit(limit).offset(offset)
    )
    return Page(
        items=[ChunkOut.model_validate(c) for c in rows],
        total=doc.chunk_count,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{document_id}/reprocess",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[require("documents:write")],
)
async def reprocess_document(
    collection_id: uuid.UUID, document_id: uuid.UUID, session: SessionDep, principal: PrincipalDep
) -> DocumentOut:
    doc = await _get_doc(collection_id, document_id, session, principal)
    if doc.status == DocumentStatus.PROCESSING:
        # Processing also covers a job waiting for its deferred retry. A queued
        # document may reprocess: that is how it recovers if its job was lost.
        raise HTTPException(status.HTTP_409_CONFLICT, "The document is being processed.")
    doc.status, doc.stage, doc.progress, doc.error = DocumentStatus.QUEUED, "queued", 0, None
    await session.commit()
    await session.refresh(doc)
    await queue.enqueue_ingestion(doc.id)
    await events.publish(
        "document.progress",
        document_id=doc.id,
        collection_id=collection_id,
        status="queued",
        stage="queued",
        progress=0,
    )
    return DocumentOut.model_validate(doc)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[require("documents:write")],
)
async def delete_document(
    collection_id: uuid.UUID, document_id: uuid.UUID, session: SessionDep, principal: PrincipalDep
) -> None:
    doc = await _get_doc(collection_id, document_id, session, principal)
    if doc.status == DocumentStatus.PROCESSING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The document is being processed. Wait for it to finish to delete it."
        )
    key = doc.storage_key
    await session.delete(doc)
    await session.commit()
    await get_storage().delete(key)
    await events.publish("document.deleted", document_id=document_id, collection_id=collection_id)
