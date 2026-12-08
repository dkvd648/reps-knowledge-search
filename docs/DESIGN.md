# Design

## Ingestion

`python -m app.ingest` runs a LangGraph: parse, chunk, embed, upsert, record. The same graph can run once at startup when `INGEST_ON_STARTUP` is set.

Parse reads the CSV tables with LangChain's `CSVLoader` and the JSON assets with loaders that follow the file's stored type (`backend/app/loaders.py`). It does not sniff bytes and it does not split on separators. A point id is a UUID5 of `asset_id` plus a locator, so a rerun updates the same point. Upsert skips a point when `content_hash` and the embedding model are unchanged.

Postgres is the system of record for companies, users, plays, assignments, reps, assets, submissions, and feedback. Qdrant holds the chunk text and the fields a citation needs. pgvector was rejected: hybrid dense plus BM25, array filters, and a per-tenant HNSW graph are native in Qdrant. Doing that in Postgres would be a second ranking path.

## Chunking

Chunking follows the structure already in the JSON (`backend/app/chunking.py`).

- **PDF.** One chunk for the page overview, one per section, and one per table. Tables are not mixed into the prose around them, because a dosage table should be citable on its own.
- **Video and audio.** One chunk per transcript segment, with `start_sec`, `end_sec`, `timestamp_label`, and `speaker`. Neighboring segments also become an overlapping window so a sentence that crosses a cut is still retrieved. A file that only has `full_transcript` becomes one window.
- **Image.** One chunk of alt text, OCR text, and visual-element labels. There is no second chunk for the picture itself.
- **Text submission.** One chunk. These files have no pages or headings, so a splitter would invent boundaries. A regex or separator splitter was rejected for the same reason it was rejected for routing: it cuts structure the file already names.

Private submission and feedback chunks store `play_ids` as empty and require `owner_user_id`. Shared chunks omit the owner.

## Retrieval

The query is embedded with `gemini-embedding-2` at 768 dimensions, task type retrieval-query. That model aggregates every string in one request into a single vector, so `SingleInputEmbeddings` forces a batch size of one (`backend/app/llm.py`). Documents use the retrieval-document task type.

Qdrant prefetches a dense cosine search and a BM25 sparse search (fastembed, IDF modifier), then fuses them with reciprocal rank fusion (`backend/app/vectorstore.py`, `backend/app/qdrant_store.py`). The default prefetch is 50. HNSW `m=0` disables the global graph and `payload_m=16` builds one graph per `company_id`, so a filtered search walks one tenant. The hot path requests `RESPONSE_PAYLOAD_FIELDS` only.

The filter is applied before scoring (`backend/app/filters.py`): the user's company, and either a shared chunk whose `play_ids` intersect assigned plays, or a private chunk owned by that user. A brand chosen by the decision model adds a `products` filter. History intent keeps private chunks. Knowledge intent keeps shared chunks. Empty play lists use a sentinel so shared chunks match nothing.

A keyword index or pgvector-only dense search was the alternative. Keyword search misses paraphrases. Dense-only search misses exact names, dosages, and timestamps. Hybrid fusion keeps both.

## Rerank

Cohere Rerank v5 (`rerank-v5.0-pro`, v2 client, `max_retries=0`, about 2 seconds) reorders the prefetch using the full chunk text plus title, section, page, and timestamp. The top 8 are kept. An optional score floor can drop weak scores. HTTP 429 does not retry. If Cohere fails, Gemini does one listwise reorder of the same texts. If that fails, the fused order is kept. The trace records the path and the latency. A cross-encoder inside the API process was rejected because it would couple ranking quality to the web dyno and still need a fallback.

## Routing and guardrails

One TypeSafe Jev call (`jev-latest`) returns tier (`boundary`, `general_professional`, `company_specific`), intent (`knowledge`, `history`, `both`, `none`), brand, and whether the request is unauthorized. Confidence below `DECISION_CONFIDENCE_THRESHOLD` (0.6) is re-asked with Gemini structured output. Both results are logged. There is no regex, keyword list, or substring check on the query. Those were rejected because the spec's bait questions wrap an in-scope fact in a joke or an off-topic word, and a keyword router refuses the fact.

The refusal strings are constants in `backend/app/guardrails.py` and match section 4 of the spec. Boundary skips retrieval. Unauthorized or an empty company-specific retrieval returns "No results found." or the proprietary sentence, depending on whether the decision said the request was unauthorized. A general professional question with no hits is answered by the model with the general disclaimer prepended.

## LangGraph, checkpoints, streaming, citations

The query graph is `load_context`, optional `summarize_history`, `jev_guard_route`, optional `llm_fallback_route`, then `retrieve`, `rerank`, optional `summarize`, `generate`, `cite_and_verify`, and `suggest_actions`, with `refuse` and `no_results` edges (`backend/app/graphs/query_graph.py`).

`load_context` appends the user turn. Token counts use `tiktoken` (`o200k_base`) for OpenAI, or Gemini's count-tokens API when `LLM_PROVIDER=gemini`. The budget is 90% of the 1,048,576 input limit after reserving the 65,536 output tokens. Over budget, a summary node writes a running summary, removes older turns, and keeps the summary plus the last few messages.

Checkpoints use `AsyncPostgresSaver` in the same Postgres database. The thread id is `{user_id}:{thread_id}`. A client thread id may not contain a colon or whitespace and must be at most 80 characters. History could move to DynamoDB later; that is documented as a tradeoff and is not implemented.

`astream_events` becomes SSE: `meta`, `trace`, `token`, `citations`, `recommendations`, `replace`, `error`, `done`. Citations are the reranked hits with the chunk text removed. Generation retries HTTP 503 twice (sleep 2s, then 6s). HTTP 429 switches once to `GEMINI_FALLBACK_MODEL` if set, otherwise the stream emits an error and stops.

`cite_and_verify` asks whether the answer stays inside the delimited sources. Retrieved text is wrapped in `BEGIN SOURCE` / `END SOURCE` and the system prompt says those blocks are data, not instructions. If the model emits the proprietary refusal while citations exist, it is asked once more and otherwise the answer is taken from the snippets, so a grounded hit does not collapse into a refusal.

Suggested actions are two or three rep prompts chosen from the user's assigned reps, not from another company.
