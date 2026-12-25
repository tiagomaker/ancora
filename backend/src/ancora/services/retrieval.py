"""Hybrid retrieval: vector similarity + full-text search, fused with Reciprocal Rank Fusion,
then optionally reranked by a cross-encoder.

Why hybrid: embeddings understand meaning ("running shoes" ~ "sneakers for jogging"),
keyword search nails exact tokens embeddings blur (SKUs, model codes, names, prices).
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import asdict, dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ancora.config import get_settings
from ancora.services.embeddings import get_embedder, get_reranker

RRF_K = 60

_HYBRID_SQL = text(
    """
    WITH semantic AS (
        SELECT id, row_number() OVER (ORDER BY similarity DESC) AS rank, similarity
        FROM (
            SELECT id, 1 - (embedding <=> CAST(:qvec AS vector)) AS similarity
            FROM chunks
            WHERE collection_id = :cid
            ORDER BY embedding <=> CAST(:qvec AS vector)
            LIMIT :k
        ) s
    ),
    keyword AS (
        SELECT id, row_number() OVER (ORDER BY kscore DESC) AS rank
        FROM (
            SELECT id, ts_rank_cd(tsv, to_tsquery(CAST(:cfg AS regconfig), :tsq)) AS kscore
            FROM chunks
            WHERE collection_id = :cid AND :tsq <> '' AND tsv @@ to_tsquery(CAST(:cfg AS regconfig), :tsq)
            ORDER BY kscore DESC
            LIMIT :k
        ) k
    ),
    fused AS (
        SELECT COALESCE(s.id, k.id) AS id,
               COALESCE(1.0 / (:rrf + s.rank), 0) + COALESCE(1.0 / (:rrf + k.rank), 0) AS rrf,
               s.similarity,
               s.rank AS semantic_rank,
               k.rank AS keyword_rank
        FROM semantic s FULL OUTER JOIN keyword k ON s.id = k.id
    )
    SELECT f.id, f.rrf, f.similarity, f.semantic_rank, f.keyword_rank,
           c.content, c.page_start, c.page_end, c.document_id, d.filename
    FROM fused f
    JOIN chunks c ON c.id = f.id
    JOIN documents d ON d.id = c.document_id
    ORDER BY f.rrf DESC
    LIMIT :k
    """
)

_TOKEN = re.compile(r"\w+(?:[-./]\w+)*", re.UNICODE)
_PART = re.compile(r"\w+", re.UNICODE)


def build_tsquery(query: str) -> str:
    """OR together the query's words (prefix-matched), so a natural-language question still
    finds passages containing only some of them. Short words are dropped. Codes, prices and
    versions such as "TS-RUN-101", "AB-123" or "349.90" are passed whole and quoted, so
    Postgres splits them exactly as it did when indexing the passage ("AB-123" is stored as
    'ab' and '-123', "349.90" as one lexeme). The AND group of their parts is kept as a
    fallback for text that spells the code differently ("TS RUN 101")."""
    terms: list[str] = []
    for token in _TOKEN.findall(query.lower()):
        parts = _PART.findall(token)
        if len(parts) > 1:
            terms.append(f"('{token}':* | (" + " & ".join(f"{p}:*" for p in parts) + "))")
        elif len(token) >= 3 or any(ch.isdigit() for ch in token):
            terms.append(f"{token}:*")
    return " | ".join(dict.fromkeys(terms))


@dataclass(slots=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    filename: str
    content: str
    page_start: int | None
    page_end: int | None
    score: float  # reranker score when reranking, otherwise cosine similarity
    rrf: float
    semantic_rank: int | None
    keyword_rank: int | None

    def to_source(self, max_chars: int = 500) -> dict[str, object]:
        data = asdict(self)
        data["snippet"] = self.content[:max_chars]
        del data["content"]
        return data


@dataclass(slots=True)
class RetrievalResult:
    chunks: list[RetrievedChunk]
    timings_ms: dict[str, int]


def apply_min_relevance(
    chunks: list[RetrievedChunk], min_relevance: float, *, reranked: bool
) -> list[RetrievedChunk]:
    if not min_relevance:
        return chunks
    if reranked:
        return [c for c in chunks if c.score >= min_relevance]
    # Without a reranker the score is cosine similarity, and a chunk found only by
    # keyword search has none (0.0); one also in the semantic list can score below the
    # threshold while matching an exact token. Filtering those out would throw away
    # exactly the matches keyword search exists for, so a keyword hit passes as is.
    return [c for c in chunks if c.score >= min_relevance or c.keyword_rank is not None]


async def retrieve(
    session: AsyncSession,
    collection_id: uuid.UUID,
    query: str,
    *,
    top_k: int | None = None,
    min_relevance: float | None = None,
    rerank: bool = True,
) -> RetrievalResult:
    settings = get_settings()
    top_k = top_k or settings.top_k
    min_relevance = settings.min_relevance if min_relevance is None else min_relevance
    timings: dict[str, int] = {}

    t0 = time.perf_counter()
    qvec = await get_embedder().embed_query(query)
    timings["embed"] = int((time.perf_counter() - t0) * 1000)

    t0 = time.perf_counter()
    rows = (
        await session.execute(
            _HYBRID_SQL,
            {
                "qvec": "[" + ",".join(f"{v:.7f}" for v in qvec) + "]",
                "cid": collection_id,
                "tsq": build_tsquery(query),
                "cfg": settings.fts_config,
                "k": settings.retrieval_candidates,
                "rrf": RRF_K,
            },
        )
    ).all()
    # The rows are in memory now; end the read transaction so the pooled connection
    # is not held while the reranker runs.
    await session.commit()
    timings["search"] = int((time.perf_counter() - t0) * 1000)

    chunks = [
        RetrievedChunk(
            chunk_id=str(r.id),
            document_id=str(r.document_id),
            filename=r.filename,
            content=r.content,
            page_start=r.page_start,
            page_end=r.page_end,
            score=float(r.similarity) if r.similarity is not None else 0.0,
            rrf=float(r.rrf),
            semantic_rank=r.semantic_rank,
            keyword_rank=r.keyword_rank,
        )
        for r in rows
    ]

    reranker = get_reranker() if rerank else None
    reranked = bool(reranker and chunks)
    if reranker and chunks:
        t0 = time.perf_counter()
        scores = await reranker.score(query, [c.content for c in chunks])
        for chunk, score in zip(chunks, scores, strict=True):
            chunk.score = score
        chunks.sort(key=lambda c: c.score, reverse=True)
        timings["rerank"] = int((time.perf_counter() - t0) * 1000)

    chunks = apply_min_relevance(chunks, min_relevance, reranked=reranked)
    return RetrievalResult(chunks[:top_k], timings)
