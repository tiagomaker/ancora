# Roadmap

Ancora turns a company's own documents (product catalogs, price lists, manuals, policies)
into an assistant that answers in natural language using only those documents, from a web
app or from any channel through the API (WhatsApp bots, helpdesks, internal tools).

Status: ✅ done · 🚧 in progress · ⬜ planned

## Phase 0 — Foundation ✅

- ✅ Monorepo: `backend/` (Python 3.12, FastAPI, uv) and `web/` (React 19, Vite, Tailwind 4)
- ✅ Docker Compose stack: Postgres 17 + pgvector, Redis 7, API, worker, web (nginx)
- ✅ Configuration through environment variables (`.env.example` documents every setting)
- ✅ Structured logging (JSON in production), request ids, Prometheus metrics, health/readiness probes
- ✅ Alembic migrations; CI on GitHub Actions (lint, tests against real Postgres/Redis, image builds)

## Phase 1 — Asynchronous ingestion ✅

- ✅ Multi-file upload, streamed to storage with size limits and SHA-256 de-duplication per collection
- ✅ Job queue (arq on Redis): retries with backoff, timeouts, crash recovery of interrupted jobs on worker start
- ✅ Parsers: PDF (layout-aware, page numbers kept), DOCX (headings and tables), TXT/Markdown, HTML, CSV and JSON (rows become self-describing records, so catalog exports work well)
- ✅ Chunking on natural boundaries with overlap, each chunk mapped back to its pages
- ✅ Embeddings: local multilingual model by default (no API key, `multilingual-e5-large`), OpenAI or Voyage AI optional
- ✅ Live progress per document over Server-Sent Events (queued → reading → indexing → ready / failed)
- ✅ Reprocess and delete documents; browse the indexed passages of any document

## Phase 2 — Retrieval and answers ✅

- ✅ Hybrid search: vector similarity (HNSW) + full-text search, fused with Reciprocal Rank Fusion
- ✅ Cross-encoder reranking (multilingual `bge-reranker-v2-m3`)
- ✅ Grounded generation with Anthropic (`claude-opus-5-5`) or OpenAI (`gpt-6.2-sol`, or any OpenAI-compatible server): natural, conversational replies that never invent products, prices or policies; a clear "I don't have that information" otherwise
- ✅ Key-only provider authentication; provider and model selectable per knowledge base
- ✅ OpenAI embeddings as an alternative to the local model (same vector size, no migration)
- ✅ Streaming answers (SSE) and a plain JSON mode for bots
- ✅ Conversation memory, including a caller-supplied `external_id` (e.g. a WhatsApp number)
- ✅ Per-collection instructions (persona, tone, business rules) and retrieval settings
- ✅ Prompt caching of the system prompt; server-side fallback when a request is declined
- ✅ Offline mode (`extractive`) for development without an LLM key

## Phase 3 — Platform API ✅

- ✅ Scoped API keys (`chat`, `read`, `documents:write`, `collections:write`, `admin`), optionally limited to specific collections; only hashes are stored
- ✅ Per-key rate limiting (Redis)
- ✅ Signed outgoing webhooks (`document.ready`, `document.failed`, `message.created`), one retryable job per endpoint
- ✅ Raw retrieval endpoint (`/search`) for teams running their own LLM
- ✅ OpenAPI reference at `/docs`

## Phase 4 — Web app ✅ (first version)

- ✅ Knowledge bases list with live indexing indicators
- ✅ Drag-and-drop upload: byte-level upload progress, then processing progress, several files in parallel
- ✅ Chat with streamed answers, stop button, "based on N passages" drawer, thumbs up/down
- ✅ Conversation review across channels (web, API, WhatsApp)
- ✅ Integrations: API keys, webhooks, copy-paste request for bots
- ⬜ Portuguese (pt-BR) and Spanish interface translations
- ⬜ Code-split routes; dark theme

## Phase 5 — Catalog intelligence ⬜ (next)

The main use case is "send a product catalog, then chat about the products". Passages alone
struggle with questions like "which shoes under R$ 400 come in size 44?". Next:

- ⬜ Structured product extraction: on ingestion, Claude extracts products (name, SKU, price, sizes, colours, attributes) into a `products` table, with structured outputs
- ⬜ Hybrid answering: filters (price ranges, sizes, stock) run as SQL over extracted products, descriptions come from passages
- ⬜ Product cards in the web chat and in API responses (name, price, image when the catalog has one)
- ⬜ Spreadsheet upload (XLSX) as a first-class catalog source; scheduled re-sync from a URL
- ⬜ Image-aware PDF parsing: product photos and tables inside catalogs

## Phase 6 — Channels ⬜

- ⬜ WhatsApp Cloud API adapter: inbound webhook → answer → reply, with signature verification
- ⬜ Ready-made recipes for Evolution API / Z-API, n8n and Typebot
- ⬜ Human handoff: the assistant flags conversations it can't answer; an operator takes over
- ⬜ Embeddable website chat widget (one `<script>` tag)
- ⬜ Slack and Microsoft Teams apps for internal support

## Phase 7 — Quality and operations ⬜

- ⬜ Query rewriting for follow-up questions with the conversation history
- ⬜ Evaluation set per collection (questions + expected facts) and a regression report on every settings change
- ⬜ Unanswered-questions report: what customers ask that the documents don't cover
- ⬜ Usage and cost dashboard (tokens, cache hit rate, latency percentiles)
- ⬜ OCR for scanned PDFs
- ⬜ S3-compatible storage; horizontal scaling guide (multiple workers, read replicas)
- ⬜ OpenTelemetry traces across API, worker and LLM calls
- ⬜ Multi-tenant workspaces with users and roles (SSO)
