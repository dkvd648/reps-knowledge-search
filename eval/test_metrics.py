from eval.metrics import citation_hit, percentile, summarize


def test_percentiles():
    assert percentile([], 0.5) is None
    assert percentile([10], 0.95) == 10
    assert percentile([10, 20, 30, 40], 0.5) == 25


def test_summary_separates_hit_rate_and_latency():
    rows = [
        {"hit": True, "total_ms": 100, "rerank_ms": 20},
        {"hit": False, "total_ms": 300, "rerank_ms": 40},
        {"hit": None, "total_ms": 50, "rerank_ms": None},
    ]
    summary = summarize(rows)
    assert summary["hit_rate"] == 0.5
    assert summary["p50_total_ms"] == 100
    assert citation_hit([{"citation_label": "amproxin_guide.pdf · Page 1"}], "amproxin") is True
    assert citation_hit([{"citation_label": "other"}], "amproxin") is False
