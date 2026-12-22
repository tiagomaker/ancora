"""Request and response models for the public API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Collections ---------------------------------------------------------------------------


class CollectionSettings(BaseModel):
    top_k: int | None = Field(
        None, ge=1, le=50, description="Passages handed to the model; null clears the override"
    )
    min_relevance: float | None = Field(
        None, description="Drop passages scoring below this; null clears the override"
    )
    llm_provider: Literal["anthropic", "openai", "extractive", ""] | None = Field(
        None, description="Override the server's default provider; empty string clears the override"
    )
    llm_model: str | None = Field(
        None, max_length=200, description="Override the provider's default model; empty string clears it"
    )


class CollectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    instructions: str = Field("", description="Persona, tone, language or business rules")
    settings: CollectionSettings = CollectionSettings()


class CollectionUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    instructions: str | None = None
    settings: CollectionSettings | None = None


class CollectionStats(BaseModel):
    documents: int = 0
    ready: int = 0
    processing: int = 0
    failed: int = 0
    chunks: int = 0
    size_bytes: int = 0
    conversations: int = 0


class CollectionOut(ORM):
    id: uuid.UUID
    name: str
    description: str
    instructions: str
    settings: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    stats: CollectionStats = CollectionStats()


# --- Documents -----------------------------------------------------------------------------


class DocumentOut(ORM):
    id: uuid.UUID
    collection_id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    status: str
    stage: str
    progress: int
    error: str | None
    page_count: int | None
    chunk_count: int
    char_count: int
    created_at: datetime
    processed_at: datetime | None


class UploadResult(BaseModel):
    document: DocumentOut
    duplicate: bool = Field(False, description="The same file already existed in the collection")


class ChunkOut(ORM):
    id: uuid.UUID
    ordinal: int
    content: str
    page_start: int | None
    page_end: int | None


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


# --- Chat & search -------------------------------------------------------------------------


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    conversation_id: uuid.UUID | None = Field(None, description="Continue an existing conversation")
    external_id: str | None = Field(
        None,
        max_length=200,
        description="Your own conversation key (e.g. a WhatsApp number). Reuses the "
        "conversation with this key, creating it on first use.",
    )
    channel: str = Field("api", max_length=40, description="Free label: web, whatsapp, slack...")
    stream: bool = Field(True, description="Server-Sent Events when true, a JSON body when false")
    top_k: int | None = Field(None, ge=1, le=50)
    include_sources: bool = True


class SourceOut(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    snippet: str
    page_start: int | None
    page_end: int | None
    score: float


class ChatOut(BaseModel):
    answer: str
    conversation_id: uuid.UUID
    message_id: uuid.UUID | None
    sources: list[SourceOut] = []
    latency_ms: int
    usage: dict[str, Any] = {}


class SearchIn(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    top_k: int = Field(8, ge=1, le=50)
    rerank: bool = True


class SearchHit(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    content: str
    page_start: int | None
    page_end: int | None
    score: float


class SearchOut(BaseModel):
    hits: list[SearchHit]
    timings_ms: dict[str, int]


# --- Conversations -------------------------------------------------------------------------


class MessageOut(ORM):
    id: uuid.UUID
    role: str
    content: str
    sources: list[dict[str, Any]]
    usage: dict[str, Any]
    latency_ms: int | None
    feedback: int | None
    created_at: datetime


class ConversationOut(ORM):
    id: uuid.UUID
    collection_id: uuid.UUID
    external_id: str | None
    channel: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class FeedbackIn(BaseModel):
    value: Literal[-1, 0, 1]


# --- API keys & webhooks -------------------------------------------------------------------


class ApiKeyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["read", "chat"])
    collection_ids: list[uuid.UUID] | None = Field(
        None, description="Restrict the key to these collections; omit for all, [] for none"
    )


class ApiKeyOut(ORM):
    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[str]
    collection_ids: list[str] | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(..., description="Shown once. Store it now.")


class WebhookCreate(BaseModel):
    url: HttpUrl
    events: list[str] = Field(..., min_length=1)
    description: str = ""


class WebhookOut(ORM):
    id: uuid.UUID
    url: str
    events: list[str]
    active: bool
    description: str
    created_at: datetime


class WebhookCreated(WebhookOut):
    secret: str = Field(..., description="Signing secret. Shown once.")
