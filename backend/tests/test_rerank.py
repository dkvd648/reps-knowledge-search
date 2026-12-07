"""Cohere rerank, the 429/timeout fallback, and fused-order preservation."""

import asyncio

from cohere.errors import TooManyRequestsError

from app.config import Settings
from app.rerank import _with_tables, document_for_rerank, rerank_hits


def hits():
    return [
        {"n": 1, "text": "full body of chunk one", "asset_title": "Alpha", "page": 1, "section_title": "Overview"},
        {"n": 2, "text": "full body of chunk two", "asset_title": "Beta", "timestamp_label": "00:26 - 00:38"},
        {"n": 3, "text": "full body of chunk three", "asset_title": "Gamma", "page": 4},
    ]


def settings(**overrides):
    base = dict(
        cohere_api_key="trial-key",
        cohere_rerank_model="rerank-v5.0-pro",
        cohere_rerank_timeout_seconds=0.05,
        rerank_top_n=2,
        rerank_score_floor=None,
        gemini_model="gemini-3.8-flash",
    )
    base.update(overrides)
    return Settings(**base)


class Item:
    def __init__(self, index, relevance_score):
        self.index = index
        self.relevance_score = relevance_score


class Response:
    def __init__(self, rows):
        self.results = [Item(index, score) for index, score in rows]


class CohereOk:
    def __init__(self):
        self.calls = 0

    async def rerank(self, **kwargs):
        self.calls += 1
        assert kwargs["model"] == "rerank-v5.0-pro"
        assert "full body of chunk one" in kwargs["documents"][0]
        assert "title: Alpha" in kwargs["documents"][0]
        return Response([(2, 0.91), (0, 0.42), (1, 0.05)])


class CohereLimited:
    def __init__(self):
        self.calls = 0

    async def rerank(self, **kwargs):
        self.calls += 1
        raise TooManyRequestsError(body="trial rate limit")


class CohereSlow:
    async def rerank(self, **kwargs):
        await asyncio.sleep(1)
        return Response([(0, 1.0)])


class Gemini:
    def __init__(self, order=None, fail=False):
        self.order = order or [3, 1, 2]
        self.fail = fail
        self.prompt = ""

    def with_structured_output(self, schema):
        return self

    async def ainvoke(self, prompt):
        self.prompt = prompt if isinstance(prompt, str) else str(prompt)
        if self.fail:
            raise RuntimeError("gemini down")
        return {"order": self.order}


async def test_cohere_success_uses_full_text_and_score_floor():
    client = CohereOk()
    outcome = await rerank_hits(
        "dosage",
        hits(),
        settings(rerank_score_floor=0.2),
        cohere=client,
        chat=Gemini(),
    )
    assert client.calls == 1
    assert outcome.path == "cohere"
    assert outcome.model == "rerank-v5.0-pro"
    assert [hit["asset_title"] for hit in outcome.hits] == ["Gamma", "Alpha"]
    assert outcome.hits[0]["rerank_score"] == 0.91
    assert "full body of chunk three" in document_for_rerank(outcome.hits[0])


async def test_rate_limit_falls_through_once():
    client = CohereLimited()
    gemini = Gemini(order=[2, 3, 1])
    outcome = await rerank_hits("cost", hits(), settings(), cohere=client, chat=gemini)
    assert client.calls == 1
    assert outcome.path == "gemini"
    assert outcome.error == "rate limited"
    assert [hit["n"] for hit in outcome.hits] == [2, 3]
    assert "full body of chunk two" in gemini.prompt


async def test_timeout_uses_gemini_then_preserves_order_if_gemini_fails():
    timed = await rerank_hits("speed", hits(), settings(), cohere=CohereSlow(), chat=Gemini(order=[3, 2, 1]))
    assert timed.path == "gemini"
    assert timed.error == "timeout"
    assert [hit["n"] for hit in timed.hits] == [3, 2]

    preserved = await rerank_hits(
        "speed",
        hits(),
        settings(),
        cohere=CohereSlow(),
        chat=Gemini(fail=True),
    )
    assert preserved.path == "fused"
    assert [hit["n"] for hit in preserved.hits] == [1, 2]
    assert "timeout" in (preserved.error or "")


def test_tables_stay_in_the_final_set():
    prose = [
        {"chunk_id": "a", "chunk_type": "section", "text": "intro"},
        {"chunk_id": "b", "chunk_type": "section", "text": "more"},
    ]
    table = {"chunk_id": "t", "chunk_type": "table", "text": "24.5 21.8 11.02"}
    kept = _with_tables(prose, prose + [table], 2)
    assert any(hit["chunk_id"] == "t" for hit in kept)
    assert len(kept) == 2
