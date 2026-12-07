"""503 backoff, 429 fallback, and paced embed retries."""

import pytest

from app.gemini_retry import GeminiQuotaError, embed_with_pace, generate_with_backoff, status_code


class Coded(Exception):
    def __init__(self, code: int) -> None:
        self.code = code
        super().__init__("status")


class Wrapped(Exception):
    pass


def test_status_code_walks_the_cause_chain():
    try:
        raise Coded(429)
    except Coded as original:
        wrapped = Wrapped()
        wrapped.__cause__ = original
    assert status_code(wrapped) == 429
    assert status_code(Coded(503)) == 503
    assert status_code(RuntimeError("no code")) is None


async def test_503_retries_three_times_within_eight_seconds():
    calls = {"n": 0}
    slept: list[float] = []

    async def stream_once(model: str | None) -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise Coded(503)
        return "ok"

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    text, used = await generate_with_backoff(stream_once, fallback_model="", sleep=sleep)
    assert text == "ok"
    assert used is None
    assert calls["n"] == 3
    assert slept == [2.0, 6.0]
    assert sum(slept) == 8.0


async def test_503_stops_after_three_failures():
    async def stream_once(model: str | None) -> str:
        raise Coded(503)

    async def sleep(seconds: float) -> None:
        return None

    with pytest.raises(Coded):
        await generate_with_backoff(stream_once, fallback_model="gemini-3.5-flash", sleep=sleep)


async def test_429_without_fallback_does_not_retry():
    calls = {"n": 0}

    async def stream_once(model: str | None) -> str:
        calls["n"] += 1
        raise Coded(429)

    async def sleep(seconds: float) -> None:
        raise AssertionError("429 must not sleep")

    with pytest.raises(GeminiQuotaError) as caught:
        await generate_with_backoff(stream_once, fallback_model="", sleep=sleep)
    assert calls["n"] == 1
    assert "No GEMINI_FALLBACK_MODEL" in caught.value.message


async def test_429_switches_to_fallback_once():
    seen: list[str | None] = []

    async def stream_once(model: str | None) -> str:
        seen.append(model)
        if model is None:
            raise Coded(429)
        return "from fallback"

    async def sleep(seconds: float) -> None:
        raise AssertionError("fallback switch must not backoff")

    text, used = await generate_with_backoff(
        stream_once, fallback_model="gemini-3.5-flash", sleep=sleep
    )
    assert text == "from fallback"
    assert used == "gemini-3.5-flash"
    assert seen == [None, "gemini-3.5-flash"]


async def test_429_on_fallback_stops_immediately():
    calls = {"n": 0}

    async def stream_once(model: str | None) -> str:
        calls["n"] += 1
        raise Coded(429)

    async def sleep(seconds: float) -> None:
        raise AssertionError("quota errors are not retried")

    with pytest.raises(GeminiQuotaError) as caught:
        await generate_with_backoff(stream_once, fallback_model="gemini-3.5-flash", sleep=sleep)
    assert calls["n"] == 2
    assert "fallback model" in caught.value.message


async def test_embed_paces_and_retries_429():
    calls = {"n": 0}
    slept: list[float] = []

    def embed_query(text: str, *, task_type: str, title: str | None) -> list[float]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise Coded(429)
        assert task_type == "RETRIEVAL_DOCUMENT"
        assert title == "Guide"
        return [0.1, 0.2]

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    vector = await embed_with_pace(
        embed_query,
        "chunk",
        "Guide",
        sleep=sleep,
        pace_seconds=0.25,
        retry_limit=4,
    )
    assert vector == [0.1, 0.2]
    assert calls["n"] == 2
    assert slept == [1.0, 0.25]
