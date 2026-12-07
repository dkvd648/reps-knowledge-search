"""Full Qdrant payload. Search answers and citations read only this object.

Bookkeeping fields are stored so ingest can skip unchanged vectors by id.
The hot query asks Qdrant for RESPONSE_PAYLOAD_FIELDS only.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from app.chunking import ChunkDraft
from app.textutil import content_hash, file_stem, point_id, token_count

# Fetched on the query path. Enough to ground an answer and render a citation card.
RESPONSE_PAYLOAD_FIELDS: tuple[str, ...] = (
    "chunk_id",
    "text",
    "asset_id",
    "asset_title",
    "asset_type",
    "file_name",
    "source_name",
    "source_url",
    "thumbnail_url",
    "page",
    "section_title",
    "table_id",
    "start_sec",
    "end_sec",
    "timestamp_label",
    "speaker",
    "citation_label",
    "play_ids",
    "play_titles",
    "products",
    "company_id",
    "company_name",
    "owner_user_id",
    "owner_display_name",
    "visibility",
    "rep_id",
    "prompt_id",
    "prompt_title",
    "prompt_type",
    "submission_id",
    "feedback_id",
    "prev_chunk_id",
    "next_chunk_id",
    "chunk_type",
    "chunk_index",
    "tags",
)

# Stored, indexed only when we filter, but omitted from query payloads to keep the hot path small.
BOOKKEEPING_FIELDS: tuple[str, ...] = (
    "language",
    "token_count",
    "created_at",
    "ingested_at",
    "content_hash",
    "embedding_model",
    "char_count",
)


@dataclass
class ChunkMeta:
    asset_id: str
    asset_title: str
    asset_type: str
    file_name: str
    source_name: str
    source_url: str
    thumbnail_url: str | None
    company_id: str
    company_name: str
    visibility: str
    play_ids: list[str]
    play_titles: list[str]
    products: list[str]
    rep_id: str | None
    prompt_title: str | None
    prompt_type: str | None
    owner_user_id: str | None
    owner_display_name: str | None
    submission_id: str | None
    feedback_id: str | None
    created_at: str
    embedding_model: str
    language: str = "en"


def citation_label(meta: ChunkMeta, draft: ChunkDraft) -> str:
    parts = [meta.source_name or meta.file_name or meta.asset_title]
    if draft.page:
        parts.append(f"Page {draft.page}")
    if draft.section_title and draft.section_title != f"Page {draft.page}":
        parts.append(draft.section_title)
    if draft.table_id:
        parts.append(draft.table_id)
    if draft.timestamp_label:
        parts.append(draft.timestamp_label)
    return " · ".join(parts)


def build_payload(meta: ChunkMeta, draft: ChunkDraft, *, ingested_at: str | None = None) -> dict:
    """Private chunks never carry play_ids, so a teammate's play filter cannot see them."""
    visibility = meta.visibility
    if visibility == "private":
        play_ids: list[str] = []
        play_titles: list[str] = []
        if not meta.owner_user_id:
            raise ValueError(f"Private chunk {meta.asset_id}:{draft.locator} has no owner")
    else:
        play_ids = list(meta.play_ids)
        play_titles = list(meta.play_titles)
        if visibility != "shared":
            raise ValueError(f"Unknown visibility {visibility}")

    chunk_key = point_id(meta.asset_id, draft.locator)
    prev_id = point_id(meta.asset_id, draft.prev_locator) if draft.prev_locator else None
    next_id = point_id(meta.asset_id, draft.next_locator) if draft.next_locator else None
    now = ingested_at or datetime.now(timezone.utc).isoformat()
    text = draft.text.strip()
    payload: dict = {
        "chunk_id": chunk_key,
        "text": text,
        "asset_id": meta.asset_id,
        "asset_title": meta.asset_title,
        "asset_type": meta.asset_type,
        "file_name": meta.file_name,
        "source_name": meta.source_name,
        "source_url": meta.source_url,
        "thumbnail_url": meta.thumbnail_url,
        "page": draft.page,
        "section_title": draft.section_title,
        "table_id": draft.table_id,
        "start_sec": draft.start_sec,
        "end_sec": draft.end_sec,
        "timestamp_label": draft.timestamp_label,
        "speaker": draft.speaker,
        "citation_label": citation_label(meta, draft),
        "play_ids": play_ids,
        "play_titles": play_titles,
        "products": list(meta.products),
        "company_id": meta.company_id,
        "company_name": meta.company_name,
        "owner_user_id": meta.owner_user_id if visibility == "private" else None,
        "owner_display_name": meta.owner_display_name if visibility == "private" else None,
        "visibility": visibility,
        "rep_id": meta.rep_id,
        "prompt_id": meta.rep_id,
        "prompt_title": meta.prompt_title,
        "prompt_type": meta.prompt_type,
        "submission_id": meta.submission_id,
        "feedback_id": meta.feedback_id,
        "prev_chunk_id": prev_id,
        "next_chunk_id": next_id,
        "chunk_type": draft.chunk_type,
        "chunk_index": draft.chunk_index,
        "tags": list(draft.tags),
        "language": meta.language,
        "token_count": token_count(text),
        "char_count": len(text),
        "created_at": meta.created_at,
        "ingested_at": now,
        "content_hash": content_hash(text),
        "embedding_model": meta.embedding_model,
    }
    return payload


def raw_source_name(raw_names: set[str], file_name: str) -> str | None:
    stem = file_stem(file_name)
    for ext in (".pdf", ".png", ".jpg", ".jpeg", ".webp"):
        candidate = stem + ext
        if candidate in raw_names:
            return candidate
    return None


def source_url_for(file_name: str, raw_name: str | None) -> str:
    if raw_name:
        return f"/files/raw/{raw_name}"
    return f"/files/assets/{file_name}"
