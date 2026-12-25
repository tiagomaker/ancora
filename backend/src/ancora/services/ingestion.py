"""Document ingestion pipeline: read -> parse -> chunk -> embed -> index.

Runs inside the worker. Every stage reports progress to the database and to the event
bus, so the UI can show a live progress bar per file.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from ancora.config import get_settings
from ancora.db.models import Chunk, Document, DocumentStatus
from ancora.db.session import session_scope
from ancora.log import get_logger
from ancora.services import events
from ancora.services.chunking import chunk_document
from ancora.services.embeddings import get_embedder
from ancora.services.parsing import parse
from ancora.services.storage import get_storage

log = get_logger(__name__)

# Progress budget per stage (0-100).
P_PARSE_START, P_PARSE_END, P_EMBED_END = 5, 20, 95


class IngestionError(Exception):
    """A failure that retrying won't fix (bad file, unsupported format)."""


async def _report(
    doc: Document,
    *,
    stage: str,
    progress: int,
    status: DocumentStatus | None = None,
    **extra: object,
) -> None:
    async with session_scope() as session:
        row = await session.get(Document, doc.id)
        if row is None:
            raise IngestionError("Document was deleted during processing")
        row.stage = stage
        row.progress = progress
        if status is not None:
            row.status = status
        for key, value in extra.items():
            setattr(row, key, value)
    await events.publish(
        "document.progress",
        document_id=doc.id,
        collection_id=doc.collection_id,
        status=(status or DocumentStatus.PROCESSING).value,
        stage=stage,
        progress=progress,
    )


async def ingest_document(document_id: uuid.UUID) -> dict[str, object]:
    settings = get_settings()
    started = time.perf_counter()

    async with session_scope() as session:
        doc = await session.get(Document, document_id)
        if doc is None:
            log.warning("ingest.missing_document", document_id=str(document_id))
            return {"skipped": True}

    log.info("ingest.start", document_id=str(doc.id), filename=doc.filename)
    await _report(doc, stage="reading", progress=P_PARSE_START, status=DocumentStatus.PROCESSING, error=None)

    data = await get_storage().read(doc.storage_key)
    await _report(doc, stage="extracting text", progress=10)
    try:
        parsed = await asyncio.to_thread(parse, data, doc.filename)
    except Exception as exc:
        raise IngestionError(str(exc)) from exc

    chunks = chunk_document(parsed, settings.chunk_size, settings.chunk_overlap)
    if not chunks:
        raise IngestionError("The document has no indexable text.")
    await _report(
        doc,
        stage="chunking",
        progress=P_PARSE_END,
        page_count=parsed.page_count,
        char_count=len(parsed.text),
    )

    # Re-processing replaces previous chunks.
    async with session_scope() as session:
        await session.execute(delete(Chunk).where(Chunk.document_id == doc.id))

    embedder = get_embedder()
    batch = settings.embedding_batch_size
    total = len(chunks)
    last_reported = -1
    for start in range(0, total, batch):
        part = chunks[start : start + batch]
        vectors = await embedder.embed_passages([c.content for c in part])
        try:
            async with session_scope() as session:
                if await session.get(Document, doc.id) is None:
                    raise IngestionError("Document was deleted during processing")
                session.add_all(
                    Chunk(
                        document_id=doc.id,
                        collection_id=doc.collection_id,
                        ordinal=c.ordinal,
                        content=c.content,
                        page_start=c.page_start,
                        page_end=c.page_end,
                        embedding=vector,
                        meta={},
                    )
                    for c, vector in zip(part, vectors, strict=True)
                )
        except IntegrityError as exc:
            # Deleted between the check above and the insert: the foreign key kept
            # the chunks out, and retrying a gone document would never succeed.
            raise IngestionError("Document was deleted during processing") from exc
        done = min(start + batch, total)
        progress = P_PARSE_END + int((P_EMBED_END - P_PARSE_END) * done / total)
        if progress != last_reported:
            await _report(doc, stage=f"embedding {done}/{total}", progress=progress)
            last_reported = progress

    elapsed = round(time.perf_counter() - started, 2)
    await _report(
        doc,
        stage="ready",
        progress=100,
        status=DocumentStatus.READY,
        chunk_count=total,
        processed_at=datetime.now(UTC),
        meta={
            **(doc.meta or {}),
            **{k: v for k, v in parsed.meta.items() if v is not None},
            "ingest_seconds": elapsed,
        },
    )
    log.info("ingest.done", document_id=str(doc.id), chunks=total, seconds=elapsed)
    return {"chunks": total, "seconds": elapsed}


async def mark_failed(document_id: uuid.UUID, message: str) -> Document | None:
    async with session_scope() as session:
        doc = await session.get(Document, document_id)
        if doc is None:
            return None
        doc.status = DocumentStatus.FAILED
        doc.stage = "failed"
        doc.error = message[:2000]
        # Processing may have stopped half-way (time limit, an embedding error): the part
        # that was indexed must not go on answering for a document shown as failed.
        await session.execute(delete(Chunk).where(Chunk.document_id == doc.id))
        doc.chunk_count = 0
    await events.publish(
        "document.progress",
        document_id=doc.id,
        collection_id=doc.collection_id,
        status=DocumentStatus.FAILED.value,
        stage="failed",
        progress=doc.progress,
        error=doc.error,
    )
    return doc


async def pending_documents() -> list[uuid.UUID]:
    """Documents left queued/processing (e.g. after a crash) - re-enqueued on worker start."""
    async with session_scope() as session:
        rows = await session.scalars(
            select(Document.id).where(Document.status.in_([DocumentStatus.QUEUED, DocumentStatus.PROCESSING]))
        )
        return list(rows)
