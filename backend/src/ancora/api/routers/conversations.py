from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from ancora.api.deps import PrincipalDep, SessionDep, load_collection, require
from ancora.api.schemas import ConversationDetail, ConversationOut, FeedbackIn, MessageOut, Page
from ancora.db.models import Conversation, Message

router = APIRouter(prefix="/v1/collections/{collection_id}/conversations", tags=["conversations"])


@router.get("", response_model=Page[ConversationOut], dependencies=[require("read")])
async def list_conversations(
    collection_id: uuid.UUID,
    session: SessionDep,
    principal: PrincipalDep,
    channel: str | None = None,
    external_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ConversationOut]:
    await load_collection(collection_id, session, principal)
    query = select(Conversation).where(Conversation.collection_id == collection_id)
    if channel:
        query = query.where(Conversation.channel == channel)
    if external_id:
        query = query.where(Conversation.external_id == external_id)
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = await session.scalars(query.order_by(Conversation.updated_at.desc()).limit(limit).offset(offset))
    return Page(
        items=[ConversationOut.model_validate(c) for c in rows], total=total, limit=limit, offset=offset
    )


async def _get(collection_id: uuid.UUID, conversation_id: uuid.UUID, session, principal) -> Conversation:  # type: ignore[no-untyped-def]
    await load_collection(collection_id, session, principal)
    conv = await session.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.collection_id == collection_id)
        .options(selectinload(Conversation.messages))
    )
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    return conv


@router.get("/{conversation_id}", response_model=ConversationDetail, dependencies=[require("read")])
async def get_conversation(
    collection_id: uuid.UUID, conversation_id: uuid.UUID, session: SessionDep, principal: PrincipalDep
) -> ConversationDetail:
    return ConversationDetail.model_validate(await _get(collection_id, conversation_id, session, principal))


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[require("chat")])
async def delete_conversation(
    collection_id: uuid.UUID, conversation_id: uuid.UUID, session: SessionDep, principal: PrincipalDep
) -> None:
    conv = await _get(collection_id, conversation_id, session, principal)
    await session.delete(conv)
    await session.commit()


@router.post(
    "/{conversation_id}/messages/{message_id}/feedback",
    response_model=MessageOut,
    dependencies=[require("chat")],
    summary="Rate an answer (thumbs up/down)",
)
async def message_feedback(
    collection_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: FeedbackIn,
    session: SessionDep,
    principal: PrincipalDep,
) -> MessageOut:
    await load_collection(collection_id, session, principal)
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.collection_id != collection_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found.")
    message = await session.get(Message, message_id)
    if message is None or message.conversation_id != conversation_id or message.role != "assistant":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found.")
    message.feedback = body.value or None
    await session.commit()
    await session.refresh(message)
    return MessageOut.model_validate(message)
