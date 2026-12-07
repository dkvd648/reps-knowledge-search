"""Hybrid retrieval through the LangChain Qdrant retriever."""

import asyncio
import logging
import time
from dataclasses import dataclass

from app.config import Settings, get_settings
from app.filters import build_search_filter, filter_summary
from app.guardrails import BRAND_UNSPECIFIED
from app.payload import RESPONSE_PAYLOAD_FIELDS
from app.scope import UserScope
from app.textutil import snippet

log = logging.getLogger(__name__)


@dataclass
class Hit:
    score: float
    payload: dict

    @property
    def text(self) -> str:
        return str(self.payload.get("text") or "")


@dataclass
class Retrieval:
    hits: list[Hit]
    latency_ms: float
    summary: dict


def retrieval_text(query: str, brand: str | None) -> str:
    """Append the model-selected product so a misspelling still meets the canonical token."""
    if brand and brand != BRAND_UNSPECIFIED:
        return query + "\n" + brand
    return query


def _restrict(document) -> dict:
    payload = {"text": document.page_content}
    for key in RESPONSE_PAYLOAD_FIELDS:
        if key == "text":
            continue
        if key in document.metadata:
            payload[key] = document.metadata.get(key)
    return payload


class HybridSearch:
    def __init__(self, store, settings: Settings | None = None) -> None:
        self.store = store
        self.settings = settings or get_settings()

    async def search(
        self,
        scope: UserScope,
        query: str,
        *,
        brand: str | None,
        intent: str,
        explicit_product: bool = True,
    ) -> Retrieval:
        summary = filter_summary(scope, brand=brand, intent=intent, explicit_product=explicit_product)
        query_filter = build_search_filter(
            scope, brand=brand, intent=intent, explicit_product=explicit_product
        )
        text = retrieval_text(query, brand)
        started = time.perf_counter()

        def _invoke():
            retriever = self.store.as_retriever(
                search_kwargs={"k": self.settings.retrieval_prefetch_limit, "filter": query_filter}
            )
            return retriever.invoke(text)

        documents = await asyncio.to_thread(_invoke)
        latency_ms = (time.perf_counter() - started) * 1000
        hits = [
            Hit(score=float(document.metadata.get("_score") or 0), payload=_restrict(document))
            for document in documents
        ]
        log.info(
            "qdrant query",
            extra={"event": "retrieval", "latency_ms": round(latency_ms, 2), "hits": len(hits)},
        )
        return Retrieval(hits=hits, latency_ms=latency_ms, summary=summary)


def hit_public(hit: Hit, number: int) -> dict:
    payload = hit.payload
    return {
        "n": number,
        "score": hit.score,
        "chunk_id": payload.get("chunk_id"),
        "asset_id": payload.get("asset_id"),
        "asset_title": payload.get("asset_title"),
        "asset_type": payload.get("asset_type"),
        "file_name": payload.get("file_name"),
        "source_name": payload.get("source_name"),
        "source_url": payload.get("source_url"),
        "thumbnail_url": payload.get("thumbnail_url"),
        "page": payload.get("page"),
        "section_title": payload.get("section_title"),
        "table_id": payload.get("table_id"),
        "start_sec": payload.get("start_sec"),
        "end_sec": payload.get("end_sec"),
        "timestamp_label": payload.get("timestamp_label"),
        "speaker": payload.get("speaker"),
        "citation_label": payload.get("citation_label"),
        "snippet": snippet(str(payload.get("text") or "")),
        "text": payload.get("text") or "",
        "chunk_type": payload.get("chunk_type"),
        "products": payload.get("products") or [],
        "play_titles": payload.get("play_titles") or [],
        "prev_chunk_id": payload.get("prev_chunk_id"),
        "next_chunk_id": payload.get("next_chunk_id"),
    }
