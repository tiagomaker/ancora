"""Embedding providers.

- fastembed: local ONNX models, no API key, runs on CPU (default, multilingual E5).
- voyage:    Voyage AI hosted embeddings (Anthropic's recommended embedding partner).
- fake:      deterministic hashing vectors for tests and offline development.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
from functools import lru_cache
from typing import Protocol

import httpx

from ancora.config import Settings, get_settings


class EmbeddingProvider(Protocol):
    dim: int

    async def embed_passages(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class EmbeddingDimensionError(Exception):
    pass


class FastEmbedProvider:
    def __init__(self, settings: Settings) -> None:
        from fastembed import TextEmbedding

        self.settings = settings
        self.dim = settings.embedding_dim
        self._model = TextEmbedding(
            model_name=settings.embedding_model,
            cache_dir=str(settings.model_cache_dir),
        )
        # fastembed models are not safe to call from several threads at once.
        self._lock = asyncio.Lock()

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors = [v.tolist() for v in self._model.embed(texts, batch_size=len(texts) or 1)]
        if vectors and len(vectors[0]) != self.dim:
            raise EmbeddingDimensionError(
                f"Model {self.settings.embedding_model} returns {len(vectors[0])} dimensions, "
                f"but ANCORA_EMBEDDING_DIM is {self.dim}."
            )
        return vectors

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        prefixed = [self.settings.passage_prefix + t for t in texts]
        async with self._lock:
            return await asyncio.to_thread(self._embed, prefixed)

    async def embed_query(self, text: str) -> list[float]:
        async with self._lock:
            return (await asyncio.to_thread(self._embed, [self.settings.query_prefix + text]))[0]


class VoyageProvider:
    URL = "https://api.voyageai.com/v1/embeddings"

    def __init__(self, settings: Settings) -> None:
        if not settings.secret("voyage_api_key"):
            raise RuntimeError("ANCORA_VOYAGE_API_KEY is required for the voyage provider")
        self.settings = settings
        self.dim = settings.embedding_dim
        self._client = httpx.AsyncClient(
            timeout=60,
            headers={"Authorization": f"Bearer {settings.secret('voyage_api_key')}"},
        )

    async def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        response = await self._client.post(
            self.URL,
            json={
                "model": self.settings.embedding_model,
                "input": texts,
                "input_type": input_type,
                "output_dimension": self.dim,
            },
        )
        response.raise_for_status()
        data = sorted(response.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts, "document")

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text], "query"))[0]


class OpenAIEmbeddingProvider:
    """OpenAI embeddings (text-embedding-3-*), shortened to ANCORA_EMBEDDING_DIM so they fit
    the same vector column as the local model."""

    def __init__(self, settings: Settings) -> None:
        import openai

        key = settings.secret("openai_api_key")
        if not key:
            raise RuntimeError("OPENAI_API_KEY is required for the openai embedding provider")
        self.settings = settings
        self.dim = settings.embedding_dim
        self._client = openai.AsyncOpenAI(api_key=key, base_url=settings.openai_base_url)

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        response = await self._client.embeddings.create(
            model=self.settings.embedding_model, input=texts, dimensions=self.dim
        )
        return [item.embedding for item in sorted(response.data, key=lambda d: d.index)]

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts)

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text]))[0]


class FakeEmbeddingProvider:
    """Bag-of-words hashing vectors: texts sharing words get similar vectors."""

    def __init__(self, settings: Settings) -> None:
        self.dim = settings.embedding_dim

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in text.lower().split():
            h = int(hashlib.md5(word.strip(".,;:!?()").encode(), usedforsecurity=False).hexdigest(), 16)
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


@lru_cache
def get_embedder() -> EmbeddingProvider:
    settings = get_settings()
    if settings.embedding_provider == "voyage":
        return VoyageProvider(settings)
    if settings.embedding_provider == "openai":
        return OpenAIEmbeddingProvider(settings)
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider(settings)
    return FastEmbedProvider(settings)


class Reranker:
    """Cross-encoder that scores (query, passage) pairs; much sharper than vector similarity."""

    def __init__(self, model_name: str, cache_dir: str) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(model_name=model_name, cache_dir=cache_dir)
        self._lock = asyncio.Lock()

    async def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        async with self._lock:
            return await asyncio.to_thread(
                lambda: [float(s) for s in self._model.rerank(query, passages, batch_size=16)]
            )


@lru_cache
def get_reranker() -> Reranker | None:
    settings = get_settings()
    if not settings.reranker_model:
        return None
    return Reranker(settings.reranker_model, str(settings.model_cache_dir))
