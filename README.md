# Ancora

**Answers anchored to your own documents.** Upload a product catalog, a price list, a manual
or a policy handbook; customers and staff ask in plain language and Ancora replies, in
natural conversation, using only what those documents say. Use it from the web app, or plug
it into a WhatsApp bot, a helpdesk or an internal tool through the API.

```text
"Do you have trail running shoes?"
→ "Yes! The Tênis Trilha Forte (TS-RUN-120) is made for trails and wet ground: 5 mm lugs and
   a waterproof upper, sizes 35 to 46, in moss green or grey, for R$ 429,00."
```

If the documents don't contain the answer, Ancora says so instead of guessing.

## Highlights

- **Asynchronous ingestion.** Uploads return immediately; a worker parses, chunks and embeds
  documents through a Redis-backed queue with retries, timeouts and crash recovery.
- **Live progress.** Per-file upload progress, then processing progress streamed over
  Server-Sent Events (queued → reading → indexing → ready).
- **Hybrid retrieval.** pgvector HNSW similarity + Postgres full-text search, fused with
  Reciprocal Rank Fusion and reranked by a multilingual cross-encoder. Exact codes, SKUs and
  names are found as reliably as paraphrased questions.
- **Grounded generation with Claude.** Streamed answers, conversation memory, per-knowledge-base
  instructions (persona, tone, rules), prompt caching.
- **Built for integration.** Scoped API keys, rate limits, JSON or streaming responses,
  conversation memory keyed by your own id (a phone number, a ticket id), signed webhooks.
- **Runs anywhere.** Docker Compose; embeddings run locally by default (no extra API key).

## Architecture

```text
            ┌──────────────┐  /api   ┌────────────────────┐   enqueue   ┌─────────┐
 browser ──▶│ web (nginx)  │───────▶ │ API (FastAPI)       │───────────▶│  Redis  │
 bots ─────────────────────────────▶ │  chat · search · SSE│◀── events ─│ queue + │
            └──────────────┘         └─────────┬──────────┘   pub/sub   │ pub/sub │
                                               │                        └────┬────┘
                                               │ SQL + vectors               │ jobs
                                       ┌───────▼────────┐            ┌───────▼───────┐
                                       │ Postgres 17     │◀──────────│ worker (arq)  │
                                       │ + pgvector      │  chunks    │ parse · chunk │
                                       └────────────────┘  + vectors │ embed · index │
                                                                     └───────────────┘
                 Claude (answers) ◀── API          local embedding + reranker models
```

| Layer | Choice |
|---|---|
| API | Python 3.12, FastAPI, SQLAlchemy 2 (async), Pydantic 2 |
| Queue | arq on Redis 7 |
| Storage | Postgres 17 + pgvector (HNSW, cosine), generated `tsvector` + GIN |
| Embeddings | `intfloat/multilingual-e5-large` via fastembed (ONNX, CPU); Voyage AI optional |
| Reranker | `BAAI/bge-reranker-v2-m3` (int8) via fastembed |
| Answers | Claude (`claude-opus-5-5`) via the official Anthropic SDK |
| Web | React 19, TypeScript, Vite, Tailwind CSS 4, TanStack Query |

## Quick start

Requirements: Docker with Compose, and an Anthropic API key for real answers.

```bash
git clone <this repo> ancora && cd ancora
cp .env.example .env
# edit .env: set ANTHROPIC_API_KEY and a strong ANCORA_ADMIN_API_KEY
docker compose --profile app up -d --build
```

Open http://localhost:8080 and sign in with your `ANCORA_ADMIN_API_KEY`. The first document
takes a little longer while the worker downloads the embedding models (~3 GB, cached in a volume).

Try it with the sample catalog: create a knowledge base, drop
[`examples/catalogo-trilha-sports.pdf`](examples/catalogo-trilha-sports.pdf) into it, and ask
"tem tênis para trilha?" or "qual a política de trocas?".

No API key yet? Set `ANCORA_LLM_PROVIDER=extractive` to run everything offline; the
assistant then shows the best matching passages instead of writing an answer.

## Using the API

Interactive reference: http://localhost:8080/docs. Authenticate with
`Authorization: Bearer <key>` or `X-API-Key: <key>`. Create keys under **Integrations**, each
limited to the permissions (`chat`, `read`, `documents:write`, `collections:write`, `admin`)
and knowledge bases it needs.

**Answer a WhatsApp message** (JSON in, JSON out; memory per phone number):

```bash
curl -X POST http://localhost:8080/api/v1/collections/$COLLECTION/chat \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"message": "Vocês têm garrafa térmica?", "external_id": "+5511999990000",
       "channel": "whatsapp", "stream": false}'
```

```json
{ "answer": "Temos sim! A Garrafa Térmica 750 ml ...", "conversation_id": "…", "sources": [ … ], "latency_ms": 2140 }
```

**Stream the answer** (`"stream": true`, the default) to get Server-Sent Events:
`conversation`, `sources`, `delta` (text pieces), `done`, or `error`.

**Upload documents** (returns at once; processing continues in the background):

```bash
curl -X POST http://localhost:8080/api/v1/collections/$COLLECTION/documents \
  -H "Authorization: Bearer $KEY" -F "files=@catalog.pdf" -F "files=@prices.csv"
```

Follow progress live with `GET /v1/events?collection_id=…` (SSE), poll the document, or
subscribe a webhook to `document.ready`.

**Webhooks** are signed: verify `X-Ancora-Signature` as
`sha256=HMAC_SHA256(secret, "<X-Ancora-Timestamp>.<raw body>")` and deduplicate on the
envelope `id`. Failed deliveries are retried with exponential backoff.

## Development

```bash
make infra          # Postgres on :5433, Redis on :6380
make migrate        # create the schema
make dev-api        # API with reload on :8000
make dev-worker     # worker
make dev-web        # web app on :5173 (proxies /api to :8000)
make test           # backend tests (unit + end-to-end against real Postgres/Redis)
make lint
```

Backend tests use deterministic fake embeddings and the offline answer mode, so they need no
network or model downloads.

## Configuration

Every setting is an environment variable; see [`.env.example`](.env.example). The ones you
are most likely to change:

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | | Key for Claude |
| `ANCORA_ADMIN_API_KEY` | `dev-admin-key-change-me` | Bootstrap key with full access; **change it** |
| `ANCORA_LLM_MODEL` | `claude-opus-5-5` | Model used for answers |
| `ANCORA_LLM_EFFORT` | `medium` | `low` is faster and cheaper for simple catalogs |
| `ANCORA_EMBEDDING_MODEL` / `_DIM` | `intfloat/multilingual-e5-large` / `1024` | Changing them requires re-indexing |
| `ANCORA_RERANKER_MODEL` | `BAAI/bge-reranker-v2-m3-int8` | Empty disables reranking |
| `ANCORA_TOP_K` | `8` | Passages given to the model per answer |
| `ANCORA_FTS_CONFIG` | `simple` | Postgres text search config (`portuguese`, `english`, ...) |

## Roadmap

See [ROADMAP.md](ROADMAP.md). Next up: structured product extraction for catalogs (filter by
price, size or stock), a native WhatsApp Cloud API adapter, and an embeddable website widget.

## License

[MIT](LICENSE)
