"""End-to-end API tests against real Postgres + Redis, with fake embeddings and the
extractive generator (no network, no models)."""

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
