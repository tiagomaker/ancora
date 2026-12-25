"""Conversational RAG: conversation memory + retrieval + generation + persistence."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ancora.config import get_settings
from ancora.db.models import Collection, Conversation, Message
from ancora.db.session import session_scope
from ancora.log import get_logger
from ancora.services import queue
from ancora.services.llm import PROVIDERS, ChatTurn, Provider, get_generator
from ancora.services.retrieval import retrieve

log = get_logger(__name__)


@dataclass(slots=True)
class ChatRequest:
    message: str
    conversation_id: uuid.UUID | None = None
    external_id: str | None = None
    channel: str = "api"
    top_k: int | None = None


@dataclass(slots=True)
class ChatEvent:
    type: str  # conversation | sources | delta | done | error
    data: dict[str, Any]


class ConversationNotFoundError(Exception):
    pass


async def get_or_create_conversation(
    session: AsyncSession, collection: Collection, req: ChatRequest
) -> Conversation:
    if req.conversation_id:
        conv = await session.get(Conversation, req.conversation_id)
        if conv is None or conv.collection_id != collection.id:
            raise ConversationNotFoundError
        return conv
    # An empty key is no key: stored as it came, the second message without a key would
    # collide with the first one's conversation.
    external_id = req.external_id or None
    by_external_id = select(Conversation).where(
        Conversation.collection_id == collection.id,
        Conversation.external_id == external_id,
    )
    if external_id:
        conv = await session.scalar(by_external_id)
        if conv:
            return conv
    conv = Conversation(
        collection_id=collection.id,
        external_id=external_id,
        channel=req.channel,
        title=req.message.strip().replace("\n", " ")[:80] or "New conversation",
    )
    try:
        async with session.begin_nested():
            session.add(conv)
    except IntegrityError:
        # Two first messages with the same external_id arrived together (a customer sending
        # two WhatsApp messages in a row): the other request created the conversation.
        existing = await session.scalar(by_external_id) if external_id else None
        if existing is None:
            raise
        return existing
    return conv


async def load_history(session: AsyncSession, conversation_id: uuid.UUID, turns: int) -> list[ChatTurn]:
    if turns <= 0:
        return []
    rows = list(
        await session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(turns)
        )
    )
    history = [ChatTurn(m.role, m.content) for m in reversed(rows)]
    while history and history[0].role != "user":  # the API expects a user turn first
        history.pop(0)
    return history


def resolve_model(collection: Collection) -> tuple[Provider, str | None]:
    """The knowledge base's own provider/model when set, otherwise the server default."""
    settings = get_settings()
    provider = collection.settings.get("llm_provider")
    if provider not in PROVIDERS:
        provider = settings.llm_provider
    model = collection.settings.get("llm_model") or None
    return provider, model


def retrieval_query(question: str, history: list[ChatTurn]) -> str:
    """Short follow-ups ("and the blue one?", "how much is it?") carry little meaning on
    their own, so the previous user question is added to the search query."""
    previous = [t.content for t in history if t.role == "user"]
    if previous and len(question.split()) < 8:
        return f"{previous[-1]}\n{question}"
    return question


async def _save_assistant(
    session: AsyncSession,
    conversation: Conversation,
    *,
    content: str,
    sources: list[dict[str, Any]],
    usage: dict[str, Any],
    retrieval_ms: dict[str, int],
    latency_ms: int,
) -> Message:
    assistant = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=content,
        sources=sources,
        usage={**usage, "retrieval_ms": retrieval_ms},
        latency_ms=latency_ms,
    )
    session.add(assistant)
    conversation.updated_at = func.now()  # bump for "recent conversations"
    await session.commit()
    return assistant


# Partial saves running after their request was cancelled; held so they are not
# garbage-collected mid-commit.
_partial_saves: set[asyncio.Task[None]] = set()


async def _save_partial(conversation_id: uuid.UUID, **kwargs: Any) -> None:
    # Its own session: the request's session may be closed by the framework while
    # this commit is still running.
    async with session_scope() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is not None:
            await _save_assistant(session, conversation, **kwargs)


async def answer(session: AsyncSession, collection: Collection, req: ChatRequest) -> AsyncIterator[ChatEvent]:
    settings = get_settings()
    started = time.perf_counter()

    conversation = await get_or_create_conversation(session, collection, req)
    history = await load_history(session, conversation.id, settings.history_turns)

    user_message = Message(conversation_id=conversation.id, role="user", content=req.message)
    session.add(user_message)
    await session.commit()

    yield ChatEvent(
        "conversation",
        {"conversation_id": str(conversation.id), "user_message_id": str(user_message.id)},
    )

    top_k = req.top_k or int(collection.settings.get("top_k") or settings.top_k)
    min_relevance = collection.settings.get("min_relevance")
    result = await retrieve(
        session,
        collection.id,
        retrieval_query(req.message, history),
        top_k=top_k,
        min_relevance=float(min_relevance) if min_relevance is not None else None,
    )
    sources = [c.to_source() for c in result.chunks]
    # End the read transaction so the pooled connection is not held for the whole
    # generation; the session takes a fresh one when the answer is saved.
    await session.commit()
    yield ChatEvent("sources", {"sources": sources, "timings_ms": result.timings_ms})

    text_parts: list[str] = []
    usage: dict[str, Any] = {}
    error: dict[str, Any] | None = None

    try:
        if not result.chunks:
            text_parts.append(settings.no_answer_message)
            yield ChatEvent("delta", {"text": settings.no_answer_message})
            usage = {"model": None, "reason": "no_relevant_content"}
        else:
            provider, model = resolve_model(collection)
            generator = get_generator(provider)
            first_token_at: float | None = None
            async for event in generator.stream(
                question=req.message,
                chunks=result.chunks,
                history=history,
                instructions=collection.instructions,
                model=model,
            ):
                if event.type == "delta":
                    if first_token_at is None:
                        first_token_at = time.perf_counter()
                    text_parts.append(event.text)
                    yield ChatEvent("delta", {"text": event.text})
                elif event.type == "done":
                    usage = event.data
                elif event.type == "error":
                    error = event.data
            if first_token_at is not None:
                usage["ttft_ms"] = int((first_token_at - started) * 1000)

    except BaseException:
        # The client went away mid-answer (disconnect, Stop button, shutdown): keep
        # what was already written instead of losing the whole turn. The save runs as
        # its own task on its own session, because the cancellation that brought us
        # here repeats at every await and the request session may close under us.
        if text_parts:
            save = asyncio.create_task(
                _save_partial(
                    conversation.id,
                    content="".join(text_parts),
                    sources=sources,
                    usage={**usage, "interrupted": True},
                    retrieval_ms=result.timings_ms,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
            )
            _partial_saves.add(save)

            def _done(task: asyncio.Task[None]) -> None:
                _partial_saves.discard(task)
                if not task.cancelled() and task.exception() is not None:
                    log.error("chat.save_partial_failed", error=str(task.exception()))

            save.add_done_callback(_done)
            # The save task carries on even if this await is cancelled again; the
            # original error is re-raised below.
            with suppress(BaseException):
                await asyncio.shield(save)
        raise

    latency_ms = int((time.perf_counter() - started) * 1000)
    content = "".join(text_parts)

    if error and not content:
        yield ChatEvent("error", error)
        return

    assistant = await _save_assistant(
        session,
        conversation,
        content=content,
        sources=sources,
        usage=usage,
        retrieval_ms=result.timings_ms,
        latency_ms=latency_ms,
    )

    done = {
        "message_id": str(assistant.id),
        "conversation_id": str(conversation.id),
        "latency_ms": latency_ms,
        "usage": usage,
    }
    if error:
        done["warning"] = error
    yield ChatEvent("done", done)

    try:
        await queue.emit_webhook(
            "message.created",
            {
                "collection_id": str(collection.id),
                "conversation_id": str(conversation.id),
                "external_id": conversation.external_id,
                "channel": conversation.channel,
                "question": req.message,
                "answer": content,
                "message_id": str(assistant.id),
            },
        )
    except Exception:  # webhooks must never break the chat
        log.exception("webhook.enqueue_failed")
