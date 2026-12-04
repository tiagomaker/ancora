"""Background worker (arq). Run with:  arq ancora.worker.main.WorkerSettings"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, ClassVar

from arq import Retry
from arq.worker import func

from ancora.config import get_settings
from ancora.log import configure_logging, get_logger
from ancora.services import events, queue, webhooks
from ancora.services.embeddings import get_embedder
from ancora.services.ingestion import IngestionError, ingest_document, mark_failed, pending_documents

log = get_logger(__name__)
settings = get_settings()


async def _ingest_within_time_limit(doc_id: uuid.UUID) -> dict[str, object]:
    """The time limit is enforced here rather than left to arq: arq only drops a job that
    times out, which would leave the document "processing" forever."""
    limit = settings.job_timeout_seconds
    try:
        async with asyncio.timeout(limit) as deadline:
            return await ingest_document(doc_id)
    except TimeoutError as exc:
        if not deadline.expired():
            raise
        raise IngestionError(
            f"Processing took longer than {limit / 60:g} minutes and was stopped. Split the file "
            "into smaller ones, or raise ANCORA_JOB_TIMEOUT_SECONDS."
        ) from exc


async def ingest_document_job(ctx: dict[str, Any], document_id: str) -> dict[str, object]:
    doc_id = uuid.UUID(document_id)
    try:
        result = await _ingest_within_time_limit(doc_id)
    except IngestionError as exc:
        doc = await mark_failed(doc_id, str(exc))
        if doc:
            await queue.emit_webhook("document.failed", _doc_payload(doc, error=str(exc)))
        return {"failed": str(exc)}
    except Exception as exc:
        tries = ctx.get("job_try", 1)
        log.exception("ingest.error", document_id=document_id, attempt=tries)
        if tries < settings.job_max_tries:
            raise Retry(defer=10 * tries) from exc  # 10s, 20s, ... backoff
        doc = await mark_failed(doc_id, f"Processing failed after {tries} attempts: {exc}")
        if doc:
            await queue.emit_webhook("document.failed", _doc_payload(doc, error=str(exc)))
        return {"failed": str(exc)}
    if not result.get("skipped"):
        from ancora.db.models import Document
        from ancora.db.session import session_scope

        async with session_scope() as session:
            doc = await session.get(Document, doc_id)
            if doc:
                await queue.emit_webhook("document.ready", _doc_payload(doc))
    return result


def _doc_payload(doc: Any, **extra: object) -> dict[str, object]:
    return {
        "document_id": str(doc.id),
        "collection_id": str(doc.collection_id),
        "filename": doc.filename,
        "status": doc.status.value,
        "chunk_count": doc.chunk_count,
        **extra,
    }


async def deliver_webhook_job(ctx: dict[str, Any], webhook_id: str, body: dict[str, Any]) -> int:
    tries = ctx.get("job_try", 1)
    try:
        return await webhooks.deliver(uuid.UUID(webhook_id), body)
    except webhooks.DeliveryError as exc:
        if tries < 6:
            raise Retry(defer=min(30 * 2 ** (tries - 1), 3600)) from exc  # 30s .. ~16min
        log.error("webhook.gave_up", webhook_id=webhook_id, error=str(exc))
        return 0


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging()
    log.info("worker.start", concurrency=settings.worker_concurrency)
    # Load the embedding model once, before taking jobs.
    get_embedder()
    # Recover documents interrupted by a crash or deploy.
    for doc_id in await pending_documents():
        await queue.enqueue_ingestion(doc_id)


async def shutdown(ctx: dict[str, Any]) -> None:
    await events.close_redis()
    await queue.close_queue()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        func(ingest_document_job, name="ingest_document"),
        func(deliver_webhook_job, name="deliver_webhook"),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = queue.redis_settings()
    queue_name = queue.QUEUE_NAME
    max_jobs = settings.worker_concurrency
    # A backstop only: ingestion stops itself at job_timeout_seconds and marks the document failed.
    job_timeout = settings.job_timeout_seconds + 60
    max_tries = 8  # upper bound; each job decides its own retry policy
    keep_result = 0  # lets a document be re-enqueued under the same job id right away
    health_check_interval = 30
