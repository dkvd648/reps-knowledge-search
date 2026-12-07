"""Sliding-window rate limit stored in Postgres minute buckets.

Client identity, in order:
1. CF-Connecting-IP. Cloudflare sets this and discards any client-supplied copy,
   so it is the visitor address when the request came through Cloudflare.
2. The first X-Forwarded-For entry. That is the original client. Later entries
   on Render are rotating Cloudflare or Render proxy addresses, so they are not
   used as the bucket key.
3. The socket peer (request.client) when neither header is present.

The window is the current minute plus the part of the previous minute that
is still inside the last 60 seconds. Each check upserts the current minute
so the counter survives restarts and is shared by every instance.
"""

import hashlib
import json
import logging
import math
from datetime import datetime, timezone

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import RateBucket

log = logging.getLogger(__name__)
WINDOW_SECONDS = 60


def _strip(value: str) -> str:
    start = 0
    end = len(value)
    while start < end and value[start] in " \t":
        start += 1
    while end > start and value[end - 1] in " \t":
        end -= 1
    return value[start:end]


def client_ip(connecting_ip: str | None, forwarded_for: str | None, peer: str | None) -> str:
    """CF-Connecting-IP, else the first X-Forwarded-For hop, else the socket peer."""
    direct = _strip(connecting_ip or "")
    if direct:
        return direct
    if forwarded_for:
        parts = [_strip(part) for part in forwarded_for.split(",")]
        parts = [part for part in parts if part]
        if parts:
            return parts[0]
    if peer:
        return peer
    return "local"


def key_hash(value: str) -> str:
    """Stable hash so debug logs can be compared without storing the address."""
    return hashlib.sha256(value.encode()).hexdigest()


def minute_bucket(now: datetime) -> tuple[int, int]:
    stamp = int(now.timestamp())
    return stamp // WINDOW_SECONDS, stamp % WINDOW_SECONDS


def window_total(previous_hits: int, current_hits: int, second_in_minute: int) -> float:
    still_inside = WINDOW_SECONDS - second_in_minute
    return previous_hits * (still_inside / WINDOW_SECONDS) + current_hits


def retry_after_seconds(previous_hits: int, current_hits: int, second_in_minute: int, limit: int) -> int:
    if current_hits > limit or previous_hits <= 0:
        return WINDOW_SECONDS
    room = limit - current_hits
    if room <= 0:
        return WINDOW_SECONDS
    allowed_weight = room / previous_hits
    target = WINDOW_SECONDS - allowed_weight * WINDOW_SECONDS
    wait = math.ceil(target - second_in_minute)
    if wait < 1:
        return 1
    if wait > WINDOW_SECONDS:
        return WINDOW_SECONDS
    return wait


def limit_keys(ip: str, path: str, user_id: str, *, ip_limit: int, search_limit: int) -> list[tuple[str, int]]:
    """Overall IP budget, plus a tighter search budget for this IP and user."""
    keys = [(f"ip:{ip}", ip_limit)]
    if path == "/api/search":
        keys.append((f"search:{ip}:{user_id}", search_limit))
    return keys


def user_id_from_body(raw: bytes) -> str:
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    value = payload.get("user_id")
    if isinstance(value, str):
        return value
    return ""


class MemoryBucketStore:
    """In-memory stand-in with the same charge contract as Postgres."""

    def __init__(self) -> None:
        self.counts: dict[tuple[str, int], int] = {}

    async def charge(self, key: str, minute: int) -> tuple[int, int]:
        current = self.counts.get((key, minute), 0) + 1
        self.counts[(key, minute)] = current
        previous = self.counts.get((key, minute - 1), 0)
        return current, previous


class PostgresBucketStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def charge(self, key: str, minute: int) -> tuple[int, int]:
        async with self.session_factory() as session:
            async with session.begin():
                stmt = pg_insert(RateBucket).values(limit_key=key, bucket=minute, hits=1)
                stmt = stmt.on_conflict_do_update(
                    index_elements=[RateBucket.limit_key, RateBucket.bucket],
                    set_={"hits": RateBucket.hits + 1},
                ).returning(RateBucket.hits)
                current = int((await session.execute(stmt)).scalar_one())
                previous = await session.scalar(
                    select(RateBucket.hits).where(RateBucket.limit_key == key, RateBucket.bucket == minute - 1)
                )
                await session.execute(delete(RateBucket).where(RateBucket.bucket < minute - 2))
        return current, int(previous or 0)


async def rejection(request: Request, *, ip_limit: int, search_limit: int) -> JSONResponse | None:
    """429 when this /api call exceeds the IP budget or the search budget. /health is not /api."""
    path = request.url.path
    if not path.startswith("/api/"):
        return None
    peer = request.client.host if request.client else None
    ip = client_ip(request.headers.get("cf-connecting-ip"), request.headers.get("x-forwarded-for"), peer)
    user_id = user_id_from_body(await request.body()) if path == "/api/search" else ""
    log.debug("rate limiter identity %s", key_hash(ip))
    store = getattr(request.app.state, "rate_store", None)
    if store is None:
        from app.db import get_session_factory

        store = PostgresBucketStore(get_session_factory())
        request.app.state.rate_store = store
    for key, limit in limit_keys(ip, path, user_id, ip_limit=ip_limit, search_limit=search_limit):
        allowed, retry_after = await consume(store, key, limit)
        if not allowed:
            return JSONResponse(
                {"detail": "Rate limit exceeded"},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
    return None


async def consume(store, key: str, limit: int, now: datetime | None = None) -> tuple[bool, int]:
    if limit <= 0:
        return True, 0
    moment = now or datetime.now(timezone.utc)
    minute, second = minute_bucket(moment)
    current, previous = await store.charge(key, minute)
    total = window_total(previous, current, second)
    if total > limit:
        return False, retry_after_seconds(previous, current, second, limit)
    return True, 0
