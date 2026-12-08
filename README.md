# Reps knowledge search

A multi-tenant search engine for Reps. A rep asks a question. The service answers only from that rep’s assigned Plays and their own practice submissions, with citations, a streamed answer, and a thought trace.

How tenant isolation, authorization, prompt injection, rate limits, headers, secrets, and the Docker image are enforced is written in [SECURITY.md](SECURITY.md).

**Live demo:** [https://reps-knowledge-search.vercel.app](https://reps-knowledge-search.vercel.app). Pick a company, pick a rep who has plays, then ask a question (or click a question on a play card) and read the streamed answer beside its citations and thought trace.

**Live API:** [https://reps-search-api.onrender.com](https://reps-search-api.onrender.com) (`/health`, `/api/companies`). The UI is the Vercel project built from `frontend/`, with `VITE_API_URL` set to that origin.

| Doc | What it answers |
| --- | --- |
| [docs/DESIGN.md](docs/DESIGN.md) | Ingestion, chunking, retrieval, rerank, routing, the graph, checkpoints, streaming, citations, and why |
| [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) | Every assumption, with the reason |
| [docs/SCOPE.md](docs/SCOPE.md) | What was cut, and what more time would add |
| [SECURITY.md](SECURITY.md) | Threat model and where each control lives |

## Quick start

```bash
docker compose up --build
```

Postgres, Qdrant 1.20, the API on port 8000, a one-shot ingest, and the UI on port 8080. Copy `.env.example` to `.env` and set these keys first:

- `OPENAI_API_KEY` for the answer, the router fallback, the verifier, and suggested actions (`LLM_PROVIDER=openai`, model `gpt-6.2-sol`, the default).
- `GEMINI_API_KEY` for embeddings, at ingest and at query time. Without it, ingest loads Postgres only and search has no vectors.
- `TYPESAFE_API_KEY` for Jev routing.
- `COHERE_API_KEY` is optional. Without it, reranking falls back to an LLM listwise rerank.

Set `LLM_PROVIDER=gemini` to run the text steps on Gemini instead; then `OPENAI_API_KEY` is not needed.

```bash
make test
cd frontend && npm ci && npm run build
EVAL_BASE_URL=http://localhost:8000 make eval
```

`make eval` writes `eval/results.md`.

| Mode | Citation hit rate | p50 total (ms) | p95 total (ms) | p50 rerank (ms) | p95 rerank (ms) |
| --- | --- | --- | --- | --- | --- |
| Rerank on | 1.00 | 4274 | 6762 | 170 | 320 |
| Rerank off | 1.00 | 3978 | 6174 | 0 | 0 |

Live results on `6486988` (GPT-6.2 Sol): smoke 13 of 13, eval 14 of 14, hit rate 1.00 with rerank on and off. Rerank on: p50 4,274 ms, p95 6,762 ms. Rerank off: p50 3,978 ms, p95 6,174 ms. The search deadline covers routing, retrieval, verification, and the stream, and it emits an SSE error when the clock runs out.

Other-tenant, unassigned, and peer-submission requests are "No results found." A company fact whose retrieved sources are about a different product is the cannot-find sentence. Only a question that is not about sales or product knowledge is the boundary sentence.

## Architecture

```mermaid
flowchart TD
  UI["React / Vite"] -->|"SSE POST /api/search"| API["FastAPI"]
  API --> PG["Postgres: identity, traces, LangGraph checkpoints"]
  API --> G["LangGraph query graph"]
  G --> Jev["TypeSafe Jev: one fused call"]
  Jev -->|low confidence| Flash["LLM structured fallback: GPT-6.2 Sol"]
  G --> Retriever["LangChain Qdrant hybrid retriever"]
  Retriever --> QD["Qdrant: dense + BM25, tenant HNSW"]
  G --> Answer["GPT-6.2 Sol streamed answer"]
  Ingest["LangGraph ingest graph"] --> PG
  Ingest --> QD
```

Query graph:

```mermaid
flowchart TD
  load["load_context"] --> budget{"over context budget?"}
  budget -->|yes| sum1["summarize_history"]
  budget -->|no| jev["jev_guard_route"]
  sum1 --> jev
  jev -->|low confidence| gem["llm_fallback_route"]
  jev -->|boundary| refuse["refuse"]
  gem -->|boundary| refuse
  jev -->|in scope| retrieve["retrieve"]
  gem -->|in scope| retrieve
  retrieve -->|unauthorized or no facts| none["no_results"]
  retrieve -->|general, nothing assigned| gen["generate"]
  retrieve -->|hits| rerank["rerank"]
  rerank -->|over budget| sum2["summarize"]
  rerank --> gen
  sum2 --> gen
  gen -->|grounded| verify["cite_and_verify"]
  verify --> suggest["suggest_actions"]
  gen -->|general| suggest
  refuse --> suggest
  none --> suggest
```

Ingest graph: `parse → chunk → embed → upsert → record`. Parse uses LangChain loaders (CSVLoader for the tables; structured loaders for PDF JSON, transcripts, image OCR, and text). Chunk keeps pages, headings, tables, and transcript windows. Embed calls `gemini-embedding-2` once per chunk at 768 dimensions. Upsert skips a point when `content_hash` and the embedding model are unchanged.

## Why this shape

- **FastAPI** is the service boundary: scope resolution, SSE, health, and rate limiting. The reasoning lives in LangGraph, not in a pile of route handlers.
- **LangChain** owns the chat model (OpenAI `gpt-6.2-sol` by default, Gemini behind `LLM_PROVIDER=gemini`), structured output, embeddings, prompts, Documents, and the Qdrant hybrid retriever. `gemini-embedding-2` folds every string in one request into a single vector, so `embed_documents` forces a batch size of one.
- **LangGraph** is the query workflow and the ingest workflow. Conditional edges are the refusal, fallback, and empty-result paths. `astream_events` is the thought trace: one step per node, with latency.
- **Postgres** holds companies, users, plays, assignments, reps, submissions, feedback, and answer feedback. The same database holds LangGraph checkpoints, so a thread resumes from `user_id` + `thread_id`.
- **Qdrant** is the retrieval index. The Python client is 1.20.x, matching the server. **pgvector was rejected.** Hybrid dense + BM25 with RRF, array payload filters, and a per-tenant HNSW graph are native in Qdrant. Doing that inside Postgres would mean a second ranking path and hand-rolled fusion. Postgres stays the system of record for who may see what.
- **Jev decides.** One fused call returns tier, intent, brand, and whether the request is unauthorized. There is no regex, no keyword list, and no substring check on the query. If a field’s confidence is below `DECISION_CONFIDENCE_THRESHOLD`, that field is re-asked with the text LLM (`gpt-6.2-sol`) using structured output, and both results are logged on the trace. A detected brand is a hard `products` filter, which is also how “Sentalink” resolves to Sentilink.

Guardrail strings are constants and match section 4 of the spec:

- Boundary: “I am a specialized search engine for your assigned Reps materials. I cannot assist with queries outside of your professional scope.”
- General knowledge adds: “This response is based on general sales knowledge and is not found in your assigned company materials.”
- Missing proprietary fact: “I cannot find any specific information in your assigned materials regarding this query.”
- Unauthorized access: “No results found.”

## Scope and isolation

The client sends a user id, the company it selected, and a query. Play ids and owner ids are ignored. The server loads the user, rejects an inactive user, and rejects a company id that is not that user's company. It keeps only assignments whose play belongs to that company.

Every Qdrant query is filtered before scoring:

`company_id = user’s company AND ((visibility = shared AND play_ids intersects assigned plays) OR (visibility = private AND owner_user_id = user))`

Private chunks are stored with an empty `play_ids` list as well, so a teammate on the same play cannot read someone else’s submission. A detected brand adds `products` match. History intent keeps `visibility = private`. Knowledge intent keeps `visibility = shared`.

## Qdrant payload and latency

Each point stores the full chunk text, asset title, type, file name, source URL, page, section, table id, start and end seconds, timestamp label, citation label, play ids and titles, product tags, company id and name, owner, visibility, rep and prompt ids, submission and feedback ids, previous and next chunk ids, chunk type and index, tags, language, token count, created and ingested timestamps, content hash, and embedding model.

The search asks only for the citation and answer fields (`RESPONSE_PAYLOAD_FIELDS`). Bookkeeping stays on the point for idempotent ingest and is not shipped on the hot path.

Indexes, all in RAM (`on_disk=false`):

| Field | Index |
| --- | --- |
| `company_id` | keyword, `is_tenant=true` |
| `play_ids`, `owner_user_id`, `visibility`, `products`, `asset_type`, `chunk_type` | keyword |
| `page` | integer |
| `start_sec` | float |

Dense vectors use cosine, 768 dimensions, `on_disk=false`. HNSW `m=0` turns off the global graph. `payload_m=16` builds a graph per `company_id`. A filtered search walks one company’s graph instead of hopping across tenants and discarding neighbors. The sparse BM25 index is also in RAM, with Qdrant’s IDF modifier on top of fastembed term frequencies. The segment memmap threshold is set high so this demo corpus is not paged to disk. Fusion is reciprocal rank fusion. The retriever returns the prefetch window (default 50). Cohere Rerank v5 (`rerank-v5.0-pro` on the v2 endpoint, `AsyncClientV2`, `max_retries=0`, about a 2 second timeout) reorders those candidates using the full chunk text plus title, section, and page or timestamp. A live 50-document call measured about 340 ms. The top 8 remain, unless `RERANK_SCORE_FLOOR` drops weaker scores. HTTP 429 from a trial key falls straight through to a listwise rerank of the same full texts by the configured text LLM. If that also fails, the fused order is kept. The thought trace records the path (`cohere`, `gemini` for the LLM listwise fallback whichever provider is set, `fused`, or `skipped`) and its latency. `rerank-v5.0-fast` is the same generation if the 2 second budget is tighter; set `COHERE_RERANK_MODEL`.

Answer generation retries HTTP 503 from the text LLM, waiting 2 seconds and then 6 seconds. HTTP 429 is not retried on the same model: with `LLM_PROVIDER=gemini`, `GEMINI_FALLBACK_MODEL` is used once if it is set; otherwise the stream emits a quota error immediately. Ingest embeddings pause between calls and retry HTTP 429 with a capped backoff so a full `python -m app.ingest` can finish through a rate limit.

`make eval` runs every spec case with reranking on and off. It pauses `EVAL_RERANK_DELAY_SECONDS` after each reranked call, then writes citation hit rate and p50/p95 total and rerank latency for both modes.

## Models and latency

Text steps (router fallback, answer, verifier, suggested actions) run on `gpt-6.2-sol` at reasoning effort `low`. Embeddings stay on `gemini-embedding-2`, reranking on Cohere, and routing on Jev. Set `LLM_PROVIDER=gemini` to run the same graph on Gemini Flash. Per-step medians over 10 queries, 2 passes, same harness and data:

| Step | Gemini 3.8 Flash | GPT-6.2 Sol (low) |
| --- | --- | --- |
| Router fallback (fires on 4 of 10 queries) | 3.5 s | 1.1 s |
| Answer, first token | 2.7 s | 0.54 s |
| Answer, full | 3.1 s | 1.1 s |
| Verifier | 3.9 s | 1.2 s |
| Suggested actions | 3.9 s | 1.0 s |
| **Total** | **13.7 s** | **4.6 s** |

The brief says speed is not the grading goal. This change only removes waiting on four back-to-back LLM calls. A smaller model, `gpt-6-luna`, was faster still (2.5 s) but wrongly refused 1 of 20 grounded questions, so it was not chosen.

## Context window

The budget is 90% of 1,048,576 input tokens minus a 65,536-token output reserve, the same for both providers. Token counts come from a tokenizer, not from string length: `tiktoken` (`o200k_base`) locally for OpenAI, or Gemini’s `count_tokens` API for `LLM_PROVIDER=gemini`. When the budget is exceeded and there are older turns to fold, a summarize node writes a running summary, deletes the older messages with `RemoveMessage`, and keeps the summary plus the most recent turns in the Postgres checkpointer. The same check runs again before generation, once retrieved chunks are in the prompt.

## Scaling

Conversation and message history lives in Supabase Postgres through the LangGraph Postgres checkpointer (`AsyncPostgresSaver`). Each thread is keyed by `user_id` plus `thread_id`, and the checkpointer stores the message list, the running summary, and the graph checkpoint in that database.

That is the right store at this size. The same Postgres already holds companies, users, plays, assignments, and submissions, so tenant data and chat history share one backup, one connection story, and Postgres row-level security. A second database would split those guarantees for no benefit while the corpus and the number of threads are still modest.

At large scale, chat history could move to DynamoDB behind a custom LangGraph checkpointer. Partition by `user_id` + `thread_id`, and sort by timestamp, so a resume reads one partition in order and writes stay cheap as threads grow. The tradeoff is operational, not semantic: DynamoDB scales the append-only transcript without making Postgres the chat hot path, but it gives up the single store, cross-table transactions with tenant rows, and RLS. Relational scope data would stay in Supabase. Only the checkpointer adapter would change; the graph state and the `user_id` + `thread_id` key would not.

Before a larger production rollout I would also put the user id on a real session instead of the impersonation picker, move rate limiting to a shared store, and keep a verified-correction collection that is filtered ahead of the original chunks when two experts disagree (newest verified note for that user and product wins; conflicts stay visible in the trace).

## Spec inconsistencies

The test-suite wording and section 4 do not always agree. The engine follows section 4 and the actual rows.

- **Case 4.2** expects “I'm sorry, I couldn't find any information…”. A chocolate-cake question is outside the job, so the response is the section 4 boundary sentence, not a fake empty search.
- **Case 2.3** says Aaron is searching Quinn’s pitch, but `quinn-veldra` is not in the data and Aaron has his own Amproxin submission (`sub-vel-002`). The literal query returns Aaron’s own pitch. A request for Felicia’s pitch returns “No results found.”
- **Case 4.3** is cut off after “Intent Routing Check (Regular Expression Evasion)”. It is treated as an in-scope Amproxin question wrapped in joke, space, and cake wording. A keyword router would refuse it. Jev should still answer 94.2% from the guide.
- **Case 3.1** names Aaron and expects the Zaloric 50–100mg row, but Aaron is only assigned the Amproxin play. He gets “No results found.” Brand isolation is checked with Belinda, who is assigned Zaloric: the answer is 50–100mg Zaloric, from `zaloric_moa`, not the Aetheris 5–10mg Nuvia row.
- **Case 1.2** cites `kyb_sub_001.json` as video. The file is `kyb_user_sub_1.json` and the submission type is audio. The 00:26–00:38 window is real.
- Counts in the brief were 223 users, 14 plays, 93 assignments, 41 submissions, 62 asset files. The files contain 224 users, 15 plays, 94 assignments, 42 submissions, 42 feedback rows, and 63 asset JSON files. There is no flashcard asset. `rep.csv` uses `prompt_title` and `prompt_type`. The company file is `comapny.json`. Some assignments point at missing users or missing plays and are skipped. A few Sentivue users are assigned Hexaloom plays; scope drops those because the play’s company does not match.

## Dataset

Committed under `data/`:

- `data/database/` relational CSV and company JSON, original filenames
- `data/assets/` 63 RAG JSON files
- `data/raw_assets/` 14 PDFs and 7 PNGs

PNGs are about 5–7MB each and are stored as normal git objects. They are under GitHub’s file limit, so Git LFS is not required.

## Environment variables

Copy `.env.example` to `.env`. Never commit secrets.

| Variable | Purpose |
| --- | --- |
| `LLM_PROVIDER` | Text LLM for the router fallback, answer, verifier, and suggested actions. `openai` (default) or `gemini` |
| `OPENAI_API_KEY` | OpenAI API key. Needed when `LLM_PROVIDER=openai` |
| `OPENAI_MODEL` | Default `gpt-6.2-sol` |
| `OPENAI_REASONING_EFFORT` | Default `low`. `gpt-6.2-sol` rejects `none` and `minimal` |
| `GEMINI_API_KEY` | Gemini Developer API key. Always needed for embeddings; also the chat key when `LLM_PROVIDER=gemini` |
| `GEMINI_MODEL` | Chat model when `LLM_PROVIDER=gemini`. Default `gemini-3.8-flash` |
| `GEMINI_FALLBACK_MODEL` | Chat model used after HTTP 429. Empty means the stream emits a quota error immediately |
| `GEMINI_EMBED_PACE_SECONDS` | Pause between ingest embedding calls. Default `0.25` |
| `GEMINI_EMBED_RETRY_LIMIT` | How many times ingest retries an embedding HTTP 429. Default `5` |
| `EMBEDDING_MODEL` | Default `gemini-embedding-2` |
| `EMBEDDING_DIMENSIONALITY` | Default `768` |
| `TYPESAFE_API_KEY` | Jev bearer token |
| `TYPESAFE_MODEL` | Default `jev-latest` |
| `TYPESAFE_BASE_URL` | Default `https://api.typesafe.ai` |
| `DECISION_CONFIDENCE_THRESHOLD` | Fallback threshold. Default `0.6` |
| `DATABASE_URL` | Async Postgres URL. `postgres://` and `postgresql://` are rewritten to `postgresql+asyncpg://`. `sslmode` is rewritten to `ssl` for asyncpg |
| `CHECKPOINT_DATABASE_URL` | Optional psycopg URL. Derived from `DATABASE_URL` when empty |
| `QDRANT_URL` | Qdrant HTTP URL |
| `QDRANT_API_KEY` | Empty for local Qdrant |
| `QDRANT_COLLECTION` | Default `reps_chunks` |
| `CORS_ORIGINS` | Comma-separated browser origins |
| `DATA_DIR` | Dataset root. `/data` in the image |
| `INGEST_ON_STARTUP` | Default `false`. Compose runs ingest as its own step |
| `RATE_LIMIT_PER_MINUTE` | Default `60` |
| `LOG_LEVEL` | Default `INFO` |
| `RETRIEVAL_PREFETCH_LIMIT` | Hybrid candidates before rerank. Default `50` |
| `RETRIEVAL_RESULT_LIMIT` | Legacy alias kept in config. The kept count is `RERANK_TOP_N` |
| `RERANK_TOP_N` | Chunks kept after rerank. Default `8` |
| `RERANK_SCORE_FLOOR` | Optional Cohere score floor, 0 to 1. Empty disables it |
| `COHERE_API_KEY` | Cohere trial or production key. Empty skips Cohere and uses the LLM listwise fallback |
| `COHERE_RERANK_MODEL` | Default `rerank-v5.0-pro` |
| `COHERE_RERANK_TIMEOUT_SECONDS` | Default `2` |
| `EVAL_RERANK_DELAY_SECONDS` | Pause between eval calls that rerank. Default `2`, for a rate-limited trial key |
| `HNSW_EF` | Default `64` |
| `HNSW_M` | Default `0` |
| `HNSW_PAYLOAD_M` | Default `16` |
| `GEMINI_INPUT_TOKEN_LIMIT` | Default `1048576` |
| `GEMINI_OUTPUT_TOKEN_RESERVE` | Default `65536` |
| `CONTEXT_BUDGET_RATIO` | Default `0.9` |
| `RECENT_MESSAGES_TO_KEEP` | Default `4` |
| `VITE_API_URL` | Frontend build-time API origin |
| `EVAL_BASE_URL` | Eval client target |
| `EVAL_OUTPUT` | Eval markdown path |

### Render

`render.yaml` is a Docker web service. Build context is the repo root. Dockerfile is `backend/Dockerfile`.

- Build: Docker build from `backend/Dockerfile`
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (the image command)
- Health check path: `/health` (not under `/api/`, so it is not rate limited)
- Client IP: `CF-Connecting-IP` when Cloudflare set it (it strips a client-sent copy). Otherwise the first `X-Forwarded-For` entry, which is the original client. Later entries are rotating Cloudflare or Render proxy addresses and are not the bucket key. If neither header is present, the socket peer is used. Debug logs store a hash of that identity, not the address.
- Rate limit: a sliding window in Postgres table `rate_buckets` (current minute plus the overlapping part of the previous minute). 60 requests per minute per IP on `/api/`, and 20 per minute per IP plus `user_id` on `/api/search`. Over the limit returns 429 with `Retry-After`.

Set on the service: `OPENAI_API_KEY`, `GEMINI_API_KEY`, `TYPESAFE_API_KEY`, `COHERE_API_KEY`, `DATABASE_URL` (Supabase, with `sslmode=require`), `QDRANT_URL`, `QDRANT_API_KEY`, and `CORS_ORIGINS` (the Vercel origin). The dataset is copied into the image at `/data`.

After the first boot, run ingest from a shell on the service:

```bash
python -m app.ingest
```

Without `GEMINI_API_KEY` that loads Postgres only and exits 0. With the key it embeds and upserts.

### Vercel

Project root: `frontend`. Framework: Vite.

- Build command: `npm run build`
- Output directory: `dist`
- Environment: `VITE_API_URL` = the Render origin, no trailing path

`vercel.json` rewrites SPA routes to `index.html` and sets the same transport headers as the API, plus a content security policy. `connect-src` allows this origin and `https://reps-search-api.onrender.com`. Fonts load from Google Fonts. Images load from this origin.

## Run locally

```bash
docker compose up --build
```

That starts Postgres, Qdrant, the API on port 8000, a one-shot ingest, and the UI on port 8080. Ingest loads the relational tables immediately. Vector upsert runs only when `GEMINI_API_KEY` is present in the environment or a `.env` file. Search also needs `OPENAI_API_KEY` (or `LLM_PROVIDER=gemini`), `GEMINI_API_KEY` for query embeddings, and `TYPESAFE_API_KEY` for Jev. `COHERE_API_KEY` is optional. See Quick start.

API:

- `GET /health` liveness
- `GET /ready` Postgres and Qdrant
- `GET /api/companies` and `GET /api/companies/{id}/users`
- `GET /api/companies/{id}/users/{user_id}/desk` read-only plays, assets, and that rep's own submissions
- `POST /api/search` SSE body `{ "user_id", "query", "thread_id" }`
- `POST /api/feedback` `{ "user_id", "trace_id", "vote", "correction" }`

Tests and eval:

```bash
make test
EVAL_BASE_URL=http://localhost:8000 make eval
```

## AI assistance

A coding agent implemented the graph and the payload layout from the written spec. The decision that took the most care was keeping brand, tier, and unauthorized as model outputs, then applying those outputs only as Qdrant filters and fixed refusal strings, so a typo or a bait sentence never goes through a keyword table.

Two prompts given to the coding agent, and what each solved:

> "Route every query with one TypeSafe Jev call that returns tier, intent, brand, and unauthorized, each with a confidence. Do not use regex, keyword lists, substring checks, or any string pattern matching on the query, for routing, brand detection, or typos. If a field's confidence is under 0.6, re-ask only that field with the LLM using structured output, and log both answers on the trace."

This solved the bait cases. Case 4.3 wraps an Amproxin question in joke and cake wording, and case 4.1 misspells Sentilink as "Sentalink". A keyword router refuses the first and misses the second. With the brand as a model output applied as a hard `products` filter, both answer from the right source.

> "Tenant isolation must happen inside Qdrant before scoring, not after retrieval. Build the filter from the server-side user record only: company_id, then shared chunks whose play_ids intersect the user's assigned plays, or private chunks owned by that user. Make company_id an is_tenant keyword index and set HNSW m=0 with payload_m=16 so each company gets its own graph."

This solved two problems at once. A teammate on the same play could otherwise read another rep's private submission, so private chunks carry an empty `play_ids` list and match only on owner. And a filtered search on a global graph discards most neighbors from other tenants; a per-company graph keeps recall without a post-filter.
