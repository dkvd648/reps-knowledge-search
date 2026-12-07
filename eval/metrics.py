"""Retrieval hit rate and latency percentiles for the eval report."""


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * fraction
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def citation_hit(citations: list[dict], hint: str | None) -> bool | None:
    if not hint:
        return None
    for item in citations:
        blob = " ".join(
            str(item.get(key) or "")
            for key in ("citation_label", "file_name", "source_name", "asset_title")
        )
        if hint in blob:
            return True
    return False


def summarize(rows: list[dict]) -> dict:
    scored = [row for row in rows if row.get("hit") is not None]
    hits = [row for row in scored if row["hit"]]
    totals = [row["total_ms"] for row in rows if row.get("total_ms") is not None]
    rerank = [row["rerank_ms"] for row in rows if row.get("rerank_ms") is not None]
    return {
        "cases": len(rows),
        "hit_rate": (len(hits) / len(scored)) if scored else None,
        "p50_total_ms": percentile(totals, 0.50),
        "p95_total_ms": percentile(totals, 0.95),
        "p50_rerank_ms": percentile(rerank, 0.50),
        "p95_rerank_ms": percentile(rerank, 0.95),
    }
