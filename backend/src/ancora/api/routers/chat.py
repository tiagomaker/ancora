from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse, StreamingResponse

from ancora.api.deps import PrincipalDep, SessionDep, load_collection, require
from ancora.api.schemas import ChatIn, ChatOut, SearchHit, SearchIn, SearchOut, SourceOut
from ancora.log import get_logger
from ancora.services.chat import ChatRequest, ConversationNotFoundError, answer
from ancora.services.events import sse
from ancora.services.retrieval import retrieve

router = APIRouter(prefix="/v1/collections/{collection_id}", tags=["chat"])
log = get_logger(__name__)

CHAT_DESCRIPTION = """
Ask a question; the answer is written only from this collection's documents.

**Streaming (`stream: true`, default)** returns `text/event-stream` with these events:

| event | data |
|---|---|
| `conversation` | `{conversation_id, user_message_id}` |
| `sources` | `{sources: [...], timings_ms}` - passages used to answer |
| `delta` | `{text}` - next piece of the answer |
| `done` | `{message_id, conversation_id, latency_ms, usage}` |
| `error` | `{code, message}` |

**JSON (`stream: false`)** waits for the full answer - simplest for chatbots (WhatsApp, Slack,
helpdesk). Pass `external_id` (e.g. the customer's phone number) to keep conversation memory
without storing Ancora's ids on your side.
"""


def _error_response(conversation_id: str | None) -> JSONResponse:
    return JSONResponse(
        {
            "detail": "Something went wrong answering.",
            "code": "internal",
            "conversation_id": conversation_id,
        },
        status_code=status.HTTP_502_BAD_GATEWAY,
    )


@router.post(
    "/chat",
    response_model=ChatOut,
    dependencies=[require("chat")],
    description=CHAT_DESCRIPTION,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def chat(collection_id: uuid.UUID, body: ChatIn, session: SessionDep, principal: PrincipalDep) -> Any:
    collection = await load_collection(collection_id, session, principal)
    req = ChatRequest(
        message=body.message,
        conversation_id=body.conversation_id,
        external_id=body.external_id,
        channel=body.channel,
        top_k=body.top_k,
    )
    events = answer(session, collection, req)

    # Fail fast (404) on a bad conversation id, before committing to a streaming response.
    try:
        first = await anext(events)
    except ConversationNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.") from None
    except Exception:
        log.exception("chat.failed")
        return _error_response(None)

    if body.stream:

        async def stream() -> AsyncIterator[bytes]:
            yield sse(first.type, first.data)
            try:
                async with aclosing(events):
                    async for event in events:
                        if event.type == "sources" and not body.include_sources:
                            continue
                        yield sse(event.type, event.data)
            except Exception:
                log.exception("chat.stream_failed")
                yield sse("error", {"code": "internal", "message": "Something went wrong answering."})

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    conversation_id = first.data["conversation_id"]
    parts: list[str] = []
    sources: list[dict[str, Any]] = []
    done: dict[str, Any] = {}
    try:
        async with aclosing(events):
            async for event in events:
                if event.type == "delta":
                    parts.append(event.data["text"])
                elif event.type == "sources":
                    sources = event.data["sources"]
                elif event.type == "done":
                    done = event.data
                elif event.type == "error":
                    return JSONResponse(
                        {
                            "detail": event.data.get("message"),
                            "code": event.data.get("code"),
                            "conversation_id": conversation_id,
                        },
                        status_code=status.HTTP_502_BAD_GATEWAY,
                    )
    except Exception:
        # Same shape the streaming path sends as an error event, instead of a bare 500
        # when something outside the generator fails (retrieval, saving, ...).
        log.exception("chat.failed")
        return _error_response(conversation_id)
    return ChatOut(
        answer="".join(parts),
        conversation_id=uuid.UUID(conversation_id),
        message_id=uuid.UUID(done["message_id"]) if done.get("message_id") else None,
        sources=[SourceOut(**s) for s in sources] if body.include_sources else [],
        latency_ms=done.get("latency_ms", 0),
        usage=done.get("usage", {}),
    )


@router.post(
    "/search",
    response_model=SearchOut,
    dependencies=[require("chat")],
    summary="Retrieve passages without generating an answer",
    description="Hybrid (semantic + keyword) search with reranking. Useful when you run your "
    "own LLM or want to show raw matches.",
)
async def search(
    collection_id: uuid.UUID, body: SearchIn, session: SessionDep, principal: PrincipalDep
) -> SearchOut:
    collection = await load_collection(collection_id, session, principal)
    result = await retrieve(
        session, collection.id, body.query, top_k=body.top_k, rerank=body.rerank, min_relevance=0
    )
    return SearchOut(
        hits=[
            SearchHit(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                filename=c.filename,
                content=c.content,
                page_start=c.page_start,
                page_end=c.page_end,
                score=c.score,
            )
            for c in result.chunks
        ],
        timings_ms=result.timings_ms,
    )
