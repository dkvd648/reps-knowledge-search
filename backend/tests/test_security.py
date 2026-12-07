"""Client IP, sliding-window 429s, and response headers."""

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from starlette.middleware.cors import CORSMiddleware

from app.main import app as real_app
from app.rate_limit import MemoryBucketStore, client_ip, rejection, retry_after_seconds, window_total
from app.security import SECURITY_HEADERS, SecurityHeadersMiddleware


def test_client_ip_prefers_cloudflare_then_the_first_forwarded_hop():
    assert client_ip("203.0.113.8", "1.1.1.1, 10.1.1.1", "10.0.0.1") == "203.0.113.8"
    assert client_ip(None, "198.51.100.4, 10.1.1.9, 10.1.1.8", "10.0.0.1") == "198.51.100.4"
    assert client_ip("  203.0.113.9  ", None, "10.0.0.1") == "203.0.113.9"
    assert client_ip(None, None, "10.0.0.8") == "10.0.0.8"
    assert client_ip("", "", "10.0.0.8") == "10.0.0.8"


def test_sliding_window_counts_the_overlapping_previous_minute():
    assert window_total(60, 1, 0) == 61
    assert window_total(60, 1, 30) == 31
    assert retry_after_seconds(0, 21, 10, 20) == 60


def _limited_app(ip_limit: int, search_limit: int) -> FastAPI:
    sample = FastAPI()
    sample.state.rate_store = MemoryBucketStore()

    @sample.middleware("http")
    async def limit(request, call_next):
        blocked = await rejection(request, ip_limit=ip_limit, search_limit=search_limit)
        if blocked is not None:
            return blocked
        return await call_next(request)

    sample.add_middleware(SecurityHeadersMiddleware)

    @sample.get("/health")
    async def health():
        return {"status": "ok"}

    @sample.get("/api/companies")
    async def companies():
        return []

    @sample.post("/api/search")
    async def search():
        return {"ok": True}

    @sample.get("/api/stream")
    async def stream():
        async def chunks():
            yield "token-a"
            yield "token-b"

        return StreamingResponse(chunks(), media_type="text/event-stream")

    return sample


def test_health_is_exempt_and_api_returns_retry_after():
    client = TestClient(_limited_app(ip_limit=2, search_limit=20))
    for _ in range(5):
        assert client.get("/health").status_code == 200
    shared = {"CF-Connecting-IP": "203.0.113.5", "X-Forwarded-For": "10.1.1.1, 10.1.1.2"}
    assert client.get("/api/companies", headers=shared).status_code == 200
    rotating = {"CF-Connecting-IP": "203.0.113.5", "X-Forwarded-For": "10.9.9.9, 10.8.8.8"}
    assert client.get("/api/companies", headers=rotating).status_code == 200
    blocked = client.get("/api/companies", headers={"CF-Connecting-IP": "203.0.113.5"})
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "60"
    assert blocked.headers["x-content-type-options"] == "nosniff"
    assert blocked.headers["x-frame-options"] == "DENY"
    assert blocked.json()["detail"] == "Rate limit exceeded"
    other = client.get("/api/companies", headers={"X-Forwarded-For": "198.51.100.20, 10.1.1.1"})
    assert other.status_code == 200


def test_limiter_debug_log_hashes_the_address():
    client = TestClient(_limited_app(ip_limit=60, search_limit=20))
    import logging

    from app.rate_limit import key_hash

    address = "203.0.113.44"
    logger = logging.getLogger("app.rate_limit")
    logger.setLevel(logging.DEBUG)
    records: list[logging.LogRecord] = []

    class Grab(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = Grab()
    logger.addHandler(handler)
    try:
        assert client.get("/api/companies", headers={"CF-Connecting-IP": address}).status_code == 200
    finally:
        logger.removeHandler(handler)
    messages = " ".join(record.getMessage() for record in records)
    assert address not in messages
    assert key_hash(address) in messages


def test_search_limit_is_per_ip_and_user():
    client = TestClient(_limited_app(ip_limit=60, search_limit=1))
    headers = {"X-Forwarded-For": "203.0.113.7"}
    first = client.post("/api/search", json={"user_id": "aaron"}, headers=headers)
    assert first.status_code == 200
    other_user = client.post("/api/search", json={"user_id": "belinda"}, headers=headers)
    assert other_user.status_code == 200
    again = client.post("/api/search", json={"user_id": "aaron"}, headers=headers)
    assert again.status_code == 429
    assert int(again.headers["retry-after"]) >= 1


def test_security_headers_survive_a_stream():
    client = TestClient(_limited_app(ip_limit=60, search_limit=20))
    response = client.get("/api/stream")
    assert response.status_code == 200
    assert response.text == "token-atoken-b"
    for name, value in SECURITY_HEADERS.items():
        assert response.headers[name] == value


def test_real_app_cors_and_security_middleware():
    cors = [item for item in real_app.user_middleware if item.cls is CORSMiddleware]
    assert len(cors) == 1
    assert cors[0].kwargs["allow_credentials"] is False
    assert cors[0].kwargs["allow_methods"] == ["GET", "POST", "OPTIONS"]
    assert cors[0].kwargs["allow_headers"] == ["Content-Type"]
    assert any(item.cls is SecurityHeadersMiddleware for item in real_app.user_middleware)


def test_fixed_clock_window_is_pure():
    moment = datetime(2026, 6, 1, 12, 0, 30, tzinfo=timezone.utc)
    store = MemoryBucketStore()

    async def once():
        from app.rate_limit import consume

        return await consume(store, "ip:203.0.113.5", 1, moment)

    import asyncio

    allowed, retry = asyncio.run(once())
    assert allowed is True and retry == 0
    allowed, retry = asyncio.run(once())
    assert allowed is False
    assert retry == 60
