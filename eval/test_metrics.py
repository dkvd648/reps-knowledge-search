from eval.__main__ import failed_mode, run_modes
from eval.metrics import citation_hit, percentile, summarize


class _Case:
    def __init__(self, name):
        self.name = name


def test_rerank_off_error_stays_on_its_case():
    def run(case, uid, company_id, *, rerank, thread):
        if not rerank and case.name == "2.3":
            raise TimeoutError("timed out")
        return {"ok": True, "detail": "ok", "hit": True, "total_ms": 10, "rerank_ms": 1, "rerank_path": "fused"}

    first_on, first_off = run_modes(run, _Case("2.3"), "user", "company", 0)
    second_on, second_off = run_modes(run, _Case("2.3b"), "user", "company", 1)
    assert first_on["ok"] is True
    assert first_off["ok"] is False
    assert first_off["detail"] == "timed out"
    assert second_on["ok"] is True
    assert second_off["ok"] is True
    skipped = failed_mode(TimeoutError("timed out"))
    assert skipped["hit"] is None
    assert skipped["total_ms"] is None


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
