"""Query graph.

load_context -> (summarize_history?) -> jev_guard_route -> (gemini_fallback_route?)
-> retrieve -> rerank -> (summarize?) -> generate -> cite_and_verify -> suggest_actions

Refusal and empty-retrieval paths leave the chain early.
"""

import asyncio
import uuid
from typing import Annotated, Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from app.decision import DecisionService, DecisionUnavailable
from app.gemini_retry import GeminiQuotaError, generate_with_backoff
from app.guardrails import (
    BOUNDARY_MESSAGE,
    NO_RESULTS_MESSAGE,
    PROPRIETARY_MESSAGE,
    SEARCH_TIMEOUT_MESSAGE,
    TIER_BOUNDARY,
    TIER_GENERAL,
)
from app.prompts import (
    GENERAL_PROMPT,
    GROUNDED_PROMPT,
    PROPRIETARY,
    RECOMMEND_SCHEMA,
    REWRITE_PROMPT,
    VERIFY_SCHEMA,
    disclaimer_prefix,
    extractive_answer,
    source_block,
)
from app.rerank import rerank_hits
from app.retrieval import hit_public
from app.scope import scope_from_dict
from app.summarize import count_text, message_text, should_summarize, summarize_messages

NODE_NAMES = {
    "load_context",
    "summarize_history",
    "jev_guard_route",
    "gemini_fallback_route",
    "retrieve",
    "rerank",
    "summarize",
    "generate",
    "cite_and_verify",
    "suggest_actions",
    "refuse",
    "no_results",
    "fail",
}


class QueryState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    user_id: str
    thread_id: str
    query: str
    scope: dict
    decision_fields: dict
    pending: list[str]
    needs_fallback: bool
    jev_model: str | None
    jev_latency_ms: float
    decision: dict
    hits: list[dict]
    citations: list[dict]
    answer: str
    answer_message_id: str
    recommendations: list[dict]
    route: str
    rerank: bool
    rerank_path: str
    rerank_latency_ms: float
    rerank_model: str | None
    rerank_error: str | None
    token_count: int
    token_budget: int
    over_budget: bool
    retrieval_latency_ms: float
    retrieval_summary: dict
    error: str


def _history_for_prompt(messages: list[BaseMessage], query: str) -> list[BaseMessage]:
    history = list(messages)
    if history and isinstance(history[-1], HumanMessage) and message_text(history[-1]) == query:
        history = history[:-1]
    return history


async def _emit_text(config: RunnableConfig, text: str) -> None:
    from langchain_core.callbacks import adispatch_custom_event

    parts = text.split(" ")
    for index, part in enumerate(parts):
        piece = part if index == len(parts) - 1 else part + " "
        await adispatch_custom_event("token", {"text": piece}, config=config)


async def _stream_model(chat, messages, config: RunnableConfig) -> str:
    parts: list[str] = []
    async for chunk in chat.astream(messages, config):
        content = chunk.content
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict) and item.get("text"):
                    parts.append(str(item["text"]))
    return "".join(parts)


def _coverage_model(chat):
    """Structured coverage checks stay at temperature 0 even if the answer model changes."""
    if hasattr(chat, "model_copy"):
        return chat.model_copy(update={"temperature": 0})
    return chat


def _verdict_dict(verdict) -> dict:
    if isinstance(verdict, dict):
        return verdict
    if hasattr(verdict, "model_dump"):
        dumped = verdict.model_dump()
        return dumped if isinstance(dumped, dict) else {}
    return {}


def build_query_graph(deps: Any, checkpointer=None):
    settings = deps.settings
    decisions: DecisionService = deps.decisions
    budget = settings.token_budget()
    keep = settings.recent_messages_to_keep

    async def _tokens(messages: list[BaseMessage], extra: list[str] | None = None) -> int:
        if deps.chat is None or not hasattr(deps.chat, "get_num_tokens"):
            return 0
        parts = [message_text(message) for message in messages]
        if extra:
            parts.extend(extra)
        try:
            return await count_text(deps.chat.get_num_tokens, parts)
        except Exception:
            return 0

    async def load_context(state: QueryState) -> dict:
        history = list(state.get("messages") or [])
        new_id = uuid.uuid4().hex
        human = HumanMessage(content=state["query"], id=new_id)
        tokens = await _tokens(history + [human])
        return {
            "messages": [human],
            "token_count": tokens,
            "token_budget": budget,
            "over_budget": should_summarize(tokens, budget, history + [human], keep),
        }

    async def _summarize(state: QueryState) -> dict:
        messages = list(state.get("messages") or [])
        if deps.chat is None or not should_summarize(state.get("token_count") or 0, budget, messages, keep):
            return {"over_budget": False}
        try:
            updates = await summarize_messages(deps.chat, messages, keep)
        except Exception as exc:  # noqa: BLE001
            return {"over_budget": False, "error": f"Summarization failed: {exc}"}
        return {"messages": updates, "over_budget": False, "token_count": 0}

    async def jev_guard_route(state: QueryState) -> dict:
        scope = scope_from_dict(state["scope"])
        phase = await decisions.jev_phase(scope, state["query"])
        update = {
            "decision_fields": phase["fields"],
            "pending": phase["pending"],
            "needs_fallback": bool(phase["pending"]),
            "jev_model": phase["jev_model"],
            "jev_latency_ms": phase["latency_ms"],
        }
        if not phase["pending"]:
            try:
                decision = await decisions.assemble_phase(
                    scope, state["query"], phase["fields"], [], phase["jev_model"]
                )
            except DecisionUnavailable as exc:
                return {**update, "error": str(exc)}
            update["decision"] = decision.as_dict()
        return update

    async def gemini_fallback_route(state: QueryState) -> dict:
        scope = scope_from_dict(state["scope"])
        try:
            decision = await decisions.assemble_phase(
                scope,
                state["query"],
                state.get("decision_fields") or {},
                list(state.get("pending") or []),
                state.get("jev_model"),
            )
        except DecisionUnavailable as exc:
            return {"error": str(exc), "needs_fallback": False}
        return {"decision": decision.as_dict(), "needs_fallback": False}

    async def retrieve(state: QueryState) -> dict:
        if deps.retriever is None:
            return {"error": "Retrieval is unavailable until GEMINI_API_KEY is set.", "hits": [], "citations": []}
        decision = state["decision"]
        scope = scope_from_dict(state["scope"])
        explicit = decision.get("explicit_product")
        if explicit is None:
            explicit = True
        found = await deps.retriever.search(
            scope,
            state["query"],
            brand=decision.get("brand"),
            intent=decision.get("intent"),
            explicit_product=bool(explicit),
        )
        hits = [hit_public(hit, index) for index, hit in enumerate(found.hits, start=1)]
        return {
            "hits": hits,
            "retrieval_latency_ms": found.latency_ms,
            "retrieval_summary": found.summary,
        }

    async def rerank(state: QueryState) -> dict:
        hits = list(state.get("hits") or [])
        outcome = await rerank_hits(
            state["query"],
            hits,
            settings,
            cohere=getattr(deps, "reranker", None),
            chat=deps.chat,
            enabled=state.get("rerank", True),
        )
        hits = outcome.hits
        for index, hit in enumerate(hits, start=1):
            hit["n"] = index
        extra = [hit.get("text") or "" for hit in hits]
        tokens = await _tokens(list(state.get("messages") or []), extra)
        return {
            "hits": hits,
            "citations": hits,
            "token_count": tokens,
            "over_budget": should_summarize(tokens, budget, list(state.get("messages") or []), keep),
            "rerank_path": outcome.path,
            "rerank_latency_ms": round(outcome.latency_ms, 2),
            "rerank_model": outcome.model,
            "rerank_error": outcome.error,
        }

    async def generate(state: QueryState, config: RunnableConfig) -> dict:
        decision = state["decision"]
        hits = list(state.get("hits") or [])
        history = _history_for_prompt(list(state.get("messages") or []), state["query"])
        if hits:
            prompt = GROUNDED_PROMPT.invoke(
                {
                    "proprietary": PROPRIETARY,
                    "history": history,
                    "brand": decision.get("brand") or "unspecified",
                    "sources": source_block(hits),
                    "query": state["query"],
                }
            )
            route = "grounded"
            prefix = ""
        else:
            prompt = GENERAL_PROMPT.invoke({"history": history, "query": state["query"]})
            route = "general_professional"
            prefix = disclaimer_prefix()
            await _emit_text(config, prefix)
        if deps.chat is None:
            return {"error": "GEMINI_API_KEY is not set.", "route": route}
        messages = prompt.to_messages()

        async def stream_once(model: str | None) -> str:
            chat = deps.chat
            if model and getattr(chat, "model", None) != model and hasattr(chat, "model_copy"):
                chat = chat.model_copy(update={"model": model})
            return await _stream_model(chat, messages, config)

        try:
            body, _used = await asyncio.wait_for(
                generate_with_backoff(
                    stream_once,
                    fallback_model=settings.gemini_fallback_model,
                ),
                timeout=settings.stream_timeout_seconds,
            )
        except TimeoutError:
            await adispatch_error(config, SEARCH_TIMEOUT_MESSAGE)
            return {"error": SEARCH_TIMEOUT_MESSAGE, "route": route}
        except GeminiQuotaError as exc:
            await adispatch_error(config, exc.message)
            return {"error": exc.message, "route": route}
        answer = prefix + body
        message_id = uuid.uuid4().hex
        return {
            "answer": answer,
            "route": route,
            "answer_message_id": message_id,
            "messages": [AIMessage(content=answer, id=message_id)],
        }

    async def cite_and_verify(state: QueryState, config: RunnableConfig) -> dict:
        hits = list(state.get("hits") or [])
        answer = state.get("answer") or ""

        async def rewrite_from_hits() -> dict:
            rewritten = ""
            if deps.chat is not None:
                try:
                    follow = REWRITE_PROMPT.invoke({"sources": source_block(hits), "query": state["query"]})
                    result = await asyncio.wait_for(
                        deps.chat.ainvoke(follow.to_messages()),
                        timeout=settings.llm_timeout_seconds,
                    )
                    rewritten = message_text(result).strip()
                except Exception:
                    rewritten = ""
            if not rewritten or rewritten == PROPRIETARY_MESSAGE:
                rewritten = extractive_answer(hits)
            if not rewritten or rewritten == PROPRIETARY_MESSAGE:
                return {"citations": hits}
            replacement_id = uuid.uuid4().hex
            messages: list[Any] = []
            if state.get("answer_message_id"):
                from langchain_core.messages import RemoveMessage

                messages.append(RemoveMessage(id=state["answer_message_id"]))
            messages.append(AIMessage(content=rewritten, id=replacement_id))
            await adispatch_replace(config, rewritten)
            return {
                "answer": rewritten,
                "route": "grounded",
                "citations": hits,
                "answer_message_id": replacement_id,
                "messages": messages,
            }

        async def cannot_find() -> dict:
            replacement_id = uuid.uuid4().hex
            messages: list[Any] = []
            if state.get("answer_message_id"):
                from langchain_core.messages import RemoveMessage

                messages.append(RemoveMessage(id=state["answer_message_id"]))
            messages.append(AIMessage(content=PROPRIETARY_MESSAGE, id=replacement_id))
            await adispatch_replace(config, PROPRIETARY_MESSAGE)
            await adispatch_citations(config, [])
            return {
                "answer": PROPRIETARY_MESSAGE,
                "route": "proprietary",
                "citations": [],
                "answer_message_id": replacement_id,
                "messages": messages,
            }

        if deps.chat is None or not hits:
            return {"citations": hits}
        # Temperature 0 and json_schema, including when the streamed answer already
        # quoted a different product. One retry, then stop.
        verifier = _coverage_model(deps.chat)
        try:
            structured = verifier.with_structured_output(VERIFY_SCHEMA, method="json_schema")
        except TypeError:
            structured = verifier.with_structured_output(VERIFY_SCHEMA)
        prompt = (
            "Question:\n"
            + (state.get("query") or "")
            + "\n\nSources:\n"
            + source_block(hits)
            + "\n\nAnswer:\n"
            + answer
            + "\n\nSet covers_asked_entity to true when the sources are about the named product "
            + "or about a product in the category the question names. Antibiotics is a category, "
            + "so an Amproxin pitch covers a question about antibiotics. "
            + "Set it to false when the question names a specific product or entity the sources "
            + "are not about, such as Vax-Alpha when every source is Amproxin, or K-Stream when "
            + "every source is GridMaster. Quoting a different product accurately is not coverage."
        )
        verdict = None
        for _attempt in range(2):
            try:
                verdict = await asyncio.wait_for(
                    structured.ainvoke(prompt),
                    timeout=settings.llm_timeout_seconds,
                )
                break
            except Exception:
                verdict = None
        parsed = _verdict_dict(verdict)
        if not parsed:
            # Do not turn a cannot-find sentence into snippets from a different product.
            if answer.strip() == PROPRIETARY_MESSAGE:
                return await cannot_find()
            return {"citations": hits}
        grounded = bool(parsed.get("grounded"))
        covers = parsed.get("covers_asked_entity")
        if covers is False:
            return await cannot_find()
        answered = parsed.get("answers_from_sources")
        if answered is None:
            answered = grounded
        # Rewrite only after the sources are confirmed to be about the asked entity.
        if covers is True and (answer.strip() == PROPRIETARY_MESSAGE or not answered):
            return await rewrite_from_hits()
        if answer.strip() == PROPRIETARY_MESSAGE:
            return await cannot_find()
        if grounded:
            return {"citations": hits}
        return await cannot_find()

    async def suggest_actions(state: QueryState) -> dict:
        scope = scope_from_dict(state["scope"])
        reps = scope.reps
        if not reps or deps.chat is None:
            return {"recommendations": []}
        catalog = [
            {"id": rep.id, "title": rep.prompt_title, "type": rep.prompt_type, "play_title": rep.play_title}
            for rep in reps
        ]
        structured = deps.chat.with_structured_output(RECOMMEND_SCHEMA)
        try:
            picked = await structured.ainvoke(
                "Pick two or three rep ids from this list for the user's next step. "
                f"Query: {state['query']}\nReps: {catalog}"
            )
        except Exception:
            return {"recommendations": []}
        allowed = {rep.id: rep for rep in reps}
        chosen = []
        for rep_id in (picked or {}).get("rep_ids") or []:
            rep = allowed.get(str(rep_id))
            if rep is None:
                continue
            chosen.append(
                {
                    "rep_id": rep.id,
                    "prompt_id": rep.id,
                    "prompt_title": rep.prompt_title,
                    "prompt_type": rep.prompt_type,
                    "play_id": rep.play_id,
                    "play_title": rep.play_title,
                }
            )
            if len(chosen) == 3:
                break
        return {"recommendations": chosen}

    async def refuse(state: QueryState, config: RunnableConfig) -> dict:
        await _emit_text(config, BOUNDARY_MESSAGE)
        message_id = uuid.uuid4().hex
        return {
            "answer": BOUNDARY_MESSAGE,
            "route": "boundary",
            "citations": [],
            "messages": [AIMessage(content=BOUNDARY_MESSAGE, id=message_id)],
        }

    async def no_results(state: QueryState, config: RunnableConfig) -> dict:
        decision = state.get("decision") or {}
        if decision.get("unauthorized"):
            text = NO_RESULTS_MESSAGE
            route = "unauthorized"
        else:
            text = PROPRIETARY_MESSAGE
            route = "proprietary"
        await _emit_text(config, text)
        message_id = uuid.uuid4().hex
        return {
            "answer": text,
            "route": route,
            "citations": [],
            "messages": [AIMessage(content=text, id=message_id)],
        }

    async def fail(state: QueryState) -> dict:
        return {"route": "error", "error": state.get("error") or "Search failed"}

    def after_load(state: QueryState) -> str:
        if state.get("over_budget"):
            return "summarize_history"
        return "jev_guard_route"

    def after_jev(state: QueryState) -> str:
        if state.get("error"):
            return "fail"
        if state.get("needs_fallback"):
            return "gemini_fallback_route"
        return _guard_target(state)

    def after_fallback(state: QueryState) -> str:
        if state.get("error") or not state.get("decision"):
            return "fail"
        return _guard_target(state)

    def after_retrieve(state: QueryState) -> str:
        if state.get("error"):
            return "fail"
        decision = state.get("decision") or {}
        if decision.get("unauthorized"):
            return "no_results"
        if not state.get("hits"):
            if decision.get("tier") == TIER_GENERAL:
                return "generate"
            return "no_results"
        return "rerank"

    def after_rerank(state: QueryState) -> str:
        if state.get("over_budget"):
            return "summarize"
        return "generate"

    def after_generate(state: QueryState) -> str:
        if state.get("error"):
            return "fail"
        # Every retrieved answer is checked, including the path smoke uses.
        if state.get("hits"):
            return "cite_and_verify"
        return "suggest_actions"

    graph = StateGraph(QueryState)
    graph.add_node("load_context", load_context)
    graph.add_node("summarize_history", _summarize)
    graph.add_node("jev_guard_route", jev_guard_route)
    graph.add_node("gemini_fallback_route", gemini_fallback_route)
    graph.add_node("retrieve", retrieve)
    graph.add_node("rerank", rerank)
    graph.add_node("summarize", _summarize)
    graph.add_node("generate", generate)
    graph.add_node("cite_and_verify", cite_and_verify)
    graph.add_node("suggest_actions", suggest_actions)
    graph.add_node("refuse", refuse)
    graph.add_node("no_results", no_results)
    graph.add_node("fail", fail)

    graph.add_edge(START, "load_context")
    graph.add_conditional_edges("load_context", after_load, ["summarize_history", "jev_guard_route"])
    graph.add_edge("summarize_history", "jev_guard_route")
    graph.add_conditional_edges(
        "jev_guard_route", after_jev, ["gemini_fallback_route", "refuse", "retrieve", "fail"]
    )
    graph.add_conditional_edges("gemini_fallback_route", after_fallback, ["refuse", "retrieve", "fail"])
    graph.add_conditional_edges("retrieve", after_retrieve, ["no_results", "generate", "rerank", "fail"])
    graph.add_conditional_edges("rerank", after_rerank, ["summarize", "generate"])
    graph.add_edge("summarize", "generate")
    graph.add_conditional_edges("generate", after_generate, ["cite_and_verify", "suggest_actions", "fail"])
    graph.add_edge("cite_and_verify", "suggest_actions")
    graph.add_edge("refuse", "suggest_actions")
    graph.add_edge("no_results", "suggest_actions")
    graph.add_edge("suggest_actions", END)
    graph.add_edge("fail", END)
    return graph.compile(checkpointer=checkpointer)


def _guard_target(state: QueryState) -> str:
    decision = state.get("decision") or {}
    # Another tenant or an unassigned play is "No results found.", even if the
    # tier label also says boundary. Boundary is only for non-sales questions.
    if decision.get("unauthorized"):
        return "retrieve"
    if decision.get("tier") == TIER_BOUNDARY:
        return "refuse"
    return "retrieve"


async def adispatch_replace(config: RunnableConfig, text: str) -> None:
    from langchain_core.callbacks import adispatch_custom_event

    await adispatch_custom_event("replace", {"text": text}, config=config)


async def adispatch_citations(config: RunnableConfig, citations: list) -> None:
    from langchain_core.callbacks import adispatch_custom_event

    await adispatch_custom_event("citations", {"citations": citations}, config=config)


async def adispatch_error(config: RunnableConfig, message: str) -> None:
    from langchain_core.callbacks import adispatch_custom_event

    await adispatch_custom_event("error", {"message": message}, config=config)
