"""Ingest graph: parse -> chunk -> embed -> upsert -> record.

Relational rows come from LangChain's CSVLoader. Asset JSON is loaded by the
structure-aware loaders. Unchanged chunks are skipped by content_hash.
"""

import argparse
import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.documents import Document
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from typing_extensions import TypedDict

from app.catalog import THUMBNAILS, merge_labels, products_for_file, products_for_play
from app.chunk_docs import enrich_documents
from app.config import get_settings
from app.db import dispose_db, get_session_factory, init_db
from app.gemini_retry import embed_with_pace
from app.loaders import load_asset_documents, load_csv_documents
from app.logging_config import setup_logging
from app.models import Asset, Company, Feedback, IngestRun, Play, PlayAssignment, Rep, Submission, User
from app.payload import raw_source_name, source_url_for
from app.qdrant_store import QdrantStore
from app.textutil import file_stem

log = logging.getLogger(__name__)

CSV_NAMES = {
    "users": "BigSpring_takehome_data - users.csv",
    "plays": "BigSpring_takehome_data - play.csv",
    "assignments": "BigSpring_takehome_data - play_assignment.csv",
    "reps": "BigSpring_takehome_data - rep.csv",
    "submissions": "BigSpring_takehome_data - submission.csv",
    "feedback": "BigSpring_takehome_data - feedback.csv",
    "assets": "BigSpring_takehome_data - asset.csv",
}
COMPANY_FILE = "BigSpring_takehome_data - comapny.json"


class IngestState(TypedDict, total=False):
    documents: list
    contexts: dict
    rows: dict
    stats: dict
    embedded: list


def _parse_dt(value: str | None):
    if not value or not str(value).strip():
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _parse_bool(value: str | None) -> bool:
    return str(value or "").strip().upper() == "TRUE"


def _rows(documents: list[Document]) -> list[dict]:
    return [dict(document.metadata) for document in documents]


def parse_dataset(data_dir: Path) -> tuple[dict[str, list[dict]], list[Document], dict[str, dict]]:
    database = data_dir / "database"
    assets_dir = data_dir / "assets"
    raw_dir = data_dir / "raw_assets"
    raw_names = {path.name for path in raw_dir.iterdir()} if raw_dir.is_dir() else set()
    companies = json.loads((database / COMPANY_FILE).read_text(encoding="utf-8"))["companies"]
    tables = {name: _rows(load_csv_documents(database / filename)) for name, filename in CSV_NAMES.items()}
    company_name = {row["id"]: row["name"] for row in companies}
    plays = {row["id"]: row for row in tables["plays"]}
    users = {row["id"]: row for row in tables["users"]}
    reps_by_asset: dict[str, list[dict]] = {}
    for rep in tables["reps"]:
        if rep.get("asset_id"):
            reps_by_asset.setdefault(rep["asset_id"], []).append(rep)
    submissions_by_asset = {row["asset_id"]: row for row in tables["submissions"] if row.get("asset_id")}
    feedback_by_submission = {row["submission_id"]: row for row in tables["feedback"]}
    documents: list[Document] = []
    contexts: dict[str, dict] = {}
    for asset in tables["assets"]:
        path = assets_dir / asset["file_name"]
        if not path.is_file():
            continue
        submission = submissions_by_asset.get(asset["id"])
        loaded = load_asset_documents(
            path, asset_id=asset["id"], file_name=asset["file_name"], asset_type=asset["type"]
        )
        rep = (reps_by_asset.get(asset["id"]) or [None])[0]
        play = plays.get(rep["play_id"]) if rep else None
        if submission:
            rep = next((item for item in tables["reps"] if item["id"] == submission.get("rep_id")), rep)
            play = plays.get(rep["play_id"]) if rep else play
            owner = users.get(submission["user_id"])
            visibility = "private"
            asset_type = "submission"
            play_ids: list[str] = []
            play_titles: list[str] = []
            owner_id = submission["user_id"]
            owner_name = owner["display_name"] if owner else None
            submission_id = submission["id"]
        else:
            visibility = "shared"
            asset_type = asset["type"]
            play_ids = [rep["play_id"]] if rep and play and play["company_id"] == asset["company_id"] else []
            play_titles = [play["title"]] if play_ids and play else []
            owner_id = None
            owner_name = None
            submission_id = None
        if visibility == "shared" and not play_ids:
            continue
        if visibility == "private" and not owner_id:
            continue
        products = merge_labels(
            products_for_file(asset["file_name"]),
            products_for_play(play["id"]) if play else [],
        )
        raw_name = raw_source_name(raw_names, asset["file_name"])
        thumb = THUMBNAILS.get(asset["file_name"])
        thumb_url = f"/files/raw/{thumb}" if thumb and thumb in raw_names else None
        title = (rep or {}).get("prompt_title") or file_stem(asset["file_name"])
        contexts[asset["id"]] = {
            "asset_title": title,
            "asset_type": asset_type,
            "file_name": asset["file_name"],
            "source_name": raw_name or asset["file_name"],
            "source_url": source_url_for(asset["file_name"], raw_name),
            "thumbnail_url": thumb_url,
            "company_id": asset["company_id"],
            "company_name": company_name.get(asset["company_id"], ""),
            "visibility": visibility,
            "play_ids": play_ids,
            "play_titles": play_titles,
            "products": products,
            "rep_id": (rep or {}).get("id"),
            "prompt_title": (rep or {}).get("prompt_title"),
            "prompt_type": (rep or {}).get("prompt_type"),
            "owner_user_id": owner_id,
            "owner_display_name": owner_name,
            "submission_id": submission_id,
            "feedback_id": None,
            "created_at": asset.get("created_at") or "",
        }
        documents.extend(loaded)
        coach = feedback_by_submission.get(submission_id) if submission_id else None
        if coach and owner_id:
            feedback_asset = f"feedback:{coach['id']}"
            documents.append(
                Document(
                    page_content=f"Coach feedback (score {coach.get('score')}): {coach.get('text') or ''}",
                    metadata={
                        "asset_id": feedback_asset,
                        "file_name": asset["file_name"],
                        "locator": "feedback",
                        "chunk_type": "submission_text",
                        "structure": "text",
                        "tags": [],
                    },
                )
            )
            contexts[feedback_asset] = {
                **contexts[asset["id"]],
                "asset_title": f"Coach feedback · {title}",
                "asset_type": "submission",
                "feedback_id": coach["id"],
                "visibility": "private",
                "play_ids": [],
                "play_titles": [],
                "owner_user_id": owner_id,
            }
    tables["companies"] = companies
    return tables, documents, contexts


async def _upsert(session: AsyncSession, model, rows: list[dict]) -> None:
    if not rows:
        return
    stmt = insert(model).values(rows)
    excluded = stmt.excluded
    updates = {column.name: getattr(excluded, column.name) for column in model.__table__.columns if column.name != "id"}
    await session.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=updates))


async def record_rows(session: AsyncSession, tables: dict[str, list[dict]]) -> dict:
    stats = {"skipped_assignments": 0, "skipped_submissions": 0, "skipped_feedback": 0}
    await _upsert(
        session,
        Company,
        [{"id": row["id"], "name": row["name"], "description": row.get("description") or ""} for row in tables["companies"]],
    )
    await _upsert(
        session,
        User,
        [
            {
                "id": row["id"],
                "username": row["username"],
                "display_name": row["display_name"],
                "role": row.get("role") or "",
                "segment": row.get("segment") or "",
                "created_at": _parse_dt(row.get("created_at")),
                "is_active": _parse_bool(row.get("is_active")),
                "company_id": row["company_id"],
            }
            for row in tables["users"]
            if row.get("company_id")
        ],
    )
    await _upsert(
        session,
        Play,
        [
            {
                "id": row["id"],
                "company_id": row["company_id"],
                "title": row["title"],
                "description": row.get("description") or "",
                "created_at": _parse_dt(row.get("created_at")),
                "is_active": _parse_bool(row.get("is_active")),
            }
            for row in tables["plays"]
        ],
    )
    await _upsert(
        session,
        Asset,
        [
            {
                "id": row["id"],
                "type": row["type"],
                "file_name": row["file_name"],
                "created_at": _parse_dt(row.get("created_at")),
                "company_id": row["company_id"],
            }
            for row in tables["assets"]
        ],
    )
    await session.flush()
    known_users = set((await session.execute(select(User.id))).scalars().all())
    known_plays = set((await session.execute(select(Play.id))).scalars().all())
    known_companies = set((await session.execute(select(Company.id))).scalars().all())
    known_assets = set((await session.execute(select(Asset.id))).scalars().all())
    rep_rows = []
    for row in tables["reps"]:
        if row["play_id"] not in known_plays or row["company_id"] not in known_companies:
            continue
        asset_id = row.get("asset_id") or None
        if asset_id and asset_id not in known_assets:
            asset_id = None
        rep_rows.append(
            {
                "id": row["id"],
                "prompt_text": row.get("prompt_text") or "",
                "prompt_title": row.get("prompt_title") or "",
                "prompt_type": row.get("prompt_type") or "",
                "play_id": row["play_id"],
                "company_id": row["company_id"],
                "asset_id": asset_id,
                "created_at": _parse_dt(row.get("created_at")),
            }
        )
    await _upsert(session, Rep, rep_rows)
    known_reps = {row["id"] for row in rep_rows}
    assignments = []
    for row in tables["assignments"]:
        if row["user_id"] not in known_users or row["play_id"] not in known_plays:
            stats["skipped_assignments"] += 1
            continue
        assignments.append(
            {
                "id": row["id"],
                "user_id": row["user_id"],
                "play_id": row["play_id"],
                "assigned_date": _parse_dt(row.get("assigned_date")),
                "status": row.get("status") or "assigned",
                "completed_at": _parse_dt(row.get("completed_at")),
            }
        )
    await _upsert(session, PlayAssignment, assignments)
    submissions = []
    for row in tables["submissions"]:
        if row["user_id"] not in known_users or row.get("asset_id") not in known_assets:
            stats["skipped_submissions"] += 1
            continue
        if row["company_id"] not in known_companies:
            stats["skipped_submissions"] += 1
            continue
        submissions.append(
            {
                "id": row["id"],
                "user_id": row["user_id"],
                "rep_id": row["rep_id"] if row.get("rep_id") in known_reps else None,
                "source_rep_id": row.get("rep_id") or "",
                "submitted_at": _parse_dt(row.get("submitted_at")),
                "submission_type": row.get("submission_type") or "",
                "asset_id": row["asset_id"],
                "company_id": row["company_id"],
            }
        )
    await _upsert(session, Submission, submissions)
    known_submissions = {row["id"] for row in submissions}
    feedback_rows = []
    for row in tables["feedback"]:
        if row["submission_id"] not in known_submissions or row["company_id"] not in known_companies:
            stats["skipped_feedback"] += 1
            continue
        score = row.get("score")
        feedback_rows.append(
            {
                "id": row["id"],
                "submission_id": row["submission_id"],
                "company_id": row["company_id"],
                "score": int(score) if score not in (None, "") else None,
                "text": row.get("text") or "",
                "created_at": _parse_dt(row.get("created_at")),
            }
        )
    await _upsert(session, Feedback, feedback_rows)
    stats["users"] = len(tables["users"])
    stats["plays"] = len(tables["plays"])
    stats["assignments"] = len(assignments)
    stats["submissions"] = len(submissions)
    stats["feedback"] = len(feedback_rows)
    await session.commit()
    return stats


def build_ingest_graph(settings, store: QdrantStore | None, embeddings, sparse):
    async def parse(state: IngestState) -> dict:
        tables, documents, contexts = await asyncio.to_thread(parse_dataset, settings.data_path)
        return {"rows": tables, "documents": documents, "contexts": contexts, "stats": {"parsed": len(documents)}}

    async def chunk(state: IngestState) -> dict:
        chunks = enrich_documents(state["documents"], state["contexts"], settings.embedding_model)
        return {"documents": chunks, "stats": {**state.get("stats", {}), "chunks": len(chunks)}}

    async def embed(state: IngestState) -> dict:
        if embeddings is None or sparse is None or store is None:
            return {"embedded": [], "stats": {**state.get("stats", {}), "vectors": "skipped"}}
        documents = state["documents"]
        ids = [document.metadata["chunk_id"] for document in documents]
        existing = await store.retrieve(ids)
        embedded = []
        skipped = 0
        for document in documents:
            point_id = document.metadata["chunk_id"]
            current = existing.get(point_id) or {}
            same = (
                current.get("content_hash") == document.metadata.get("content_hash")
                and current.get("embedding_model") == settings.embedding_model
            )
            if same:
                skipped += 1
                if current != {**current, **document.metadata, "text": document.page_content}:
                    payload = {"text": document.page_content, **document.metadata}
                    payload["ingested_at"] = current.get("ingested_at")
                    await store.set_payload(point_id, payload)
                continue
            dense = await embed_with_pace(
                embeddings.embed_query,
                document.page_content,
                document.metadata.get("asset_title"),
                pace_seconds=settings.gemini_embed_pace_seconds,
                retry_limit=settings.gemini_embed_retry_limit,
            )
            sparse_vector = await asyncio.to_thread(sparse.embed_query, document.page_content)
            embedded.append(
                {
                    "id": point_id,
                    "dense": dense,
                    "indices": [int(value) for value in sparse_vector.indices],
                    "values": [float(value) for value in sparse_vector.values],
                    "payload": {"text": document.page_content, **document.metadata},
                }
            )
        return {
            "embedded": embedded,
            "stats": {**state.get("stats", {}), "embedded": len(embedded), "unchanged": skipped},
        }

    async def upsert(state: IngestState) -> dict:
        if store is None:
            return {}
        for point in state.get("embedded") or []:
            await store.upsert(point["id"], point["dense"], point["indices"], point["values"], point["payload"])
        wanted = {document.metadata["chunk_id"] for document in state["documents"]}
        if state.get("stats", {}).get("vectors") != "skipped" and wanted:
            current_ids = set(await store.scroll_ids())
            stale = [point_id for point_id in current_ids if point_id not in wanted]
            await store.delete_ids(stale)
            return {"stats": {**state.get("stats", {}), "pruned": len(stale)}}
        return {}

    async def record(state: IngestState) -> dict:
        factory = get_session_factory()
        async with factory() as session:
            written = await record_rows(session, state["rows"])
            run = IngestRun(
                status="ok",
                finished_at=datetime.now(timezone.utc),
                stats={**state.get("stats", {}), **written},
            )
            session.add(run)
            await session.commit()
        log.info("ingest recorded", extra={"event": "ingest", "hits": written.get("users")})
        return {"stats": {**state.get("stats", {}), **written}}

    graph = StateGraph(IngestState)
    graph.add_node("parse", parse)
    graph.add_node("chunk", chunk)
    graph.add_node("embed", embed)
    graph.add_node("upsert", upsert)
    graph.add_node("record", record)
    graph.add_edge(START, "parse")
    graph.add_edge("parse", "chunk")
    graph.add_edge("chunk", "embed")
    graph.add_edge("embed", "upsert")
    graph.add_edge("upsert", "record")
    graph.add_edge("record", END)
    return graph.compile()


async def run_ingest(*, skip_vectors: bool = False, reset_vectors: bool = False) -> dict:
    settings = get_settings()
    setup_logging(settings.log_level)
    await init_db()
    store = QdrantStore(settings)
    await store.ensure(reset=reset_vectors)
    embeddings = None
    sparse = None
    if not skip_vectors and settings.gemini_api_key:
        from langchain_qdrant import FastEmbedSparse

        from app.llm import build_embeddings

        embeddings = build_embeddings(settings)
        sparse = FastEmbedSparse(model_name="Qdrant/bm25")
    graph = build_ingest_graph(settings, store, embeddings, sparse)
    result = await graph.ainvoke({})
    await store.close()
    await dispose_db()
    return result.get("stats") or {}


def main() -> None:
    parser = argparse.ArgumentParser(description="Load Reps data into Postgres and Qdrant.")
    parser.add_argument("--skip-vectors", action="store_true")
    parser.add_argument("--reset-vectors", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    skip = args.skip_vectors or not settings.gemini_api_key
    if skip and not args.skip_vectors:
        log.warning("GEMINI_API_KEY is empty; loading Postgres only")
    stats = asyncio.run(run_ingest(skip_vectors=skip, reset_vectors=args.reset_vectors))
    print(json.dumps(stats, default=str))


if __name__ == "__main__":
    main()
