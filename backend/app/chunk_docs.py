"""Turn loader documents into fully described chunks. No text splitters."""

from datetime import datetime, timezone

from langchain_core.documents import Document

from app.chunking import ChunkDraft, link_neighbors, overlap_windows
from app.payload import ChunkMeta, build_payload


def _draft(document: Document) -> ChunkDraft:
    meta = document.metadata
    return ChunkDraft(
        locator=str(meta.get("locator") or "chunk"),
        chunk_type=str(meta.get("chunk_type") or "section"),
        text=document.page_content,
        page=meta.get("page"),
        section_title=meta.get("section_title"),
        table_id=meta.get("table_id"),
        start_sec=meta.get("start_sec"),
        end_sec=meta.get("end_sec"),
        timestamp_label=meta.get("timestamp_label"),
        speaker=meta.get("speaker"),
        tags=list(meta.get("tags") or []),
    )


def enrich_documents(documents: list[Document], contexts: dict[str, dict], embedding_model: str) -> list[Document]:
    """Attach the full payload, neighbor ids, and transcript overlap windows."""
    grouped: dict[str, list[Document]] = {}
    for document in documents:
        asset_id = str(document.metadata.get("asset_id") or "")
        grouped.setdefault(asset_id, []).append(document)

    enriched: list[Document] = []
    ingested_at = datetime.now(timezone.utc).isoformat()
    for asset_id, group in grouped.items():
        context = contexts.get(asset_id)
        if context is None:
            continue
        segments = []
        others = []
        for document in group:
            draft = _draft(document)
            if document.metadata.get("structure") == "transcript_segment":
                segments.append(draft)
            else:
                others.append(draft)
        drafts = segments + others
        if segments:
            drafts.extend(overlap_windows(segments))
        link_neighbors(drafts)
        meta = ChunkMeta(
            asset_id=asset_id,
            asset_title=context["asset_title"],
            asset_type=context["asset_type"],
            file_name=context["file_name"],
            source_name=context["source_name"],
            source_url=context["source_url"],
            thumbnail_url=context.get("thumbnail_url"),
            company_id=context["company_id"],
            company_name=context["company_name"],
            visibility=context["visibility"],
            play_ids=list(context.get("play_ids") or []),
            play_titles=list(context.get("play_titles") or []),
            products=list(context.get("products") or []),
            rep_id=context.get("rep_id"),
            prompt_title=context.get("prompt_title"),
            prompt_type=context.get("prompt_type"),
            owner_user_id=context.get("owner_user_id"),
            owner_display_name=context.get("owner_display_name"),
            submission_id=context.get("submission_id"),
            feedback_id=context.get("feedback_id"),
            created_at=context.get("created_at") or ingested_at,
            embedding_model=embedding_model,
        )
        for draft in drafts:
            if not draft.text.strip():
                continue
            payload = build_payload(meta, draft, ingested_at=ingested_at)
            text = payload.pop("text")
            enriched.append(Document(page_content=text, metadata=payload))
    return enriched
