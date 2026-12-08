# Security

This service is a multi-tenant demo. The threat model is:

- **Data leakage.** One company's materials, or one rep's private submission, must not appear in another rep's search, desk, or trace.
- **Prompt injection.** Retrieved text or the user's question must not replace the system instructions or invent citations.
- **Abuse and denial of service.** A client must not be able to flood search, send an unbounded body, or hold a model call open.
- **Key leakage.** API keys, database URLs, and client addresses must not land in responses, images, or logs.

## Tenant isolation

Search scope is loaded in `backend/app/identity.py` from Postgres using only `user_id`. Assignments whose play belongs to another company are dropped in `backend/app/scope.py` (`resolve_scope`). The client cannot send `play_ids` or `owner_user_id`; `SearchIn` ignores unknown fields (`backend/app/schemas.py`).

Every Qdrant query is built by `build_search_filter` in `backend/app/filters.py` and passed into `backend/app/retrieval.py` and `backend/app/qdrant_store.py` before scoring:

- `company_id` must equal the user's company.
- Shared chunks must intersect the user's assigned `play_ids`. An empty assignment list matches a sentinel so shared material returns nothing.
- Private chunks must have `owner_user_id` equal to that user. A teammate's submission does not match on play id.

The desk endpoint `GET /api/companies/{company_id}/users/{user_id}/desk` (`backend/app/identity.py` `load_desk`, `backend/app/desk.py`) returns plays, assets, and submissions only when the user row's company matches the path and the rows belong to that user. Traces and feedback use the same user and company (`backend/app/main.py`).

## Authorization

`resolve_scope` returns 404 for an unknown user and 403 for an inactive user. `require_company` returns 403 when the `company_id` on the request is not the company stored for that user. Search, feedback, and trace reads all call it. The company named by the client is a membership check, not the filter value; the filter uses the company on the user row.

## Input limits

`SearchIn` and `FeedbackIn` cap string lengths. Path and query ids use `Path` and `Query` length limits in `backend/app/main.py`. `BodyLimitMiddleware` in `backend/app/security.py` rejects a POST without `Content-Length` (411) and a body larger than `MAX_BODY_BYTES` (413, default 1 MiB).

Gemini chat uses `llm_timeout_seconds` (`backend/app/llm.py`, default 30) for non-streaming calls. Answer streaming uses `stream_timeout_seconds` (default 45) around the whole generation call, and each search uses `request_timeout_seconds` (default 90) for routing, retrieval, verification, the stream, and the trace write. The response task enforces that clock, so a hang that ignores cancellation still emits the SSE error "The search took too long. Please try again." Qdrant clients use `qdrant_timeout_seconds` (default 20) in `backend/app/qdrant_store.py` and `backend/app/main.py`. Cohere rerank uses `cohere_rerank_timeout_seconds` (default 2) with `max_retries=0` in `backend/app/rerank.py`.

## Prompt injection

Routing and refusal are model decisions (TypeSafe Jev, then Gemini structured output). There is no keyword or regex router. Retrieved text is wrapped in `BEGIN SOURCE` / `END SOURCE` by `source_block` in `backend/app/prompts.py`. The system prompt says those blocks are untrusted data and that the system instructions cannot be replaced. The user question is a separate human message. `cite_and_verify` in `backend/app/graphs/query_graph.py` asks a temperature-0 structured check whether the sources cover the product in the question. If they do not, the answer is the cannot-find sentence. If they do and the model still refuses, it asks once more and otherwise answers from the retrieved snippets. Boundary, general-professional, and company-specific refusals stay the fixed strings in `backend/app/guardrails.py`.

## Errors and logs

Unhandled exceptions return `{"detail": "Something went wrong.", "trace_id": ...}` with status 500 (`backend/app/main.py`). The traceback stays in the server log. `RedactSecrets` in `backend/app/logging_config.py` removes configured API key values from log messages. Rate-limit debug lines store a SHA-256 of the client identity (`backend/app/rate_limit.py`), not the address. Uvicorn is started with `--no-access-log` so access lines do not record raw IPs (`backend/Dockerfile`).

## Rate limit, headers, and CORS

`/api/` allows 60 requests per minute per client. `/api/search` allows 20 per minute per client and `user_id`. Counters are minute buckets in Postgres (`rate_buckets`). The client identity is `CF-Connecting-IP` when Cloudflare set it, otherwise the first `X-Forwarded-For` hop, otherwise the socket peer. `/health` is not under `/api/` and is not limited.

`SecurityHeadersMiddleware` sets HSTS, `nosniff`, `X-Frame-Options: DENY`, a strict referrer policy, a minimal permissions policy, and `Cross-Origin-Opener-Policy: same-origin`. The Vercel app adds the same headers plus a content security policy (`frontend/vercel.json`). CORS allows GET, POST, and OPTIONS, and the `Content-Type` header. Credentials are off because the app does not use cookies.

## Secrets and dependencies

Settings are environment variables read by `backend/app/config.py`. `.env.example` has empty key placeholders. CI runs gitleaks and `pip-audit`. The frontend job runs `npm audit`. Direct Python dependencies are pinned in `backend/requirements.txt`. Dependabot is configured in `.github/dependabot.yml`. `langchain-qdrant` is installed with `--no-deps` because release 1.2.0 declares `qdrant-client<1.16` while the server and client are 1.20.

## Docker

`backend/Dockerfile` uses `python:3.11-slim`, installs packages as root, then runs as uid 10001. The image contains no API keys. `DATA_DIR` points at the copied dataset. The healthcheck calls `/health`.

## Known limits

The company and rep picker is the demo stand-in for authentication. Anyone who can call the API and knows a user id can act as that user. A production deployment would replace that with a session that the server maps to `user_id`.

The body limit trusts `Content-Length` and rejects requests that omit it. It does not re-count a lying length after the handler starts.

Log redaction removes known secret strings. A traceback can still contain a value that was never copied into the settings object. Access logs are disabled rather than hashed.

The sliding rate limit is two minute buckets, not a row per request. Two instances share Postgres, so the limit holds across processes. A burst inside one minute can still exceed the weighted count by a small amount under concurrent upserts.
