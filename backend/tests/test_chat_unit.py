"""Chat generation without a database: a client that goes away mid-answer keeps the
partial answer, and the read transaction is closed before generation starts."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from ancora.services import chat as chat_service
from ancora.services.chat import ChatRequest, answer
from ancora.services.llm import GenerationEvent
from ancora.services.retrieval import RetrievalResult, RetrievedChunk


class FakeSession:
    def __init__(self, conversation=None):
        self.added = []
        self.commits = 0
        self.conversation = conversation

    def add(self, row):
        self.added.append(row)

    async def get(self, _model, _id):
        return self.conversation

    async def commit(self):
        await asyncio.sleep(0.05)  # a commit that actually suspends
        self.commits += 1


def _setup(monkeypatch, session):
    conversation = SimpleNamespace(id=uuid.uuid4(), external_id=None, channel="api", updated_at=None)
    collection = SimpleNamespace(id=uuid.uuid4(), settings={}, instructions="")

    async def fake_conversation(_session, _collection, _req):
        return conversation

    async def fake_history(_session, _conversation_id, _turns):
        return []

    chunk = RetrievedChunk(
        chunk_id="c",
        document_id="d",
        filename="f.txt",
        content="passage",
        page_start=1,
        page_end=1,
        score=0.9,
        rrf=0.0,
        semantic_rank=1,
        keyword_rank=None,
    )

    async def fake_retrieve(_session, _collection_id, _query, **_kwargs):
        return RetrievalResult([chunk], {"search": 1})

    class Generator:
        async def stream(self, **_kwargs):
            yield GenerationEvent("delta", text="partial ")
            yield GenerationEvent("delta", text="answer")
            await asyncio.sleep(60)
            yield GenerationEvent("done", data={})

    monkeypatch.setattr(chat_service, "get_or_create_conversation", fake_conversation)
    monkeypatch.setattr(chat_service, "load_history", fake_history)
    monkeypatch.setattr(chat_service, "retrieve", fake_retrieve)
    monkeypatch.setattr(chat_service, "get_generator", lambda _provider: Generator())

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_scope():
        yield session

    session.conversation = conversation
    monkeypatch.setattr(chat_service, "session_scope", fake_scope)
    return collection, conversation


async def test_partial_answer_is_saved_when_client_disconnects(monkeypatch):
    session = FakeSession()
    collection, _conversation = _setup(monkeypatch, session)
    events = answer(session, collection, ChatRequest(message="hi"))
    seen = []
    async for event in events:
        seen.append(event.type)
        if seen.count("delta") == 2:
            break
    commits_before_close = session.commits
    await events.aclose()
    await asyncio.gather(*chat_service._partial_saves, return_exceptions=True)
    assistants = [m for m in session.added if m.role == "assistant"]
    assert len(assistants) == 1
    assert assistants[0].content == "partial answer"
    assert assistants[0].usage["interrupted"] is True
    assert session.commits > commits_before_close


async def test_partial_answer_is_saved_on_cancellation(monkeypatch):
    session = FakeSession()
    collection, _conversation = _setup(monkeypatch, session)

    async def consume():
        async for _event in answer(session, collection, ChatRequest(message="hi")):
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.gather(*chat_service._partial_saves, return_exceptions=True)
    assistants = [m for m in session.added if m.role == "assistant"]
    assert len(assistants) == 1
    assert assistants[0].content == "partial answer"
