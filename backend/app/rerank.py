"""Cohere Rerank v2, then a Gemini listwise fallback, then the fused order.

The Cohere client is constructed with max_retries=0. HTTP 429 falls through
immediately so a trial key is not hammered.
"""

import asyncio
import time
from dataclasses import dataclass

from app.config import Settings
from app.prompts import RERANK_SCHEMA


@dataclass
class RerankOutcome:
    hits: list[dict]
    path: str
    latency_ms: float
    model: str | None
    error: str | None = None


def document_for_rerank(hit: dict) -> str:
    """Full chunk text plus the fields Cohere should see. Not a routing decision."""
    lines: list[str] = []
    title = hit.get("asset_title") or hit.get("citation_label")
    if title:
        lines.append(f"title: {title}")
    if hit.get("section_title"):
        lines.append(f"section: {hit['section_title']}")
    if hit.get("page") is not None:
        lines.append(f"page: {hit['page']}")
    if hit.get("timestamp_label"):
        lines.append(f"timestamp: {hit['timestamp_label']}")
    products = hit.get("products") or []
    if products:
        lines.append("products: " + ", ".join(str(item) for item in products))
    lines.append(str(hit.get("text") or ""))
    return "\n".join(lines)


def _rate_limited(exc: BaseException) -> bool:
    return getattr(exc, "status_code", None) == 429


def _with_kept(chosen: list[dict], pool: list[dict], top_n: int) -> list[dict]:
    """Keep comparison tables and the rep's own submissions in the final set."""
    chosen_ids = {hit.get("chunk_id") for hit in chosen}
    extras = [
        hit
        for hit in pool
        if hit.get("chunk_id") not in chosen_ids
        and (hit.get("chunk_type") == "table" or hit.get("visibility") == "private")
    ]
    if not extras:
        return chosen
    extra = extras[:2]
    base = chosen[: max(1, top_n - len(extra))]
    merged = base + extra
    seen: set[str] = set()
    unique: list[dict] = []
    for hit in merged:
        key = str(hit.get("chunk_id"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(hit)
    return unique


def _trim(hits: list[dict], top_n: int, floor: float | None) -> tuple[list[dict], str | None]:
    ordered = list(hits)
    if floor is not None:
        kept = [hit for hit in ordered if float(hit.get("rerank_score") or 0) >= floor]
        if not kept:
            return [], "score floor removed every candidate"
        ordered = kept
    return ordered[:top_n], None


def _by_numbers(hits: list[dict], numbers: list[int], top_n: int) -> list[dict]:
    by_number = {hit["n"]: hit for hit in hits}
    picked: list[dict] = []
    seen: set[int] = set()
    for number in numbers:
        if not isinstance(number, int) or number in seen:
            continue
        hit = by_number.get(number)
        if hit is None:
            continue
        seen.add(number)
        picked.append(dict(hit))
        if len(picked) >= top_n:
            break
    return picked


async def _gemini_order(chat, query: str, hits: list[dict]) -> list[int]:
    blocks = [f"[{hit['n']}]\n{document_for_rerank(hit)}" for hit in hits]
    prompt = (
        "Rank these sources for the question. Return the source numbers, most relevant first. "
        "Use only the numbers in brackets.\n"
        f"Question: {query}\n\n" + "\n\n".join(blocks)
    )
    structured = chat.with_structured_output(RERANK_SCHEMA)
    ranked = await structured.ainvoke(prompt)
    order = ranked.get("order") if isinstance(ranked, dict) else []
    return [number for number in order if isinstance(number, int)]


async def rerank_hits(
    query: str,
    hits: list[dict],
    settings: Settings,
    *,
    cohere=None,
    chat=None,
    enabled: bool = True,
) -> RerankOutcome:
    fused = [dict(hit) for hit in hits]
    top_n = max(1, settings.rerank_top_n)
    if len(fused) <= 1 or not enabled:
        return RerankOutcome(fused[:top_n], "skipped" if not enabled else "fused", 0.0, None)
    started = time.perf_counter()
    cohere_error = None
    if cohere is not None and settings.cohere_api_key:
        documents = [document_for_rerank(hit) for hit in fused]
        try:
            response = await asyncio.wait_for(
                cohere.rerank(
                    model=settings.cohere_rerank_model,
                    query=query,
                    documents=documents,
                    top_n=len(documents),
                ),
                timeout=settings.cohere_rerank_timeout_seconds,
            )
            ordered: list[dict] = []
            for item in response.results:
                index = int(item.index)
                if index < 0 or index >= len(fused):
                    continue
                chosen = dict(fused[index])
                chosen["rerank_score"] = float(item.relevance_score)
                ordered.append(chosen)
            kept, floor_note = _trim(ordered, top_n, settings.rerank_score_floor)
            elapsed = (time.perf_counter() - started) * 1000
            if floor_note:
                return RerankOutcome(
                    _with_kept(fused[:top_n], fused, top_n),
                    "fused",
                    elapsed,
                    settings.cohere_rerank_model,
                    floor_note,
                )
            if kept:
                return RerankOutcome(_with_kept(kept, ordered, top_n), "cohere", elapsed, settings.cohere_rerank_model)
            cohere_error = "empty cohere result"
        except asyncio.TimeoutError:
            cohere_error = "timeout"
        except Exception as exc:  # noqa: BLE001 — one failure, including 429, goes to Gemini
            cohere_error = "rate limited" if _rate_limited(exc) else type(exc).__name__
    if chat is not None:
        try:
            numbers = await _gemini_order(chat, query, fused)
            picked = _by_numbers(fused, numbers, top_n)
            elapsed = (time.perf_counter() - started) * 1000
            if picked:
                return RerankOutcome(_with_kept(picked, fused, top_n), "gemini", elapsed, settings.gemini_model, cohere_error)
        except Exception as exc:  # noqa: BLE001
            cohere_error = f"{cohere_error}; gemini {type(exc).__name__}" if cohere_error else type(exc).__name__
    elapsed = (time.perf_counter() - started) * 1000
    return RerankOutcome(_with_kept(fused[:top_n], fused, top_n), "fused", elapsed, None, cohere_error)
