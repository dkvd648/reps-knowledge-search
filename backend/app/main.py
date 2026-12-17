"""FastAPI application. Scope is loaded from Postgres. Search streams a LangGraph run."""

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from qdrant_client import QdrantClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import dispose_db, get_db, get_session_factory, init_db
from app.decision import DecisionService
from app.graphs.query_graph import build_query_graph
from app.guardrails import SEARCH_TIMEOUT_MESSAGE
from app.identity import list_companies, list_users, load_desk, load_scope, load_scope_by_username
from app.llm import build_chat, build_embeddings
from app.logging_config import setup_logging, trace_id_var
from app.models import AnswerFeedback, SearchTrace
from app.qdrant_store import QdrantStore
from app.rate_limit import rejection
from app.security import BodyLimitMiddleware, SecurityHeadersMiddleware
from app.retrieval import HybridSearch
from app.schemas import FeedbackIn, SearchIn
from app.scope import ScopeError, require_company, scope_to_dict
from app.stream import sse, stream_graph

log = logging.getLogger(__name__)
settings = get_settings()


class Deps:
    def __init__(self, settings, decisions, retriever, chat) -> None:
        self.settings = settings
        self.decisions = decisions
        self.retriever = retriever
        self.chat = chat


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(settings.log_level)
    await init_db()
    qdrant = QdrantStore(settings)
    await qdrant.ensure()
    chat = build_chat(settings) if settings.llm_ready() else None
    retriever = None
    sync_client = None
    if settings.gemini_api_key:
        from langchain_qdrant import FastEmbedSparse

        from app.decision import GeminiFallback
        from app.vectorstore import build_vector_store

        sync_client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key or None,
            timeout=settings.qdrant_timeout_seconds,
        )
        store = build_vector_store(
            sync_client,
            build_embeddings(settings),
            FastEmbedSparse(model_name="Qdrant/bm25"),
            settings,
        )
        retriever = HybridSearch(store, settings)
        decisions = DecisionService(settings, gemini=GeminiFallback(settings, chat))
    else:
        decisions = DecisionService(settings)
    reranker = None
    if settings.cohere_api_key:
        import cohere

        reranker = cohere.AsyncClientV2(
            api_key=settings.cohere_api_key,
            timeout=settings.cohere_rerank_timeout_seconds,
            max_retries=0,
        )
    deps = Deps(settings, decisions, retriever, chat)
    deps.reranker = reranker
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    async with AsyncPostgresSaver.from_conn_string(settings.checkpoint_url()) as checkpointer:
        await checkpointer.setup()
        app.state.graph = build_query_graph(deps, checkpointer=checkpointer)
        app.state.qdrant = qdrant
        yield
    if reranker is not None and hasattr(reranker, "close"):
        closer = reranker.close()
        if hasattr(closer, "__await__"):
            await closer
    await qdrant.close()
    if sync_client is not None:
        sync_client.close()
    await dispose_db()


app = FastAPI(title="Reps knowledge search", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["http://localhost:8080"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
    expose_headers=["X-Trace-Id", "Retry-After"],
)


@app.middleware("http")
async def trace_and_limit(request: Request, call_next):
    trace_id = uuid.uuid4().hex
    token = trace_id_var.set(trace_id)
    blocked = await rejection(
        request,
        ip_limit=settings.rate_limit_per_minute,
        search_limit=settings.search_rate_limit_per_minute,
    )
    if blocked is not None:
        trace_id_var.reset(token)
        blocked.headers["X-Trace-Id"] = trace_id
        return blocked
    try:
        response = await call_next(request)
    finally:
        trace_id_var.reset(token)
    response.headers["X-Trace-Id"] = trace_id
    return response


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    log.exception("unhandled error", extra={"event": "error"})
    return JSONResponse(
        {"detail": "Something went wrong.", "trace_id": trace_id_var.get()},
        status_code=500,
    )


# Outermost, so 429s and streamed search responses both receive the headers.
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_body_bytes)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    factory = get_session_factory()
    try:
        async with factory() as session:
            await session.execute(text("SELECT 1"))
        qdrant: QdrantStore = app.state.qdrant
        if not await qdrant.ready():
            raise RuntimeError("qdrant not ready")
    except Exception as exc:  # noqa: BLE001
        log.warning("ready check failed", extra={"event": "ready"})
        return JSONResponse({"status": "unavailable", "detail": str(exc)}, status_code=503)
    return {"status": "ready"}


@app.get("/")
async def root():
    return {"service": "reps-search", "health": "/health", "ready": "/ready"}


@app.get("/api/companies")
async def companies(session: AsyncSession = Depends(get_db)):
    return await list_companies(session)


@app.get("/api/companies/{company_id}/users")
async def company_users(
    company_id: str = Path(min_length=1, max_length=64),
    session: AsyncSession = Depends(get_db),
):
    return await list_users(session, company_id)


@app.get("/api/companies/{company_id}/users/{user_id}/desk")
async def user_desk(
    company_id: str = Path(min_length=1, max_length=64),
    user_id: str = Path(min_length=1, max_length=64),
    session: AsyncSession = Depends(get_db),
):
    desk = await load_desk(session, company_id, user_id)
    if desk is None:
        raise HTTPException(404, "User not found")
    return desk


@app.get("/api/users/by-username/{username}")
async def user_by_username(
    username: str = Path(min_length=1, max_length=200),
    session: AsyncSession = Depends(get_db),
):
    try:
        scope = await load_scope_by_username(session, username)
    except ScopeError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return scope_to_dict(scope)


def _thread_id(raw: str | None) -> str:
    if raw is None or raw.strip() == "":
        return uuid.uuid4().hex
    value = raw.strip()
    if ":" in value or len(value) > 80 or any(character.isspace() for character in value):
        raise HTTPException(400, "Invalid thread_id")
    return value


@app.post("/api/search")
async def search(body: SearchIn, session: AsyncSession = Depends(get_db)):
    try:
        scope = await load_scope(session, body.user_id)
        require_company(scope, body.company_id)
    except ScopeError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    thread_id = _thread_id(body.thread_id)
    graph_input = {
        "user_id": scope.user_id,
        "thread_id": thread_id,
        "query": body.query,
        "scope": scope_to_dict(scope),
        "rerank": body.rerank,
    }
    config = {"configurable": {"thread_id": f"{scope.user_id}:{thread_id}"}}
    trace_events: list[dict] = []
    current_trace = trace_id_var.get()

    async def generate(trace_id: str = current_trace):
        token = trace_id_var.set(trace_id)
        started = time.perf_counter()
        budget = settings.request_timeout_seconds
        timed_out = False
        try:
            async for event in stream_graph(
                app.state.graph,
                graph_input,
                config,
                deadline=budget,
            ):
                if event["event"] == "trace":
                    trace_events.append(event["data"])
                if (
                    event["event"] == "error"
                    and (event.get("data") or {}).get("message") == SEARCH_TIMEOUT_MESSAGE
                ):
                    timed_out = True
                yield sse(event["event"], event["data"])
            if timed_out:
                return

            async def save_trace() -> None:
                factory = get_session_factory()
                async with factory() as save_session:
                    save_session.add(
                        SearchTrace(
                            id=trace_id,
                            user_id=scope.user_id,
                            company_id=scope.company_id,
                            query=body.query,
                            events=trace_events,
                        )
                    )
                    await save_session.commit()

            remaining = budget - (time.perf_counter() - started)
            if remaining <= 0:
                yield sse("error", {"message": SEARCH_TIMEOUT_MESSAGE})
                return
            try:
                await asyncio.wait_for(save_trace(), remaining)
            except TimeoutError:
                yield sse("error", {"message": SEARCH_TIMEOUT_MESSAGE})
        finally:
            trace_id_var.reset(token)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Trace-Id": current_trace},
    )


@app.get("/api/traces/{trace_id}")
async def get_trace(
    trace_id: str = Path(min_length=1, max_length=64),
    user_id: str = Query(min_length=1, max_length=64),
    company_id: str = Query(min_length=1, max_length=64),
    session: AsyncSession = Depends(get_db),
):
    try:
        scope = await load_scope(session, user_id)
        require_company(scope, company_id)
    except ScopeError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    row = await session.get(SearchTrace, trace_id)
    if row is None or row.user_id != scope.user_id or row.company_id != scope.company_id:
        raise HTTPException(404, "Trace not found")
    return {"trace_id": row.id, "query": row.query, "events": row.events}


@app.post("/api/feedback")
async def feedback(body: FeedbackIn, session: AsyncSession = Depends(get_db)):
    if body.vote not in {"up", "down"}:
        raise HTTPException(400, "Vote must be up or down")
    try:
        scope = await load_scope(session, body.user_id)
        require_company(scope, body.company_id)
    except ScopeError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    row = await session.get(SearchTrace, body.trace_id)
    if row is None or row.user_id != scope.user_id or row.company_id != scope.company_id:
        raise HTTPException(404, "Trace not found")
    session.add(
        AnswerFeedback(trace_id=body.trace_id, user_id=body.user_id, vote=body.vote, correction=body.correction)
    )
    await session.commit()
    return {"status": "stored"}


def _mount_files() -> None:
    raw = settings.raw_path
    assets = settings.assets_path
    if raw.is_dir():
        app.mount("/files/raw", StaticFiles(directory=str(raw)), name="raw")
    if assets.is_dir():
        app.mount("/files/assets", StaticFiles(directory=str(assets)), name="assets")


_mount_files()


def serve() -> None:
    """Start the API. Used by `python main.py` and `python -m app.py`."""
    import os
    import sys

    import uvicorn

    # psycopg async rejects the Windows Proactor loop that uvicorn selects.
    loop = "asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto"
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        access_log=False,
        loop=loop,
    )
