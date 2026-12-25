"""End-to-end API tests against real Postgres + Redis, with fake embeddings and the
extractive generator (no network, no models)."""

import asyncio
import io
import subprocess
import sys
from pathlib import Path

import asyncpg
import httpx
import pytest
import redis.asyncio as aioredis

from ancora.config import get_settings

settings = get_settings()
ADMIN = {"Authorization": "Bearer test-admin-key"}
BACKEND = Path(__file__).resolve().parents[1]


async def _reachable() -> bool:
    try:
        conn = await asyncpg.connect(
            settings.database_url.replace("+asyncpg", "").rsplit("/", 1)[0] + "/postgres", timeout=2
        )
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = 'ancora_test'")
        if not exists:
            await conn.execute("CREATE DATABASE ancora_test")
        await conn.close()
        r = aioredis.from_url(settings.redis_url)
        await r.ping()
        await r.aclose()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
async def client():
    if not await _reachable():
        pytest.skip("Postgres/Redis not reachable (docker compose up -d postgres redis)")
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True, capture_output=True
    )
    from ancora.api.app import create_app
    from ancora.services import queue
    from ancora.worker.main import ingest_document_job

    # Run the worker's job inline instead of through the queue (no retries).
    async def inline(document_id):
        await ingest_document_job({"job_try": settings.job_max_tries}, str(document_id))

    queue.enqueue_ingestion = inline  # type: ignore[assignment]

    async def no_webhooks(event, data):
        return None

    queue.emit_webhook = no_webhooks  # type: ignore[assignment]

    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


CATALOG = (
    "sku,name,price,description\n"
    "TS-RUN-101,Tênis Vento Leve,349.90,Tênis de corrida com amortecimento em espuma\n"
    "TS-ACE-310,Garrafa Térmica 750 ml,89.90,Mantém gelado por 24 horas\n"
    "TS-VES-201,Camiseta Dry Fit,79.90,Secagem rápida e proteção UV\n"
)


async def _collection(client, name="Catalog") -> str:
    r = await client.post("/v1/collections", json={"name": name}, headers=ADMIN)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _upload(client, cid, content=CATALOG, filename="catalog.csv"):
    files = {"files": (filename, io.BytesIO(content.encode()), "text/csv")}
    return await client.post(f"/v1/collections/{cid}/documents", files=files, headers=ADMIN)


async def test_health(client):
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    r = await client.get("/readyz")
    assert r.json()["checks"] == {"database": "ok", "redis": "ok"}


async def test_auth_required(client):
    assert (await client.get("/v1/collections")).status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert (await client.get("/v1/collections", headers=bad)).status_code == 401


async def test_upload_index_search_and_chat(client):
    cid = await _collection(client)
    r = await _upload(client, cid)
    assert r.status_code == 202, r.text
    doc = r.json()[0]["document"]

    r = await client.get(f"/v1/collections/{cid}/documents/{doc['id']}", headers=ADMIN)
    assert r.json()["status"] == "ready"
    assert r.json()["chunk_count"] >= 1

    # duplicate upload is detected
    r = await _upload(client, cid)
    assert r.json()[0]["duplicate"] is True

    r = await client.post(f"/v1/collections/{cid}/search", json={"query": "garrafa térmica"}, headers=ADMIN)
    hits = r.json()["hits"]
    assert hits and "Garrafa" in hits[0]["content"]

    r = await client.post(
        f"/v1/collections/{cid}/chat",
        json={"message": "quanto custa a garrafa?", "stream": False, "external_id": "+5511999"},
        headers=ADMIN,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Garrafa" in body["answer"]
    conv = body["conversation_id"]

    # same external_id continues the same conversation
    r = await client.post(
        f"/v1/collections/{cid}/chat",
        json={"message": "e a camiseta?", "stream": False, "external_id": "+5511999"},
        headers=ADMIN,
    )
    assert r.json()["conversation_id"] == conv

    r = await client.get(f"/v1/collections/{cid}/conversations/{conv}", headers=ADMIN)
    assert [m["role"] for m in r.json()["messages"]] == ["user", "assistant", "user", "assistant"]

    r = await client.get(f"/v1/collections/{cid}", headers=ADMIN)
    assert r.json()["stats"]["ready"] == 1
    assert r.json()["stats"]["conversations"] == 1


async def test_chat_stream_events(client):
    cid = await _collection(client, "Stream")
    await _upload(client, cid)
    async with client.stream(
        "POST", f"/v1/collections/{cid}/chat", json={"message": "tênis de corrida"}, headers=ADMIN
    ) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        events = [line[7:] async for line in r.aiter_lines() if line.startswith("event: ")]
    assert events[0] == "conversation"
    assert "sources" in events and "delta" in events
    assert events[-1] == "done"


async def test_no_documents_gives_no_answer_message(client):
    cid = await _collection(client, "Empty")
    r = await client.post(
        f"/v1/collections/{cid}/chat", json={"message": "anything?", "stream": False}, headers=ADMIN
    )
    assert r.json()["answer"] == settings.no_answer_message


async def test_scoped_api_key(client):
    cid = await _collection(client, "Scoped")
    other = await _collection(client, "Other")
    r = await client.post(
        "/v1/api-keys",
        json={"name": "bot", "scopes": ["chat", "read"], "collection_ids": [cid]},
        headers=ADMIN,
    )
    key = r.json()["key"]
    h = {"X-API-Key": key}
    listed = [c["id"] for c in (await client.get("/v1/collections", headers=h)).json()]
    assert listed == [cid]
    assert (await client.get(f"/v1/collections/{other}", headers=h)).status_code == 404
    assert (await client.post("/v1/collections", json={"name": "x"}, headers=h)).status_code == 403
    assert (await client.get("/v1/api-keys", headers=h)).status_code == 403

    await client.delete(f"/v1/api-keys/{r.json()['id']}", headers=ADMIN)
    assert (await client.get("/v1/collections", headers=h)).status_code == 401


async def test_key_with_an_empty_collection_list_reaches_none(client):
    cid = await _collection(client, "Private")
    r = await client.post(
        "/v1/api-keys",
        json={"name": "nothing", "scopes": ["read"], "collection_ids": []},
        headers=ADMIN,
    )
    assert r.json()["collection_ids"] == []
    h = {"X-API-Key": r.json()["key"]}
    assert (await client.get("/v1/collections", headers=h)).json() == []
    assert (await client.get(f"/v1/collections/{cid}", headers=h)).status_code == 404


async def test_unsupported_file(client):
    cid = await _collection(client, "Files")
    files = {"files": ("virus.exe", io.BytesIO(b"MZ"), "application/octet-stream")}
    r = await client.post(f"/v1/collections/{cid}/documents", files=files, headers=ADMIN)
    assert r.status_code == 415


async def test_failed_document_is_marked(client):
    cid = await _collection(client, "Broken")
    r = await _upload(client, cid, content="   ", filename="blank.txt")
    doc_id = r.json()[0]["document"]["id"]
    r = await client.get(f"/v1/collections/{cid}/documents/{doc_id}", headers=ADMIN)
    assert r.json()["status"] == "failed"
    assert "No text" in r.json()["error"]


@pytest.mark.parametrize(
    "code", ["TS-RUN-101", "AB-123", "KB-317", "NBR-5410", "349.90", "v2.5.1", "ABC/123", "12345-678"]
)
async def test_keyword_search_matches_codes_the_way_postgres_indexes_them(client, code):
    from sqlalchemy import text

    from ancora.db.session import session_scope
    from ancora.services.retrieval import build_tsquery

    async with session_scope() as session:
        matched = await session.scalar(
            text(
                "SELECT to_tsvector(CAST(:cfg AS regconfig), :passage)"
                " @@ to_tsquery(CAST(:cfg AS regconfig), :tsq)"
            ),
            {
                "cfg": settings.fts_config,
                "passage": f"sku: {code}; name: Item",
                "tsq": build_tsquery(f"quanto custa o {code}?"),
            },
        )
    assert matched is True


async def test_concurrent_first_messages_share_one_conversation(client):
    cid = await _collection(client, "Burst")
    await _upload(client, cid)
    body = {"message": "garrafa", "stream": False, "external_id": "+5511888", "channel": "whatsapp"}
    replies = await asyncio.gather(
        *[client.post(f"/v1/collections/{cid}/chat", json=body, headers=ADMIN) for _ in range(4)]
    )
    assert [r.status_code for r in replies] == [200] * 4
    assert len({r.json()["conversation_id"] for r in replies}) == 1


async def test_concurrent_identical_uploads_are_deduplicated(client):
    cid = await _collection(client, "Twins")
    replies = await asyncio.gather(*[_upload(client, cid) for _ in range(4)])
    assert [r.status_code for r in replies] == [202] * 4
    assert sorted(r.json()[0]["duplicate"] for r in replies) == [False, True, True, True]
    r = await client.get(f"/v1/collections/{cid}/documents", headers=ADMIN)
    assert r.json()["total"] == 1


async def test_rejected_upload_stores_nothing(client):
    cid = await _collection(client, "Mixed")
    files = [
        ("files", ("ok.txt", io.BytesIO(b"this one is fine"), "text/plain")),
        ("files", ("bad.exe", io.BytesIO(b"MZ"), "application/octet-stream")),
    ]
    r = await client.post(f"/v1/collections/{cid}/documents", files=files, headers=ADMIN)
    assert r.status_code == 415
    r = await client.get(f"/v1/collections/{cid}/documents", headers=ADMIN)
    assert r.json()["total"] == 0


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [("a" * 600 + ".txt", "text/plain"), ("ok.txt", "text/plain; x=" + "a" * 300)],
)
async def test_upload_with_a_name_or_type_too_long_is_rejected(client, filename, content_type):
    cid = await _collection(client, "Long names")
    files = [
        ("files", ("fine.txt", io.BytesIO(b"this one is fine"), "text/plain")),
        ("files", (filename, io.BytesIO(b"too long"), content_type)),
    ]
    r = await client.post(f"/v1/collections/{cid}/documents", files=files, headers=ADMIN)
    assert r.status_code == 422
    assert "up to 500 characters" in r.json()["detail"]
    r = await client.get(f"/v1/collections/{cid}/documents", headers=ADMIN)
    assert r.json()["total"] == 0


async def test_upload_with_the_longest_name_allowed(client):
    cid = await _collection(client, "Longest name")
    r = await _upload(client, cid, filename="a" * 496 + ".txt")
    assert r.status_code == 202
    assert len(r.json()[0]["document"]["filename"]) == 500


async def test_webhook_url_too_long_is_rejected(client):
    base = "https://example.com/"
    hook = {"events": ["document.ready"]}
    # "\u00e9" takes 6 characters once the URL is normalized.
    for url in (base + "a" * 1000, base + "\u00e9" * 200):
        r = await client.post("/v1/webhooks", json={"url": url, **hook}, headers=ADMIN)
        assert r.status_code == 422
        assert "up to 1000 characters" in r.json()["detail"]
    r = await client.post("/v1/webhooks", json={"url": base + "a" * 980, **hook}, headers=ADMIN)
    assert r.status_code == 201
    assert len(r.json()["url"]) == 1000


async def test_document_over_the_time_limit_is_marked_failed(client, monkeypatch):
    from ancora.worker import main as worker

    async def never_finishes(document_id):
        await asyncio.sleep(5)

    monkeypatch.setattr(worker, "ingest_document", never_finishes)
    monkeypatch.setattr(worker.settings, "job_timeout_seconds", 0.05)
    cid = await _collection(client, "Slow")
    r = await _upload(client, cid, content="takes forever", filename="slow.txt")
    doc_id = r.json()[0]["document"]["id"]
    r = await client.get(f"/v1/collections/{cid}/documents/{doc_id}", headers=ADMIN)
    assert r.json()["status"] == "failed"
    assert "ANCORA_JOB_TIMEOUT_SECONDS" in r.json()["error"]


async def test_upload_with_a_file_over_the_size_limit_stores_nothing(client, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    cid = await _collection(client, "Heavy")
    files = [
        ("files", ("ok.txt", io.BytesIO(b"this one is fine"), "text/plain")),
        ("files", ("big.txt", io.BytesIO(b"x" * (1024 * 1024 + 1)), "text/plain")),
    ]
    r = await client.post(f"/v1/collections/{cid}/documents", files=files, headers=ADMIN)
    assert r.status_code == 413
    r = await client.get(f"/v1/collections/{cid}/documents", headers=ADMIN)
    assert r.json()["total"] == 0


async def test_document_that_fails_half_way_keeps_no_chunks(client, monkeypatch):
    from ancora.services import ingestion

    real = ingestion.get_embedder()

    class FailsOnTheSecondBatch:
        batches = 0

        async def embed_passages(self, texts):
            self.batches += 1
            if self.batches > 1:
                raise RuntimeError("embedding service is down")
            return await real.embed_passages(texts)

    embedder = FailsOnTheSecondBatch()
    monkeypatch.setattr(ingestion, "get_embedder", lambda: embedder)
    monkeypatch.setattr(settings, "embedding_batch_size", 1)
    cid = await _collection(client, "Halfway")
    manual = "\n\n".join(f"Capítulo {n}. " + "A garrafa térmica mantém gelado. " * 30 for n in range(6))
    r = await _upload(client, cid, content=manual, filename="manual.txt")
    doc_id = r.json()[0]["document"]["id"]

    r = await client.get(f"/v1/collections/{cid}/documents/{doc_id}", headers=ADMIN)
    assert embedder.batches == 2
    assert (r.json()["status"], r.json()["chunk_count"]) == ("failed", 0)
    # The first batch was indexed before the failure: it must not go on answering.
    r = await client.get(f"/v1/collections/{cid}/documents/{doc_id}/chunks", headers=ADMIN)
    assert r.json()["items"] == []
    r = await client.post(f"/v1/collections/{cid}/search", json={"query": "garrafa térmica"}, headers=ADMIN)
    assert r.json()["hits"] == []


async def test_empty_external_id_is_no_key(client):
    cid = await _collection(client, "Keyless")
    await _upload(client, cid)
    body = {"message": "garrafa", "stream": False, "external_id": ""}
    replies = [await client.post(f"/v1/collections/{cid}/chat", json=body, headers=ADMIN) for _ in range(2)]
    assert [r.status_code for r in replies] == [200, 200]
    # Like a message with no key at all, each one starts its own conversation.
    assert len({r.json()["conversation_id"] for r in replies}) == 2


async def test_file_name_filter_is_literal(client):
    cid = await _collection(client, "Names")
    await _upload(client, cid, content="first", filename="price_list.txt")
    await _upload(client, cid, content="second", filename="pricelists.txt")
    base = f"/v1/collections/{cid}/documents"
    r = await client.get(base, params={"q": "price_"}, headers=ADMIN)
    assert [d["filename"] for d in r.json()["items"]] == ["price_list.txt"]
    r = await client.get(base, params={"q": "%"}, headers=ADMIN)
    assert r.json()["total"] == 0


async def test_collection_setting_overrides_can_be_cleared(client):
    cid = await _collection(client, "Tuned")
    url = f"/v1/collections/{cid}"
    r = await client.patch(url, json={"settings": {"top_k": 20, "llm_provider": "openai"}}, headers=ADMIN)
    assert r.json()["settings"] == {"top_k": 20, "llm_provider": "openai"}
    # a partial update leaves the other overrides alone
    r = await client.patch(url, json={"settings": {"llm_model": "gpt-6.2-astra"}}, headers=ADMIN)
    assert r.json()["settings"] == {"top_k": 20, "llm_provider": "openai", "llm_model": "gpt-6.2-astra"}
    # null (numbers) or "" (text) returns a setting to the server default
    r = await client.patch(
        url, json={"settings": {"top_k": None, "llm_provider": "", "llm_model": ""}}, headers=ADMIN
    )
    assert r.json()["settings"] == {}


async def test_feedback_stays_inside_the_collection(client):
    cid = await _collection(client, "Mine")
    other = await _collection(client, "Theirs")
    await _upload(client, other)
    r = await client.post(
        f"/v1/collections/{other}/chat", json={"message": "garrafa", "stream": False}, headers=ADMIN
    )
    path = f"conversations/{r.json()['conversation_id']}/messages/{r.json()['message_id']}/feedback"
    r = await client.post(
        "/v1/api-keys", json={"name": "bot", "scopes": ["chat"], "collection_ids": [cid]}, headers=ADMIN
    )
    scoped = {"X-API-Key": r.json()["key"]}
    r = await client.post(f"/v1/collections/{cid}/{path}", json={"value": -1}, headers=scoped)
    assert r.status_code == 404
    r = await client.post(f"/v1/collections/{other}/{path}", json={"value": 1}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["feedback"] == 1


async def test_revoking_a_key_twice_keeps_the_first_time(client):
    r = await client.post("/v1/api-keys", json={"name": "twice", "scopes": ["read"]}, headers=ADMIN)
    key_id = r.json()["id"]
    assert (await client.delete(f"/v1/api-keys/{key_id}", headers=ADMIN)).status_code == 204
    first = next(k for k in (await client.get("/v1/api-keys", headers=ADMIN)).json() if k["id"] == key_id)
    assert first["revoked_at"] is not None
    assert (await client.delete(f"/v1/api-keys/{key_id}", headers=ADMIN)).status_code == 204
    second = next(k for k in (await client.get("/v1/api-keys", headers=ADMIN)).json() if k["id"] == key_id)
    assert second["revoked_at"] == first["revoked_at"]


async def test_restricted_key_cannot_create_a_collection(client):
    cid = await _collection(client, "Allowed")
    r = await client.post(
        "/v1/api-keys",
        json={"name": "maker", "scopes": ["collections:write", "read"], "collection_ids": [cid]},
        headers=ADMIN,
    )
    scoped = {"X-API-Key": r.json()["key"]}
    r = await client.post("/v1/collections", json={"name": "Invisible"}, headers=scoped)
    assert r.status_code == 403


async def test_processing_document_cannot_reprocess_or_delete(client, monkeypatch):
    from ancora.db.models import Document, DocumentStatus
    from ancora.db.session import session_scope
    from ancora.services import queue

    async def no_enqueue(document_id):
        return None

    monkeypatch.setattr(queue, "enqueue_ingestion", no_enqueue)
    cid = await _collection(client, "Guards")
    r = await _upload(client, cid)
    doc = r.json()[0]["document"]
    assert doc["status"] == "queued"

    import uuid

    async with session_scope() as session:
        row = await session.get(Document, uuid.UUID(doc["id"]))
        row.status = DocumentStatus.PROCESSING
    r = await client.post(f"/v1/collections/{cid}/documents/{doc['id']}/reprocess", headers=ADMIN)
    assert r.status_code == 409
    r = await client.delete(f"/v1/collections/{cid}/documents/{doc['id']}", headers=ADMIN)
    assert r.status_code == 409


async def test_chat_without_stream_reports_errors_as_502(client, monkeypatch):
    from ancora.services import chat as chat_service

    async def broken_retrieve(*args, **kwargs):
        raise RuntimeError("search is down")

    cid = await _collection(client, "Broken")
    await _upload(client, cid)
    monkeypatch.setattr(chat_service, "retrieve", broken_retrieve)
    r = await client.post(
        f"/v1/collections/{cid}/chat", json={"message": "garrafa?", "stream": False}, headers=ADMIN
    )
    assert r.status_code == 502, r.text
    assert r.json()["code"] == "internal"
    assert r.json()["conversation_id"]
