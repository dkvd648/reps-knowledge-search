"""Turn LangGraph astream_events into SSE thought-trace steps and tokens."""

import asyncio
import json
import time
from collections.abc import AsyncIterator

from app.graphs.query_graph import NODE_NAMES
from app.guardrails import SEARCH_TIMEOUT_MESSAGE
from app.logging_config import trace_id_var


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _chunk_text(chunk) -> str:
    content = getattr(chunk, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "".join(parts)
    return ""


def _detail(node: str, output) -> dict:
    if not isinstance(output, dict):
        return {}
    detail = {}
    for key in (
        "route",
        "needs_fallback",
        "pending",
        "jev_model",
        "jev_latency_ms",
        "retrieval_latency_ms",
        "retrieval_summary",
        "rerank_path",
        "rerank_latency_ms",
        "rerank_model",
        "rerank_error",
        "token_count",
        "token_budget",
        "over_budget",
        "error",
    ):
        if key in output:
            detail[key] = output[key]
    if node == "jev_guard_route" and output.get("decision"):
        detail["decision"] = output["decision"]
    if node == "gemini_fallback_route" and output.get("decision"):
        detail["decision"] = output["decision"]
    if "hits" in output:
        detail["hits"] = len(output["hits"])
        detail["top"] = [
            {
                "n": hit.get("n"),
                "score": hit.get("score"),
                "citation_label": hit.get("citation_label"),
                "chunk_type": hit.get("chunk_type"),
            }
            for hit in output["hits"][:8]
        ]
    if node == "retrieve" and output.get("retrieval_latency_ms") is not None:
        detail["latency_ms"] = output["retrieval_latency_ms"]
    return detail


_END = object()


async def _finish_producer(task: asyncio.Task) -> None:
    """Cancel hung graph work without making the response wait for it to notice."""
    if task.done():
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        return


async def stream_graph(
    graph,
    graph_input: dict,
    config: dict,
    *,
    deadline: float | None = None,
) -> AsyncIterator[dict]:
    """Yield SSE event dicts. Node latency is the wall time between chain start and end.

    deadline is a wall clock for the whole graph: routing, retrieval, verification,
    and token streaming. It is enforced by the response task, so a hang that ignores
    cancellation still produces an SSE error when the clock runs out.
    """
    trace_id = trace_id_var.get()
    started = time.perf_counter()
    queue: asyncio.Queue = asyncio.Queue()

    async def produce() -> None:
        try:
            await queue.put(
                {"event": "meta", "data": {"trace_id": trace_id, "thread_id": graph_input.get("thread_id")}}
            )
            async for item in _graph_events(graph, graph_input, config, trace_id):
                await queue.put(item)
        except asyncio.CancelledError:
            raise
        except Exception:
            await queue.put({"event": "error", "data": {"message": "Search failed"}})
        finally:
            await queue.put(_END)

    task = asyncio.create_task(produce())
    try:
        while True:
            if deadline is None or deadline <= 0:
                item = await queue.get()
            else:
                remaining = deadline - (time.perf_counter() - started)
                if remaining <= 0:
                    raise TimeoutError
                item = await asyncio.wait_for(queue.get(), remaining)
            if item is _END:
                break
            yield item
    except TimeoutError:
        yield {"event": "error", "data": {"message": SEARCH_TIMEOUT_MESSAGE}}
    finally:
        # Do not await a task that swallows cancellation before the error is sent.
        asyncio.create_task(_finish_producer(task))


async def _graph_events(graph, graph_input: dict, config: dict, trace_id: str) -> AsyncIterator[dict]:
    started: dict[str, float] = {}
    async for event in graph.astream_events(graph_input, config, version="v2"):
        metadata = event.get("metadata") or {}
        node = metadata.get("langgraph_node") or event.get("name")
        kind = event.get("event")
        if kind == "on_chain_start" and event.get("name") in NODE_NAMES:
            started[event["name"]] = time.perf_counter()
        elif kind == "on_chain_end" and event.get("name") in NODE_NAMES:
            name = event["name"]
            elapsed = (time.perf_counter() - started.get(name, time.perf_counter())) * 1000
            output = (event.get("data") or {}).get("output")
            detail = _detail(name, output)
            if name == "retrieve" and isinstance(output, dict) and output.get("retrieval_latency_ms") is not None:
                elapsed_report = float(output["retrieval_latency_ms"])
            else:
                elapsed_report = elapsed
            yield {
                "event": "trace",
                "data": {
                    "step": name,
                    "title": name.replace("_", " "),
                    "latency_ms": round(elapsed_report, 2),
                    "detail": detail,
                },
            }
            if name == "rerank" and isinstance(output, dict) and output.get("citations"):
                cards = [{key: value for key, value in hit.items() if key != "text"} for hit in output["citations"]]
                yield {"event": "citations", "data": {"citations": cards}}
            if name == "suggest_actions" and isinstance(output, dict):
                yield {"event": "recommendations", "data": {"items": output.get("recommendations") or []}}
            if name == "fail" and isinstance(output, dict):
                yield {"event": "error", "data": {"message": detail.get("error") or "Search failed"}}
        elif kind == "on_chat_model_stream" and node == "generate":
            text = _chunk_text((event.get("data") or {}).get("chunk"))
            if text:
                yield {"event": "token", "data": {"text": text}}
        elif kind == "on_custom_event" and event.get("name") == "token":
            text = (event.get("data") or {}).get("text")
            if text:
                yield {"event": "token", "data": {"text": text}}
        elif kind == "on_custom_event" and event.get("name") == "replace":
            yield {"event": "replace", "data": {"text": (event.get("data") or {}).get("text") or ""}}
        elif kind == "on_custom_event" and event.get("name") == "citations":
            yield {
                "event": "citations",
                "data": {"citations": (event.get("data") or {}).get("citations") or []},
            }
        elif kind == "on_custom_event" and event.get("name") == "error":
            message = (event.get("data") or {}).get("message") or "Search failed"
            yield {"event": "error", "data": {"message": message}}
    snapshot = await graph.aget_state(config)
    values = snapshot.values if snapshot else {}
    yield {
        "event": "done",
        "data": {
            "trace_id": trace_id,
            "thread_id": graph_input.get("thread_id"),
            "route": values.get("route"),
            "citation_count": len(values.get("citations") or []),
        },
    }
