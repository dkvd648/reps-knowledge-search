"""Status-code handling for Gemini generate and embed calls.

503 is retried with a capped backoff. 429 is never retried on the same model.
"""

import asyncio
from collections.abc import Awaitable, Callable

# Two waits across three attempts: 2s + 6s is about 8 seconds.
GENERATE_BACKOFF_SECONDS = (2.0, 6.0)


class GeminiQuotaError(Exception):
    """Raised when Gemini returns HTTP 429 and no further model is available."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def status_code(exc: BaseException) -> int | None:
    """Read an HTTP status from the exception or its cause. Never inspects the message."""
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for attribute in ("code", "status_code"):
            value = getattr(current, attribute, None)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        current = current.__cause__ or current.__context__
    return None


async def generate_with_backoff(
    stream_once: Callable[[str | None], Awaitable[str]],
    *,
    fallback_model: str,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    backoff: tuple[float, ...] = GENERATE_BACKOFF_SECONDS,
) -> tuple[str, str | None]:
    """Call stream_once up to three times.

    stream_once(None) uses the primary model. A non-empty model uses the fallback.
    Returns the text and the model name that produced it (None means primary).
    """
    model: str | None = None
    switched = False
    attempt = 0
    while True:
        try:
            text = await stream_once(model)
            return text, model
        except Exception as exc:
            code = status_code(exc)
            if code == 429:
                if fallback_model and not switched:
                    switched = True
                    model = fallback_model
                    attempt = 0
                    continue
                if switched:
                    raise GeminiQuotaError(
                        "Gemini quota exceeded (HTTP 429) on the fallback model as well."
                    ) from exc
                raise GeminiQuotaError(
                    "Gemini quota exceeded (HTTP 429). No GEMINI_FALLBACK_MODEL is configured."
                ) from exc
            if code == 503 and attempt < len(backoff):
                await sleep(backoff[attempt])
                attempt += 1
                continue
            raise


async def embed_with_pace(
    embed_query: Callable[..., list[float]],
    text: str,
    title: str | None,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    pace_seconds: float = 0.25,
    retry_limit: int = 5,
) -> list[float]:
    """Embed one chunk. Pace successful calls and retry HTTP 429 with capped backoff."""
    attempt = 0
    while True:
        try:
            vector = await asyncio.to_thread(
                embed_query,
                text,
                task_type="RETRIEVAL_DOCUMENT",
                title=title,
            )
        except Exception as exc:
            attempt += 1
            if status_code(exc) == 429 and attempt < retry_limit:
                await sleep(min(2 ** (attempt - 1), 8))
                continue
            raise
        if pace_seconds > 0:
            await sleep(pace_seconds)
        return vector
