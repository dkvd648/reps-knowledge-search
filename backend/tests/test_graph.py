"""Mocked LangGraph query path, including forced summarization."""

import asyncio
import time

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.message import add_messages

from app.config import Settings
from app.decision import DecisionService
from app.graphs.query_graph import build_query_graph
from app.guardrails import BOUNDARY_MESSAGE, NO_RESULTS_MESSAGE, PROPRIETARY_MESSAGE, SEARCH_TIMEOUT_MESSAGE
from app.prompts import VERIFY_SCHEMA
from app.stream import stream_graph
from app.retrieval import Hit, Retrieval
from app.summarize import should_summarize, summary_update


class Choice:
    def __init__(self, choice, confidence):
        self.choice = choice
        self.confidence = confidence
        self.probabilities = {}


class Noul:
    def __init__(self, noul):
        self.noul = noul


class JevResponse:
    def __init__(self, tier, intent="knowledge", brand="unspecified", unauthorized=0.05, confidence=0.95):
        self.model = "jev-test"
        self.choices = {
            "tier": Choice(tier, confidence),
            "intent": Choice(intent, confidence),
            "brand": Choice(brand, confidence),
        }
        self.nouls = {"unauthorized": Noul(unauthorized)}


class FakeJev:
    def __init__(self, response):
        self.response = response

    async def ask(self, state, questions):
        assert "tier" in questions and "intent" in questions and "brand" in questions and "unauthorized" in questions
        return self.response


class FakeGemini:
    async def complete_json(self, system, user, schema):
        return {
            "tier": "company_specific",
            "tier_confidence": 0.9,
            "intent": "knowledge",
            "intent_confidence": 0.9,
            "brand": "Amproxin",
            "brand_confidence": 0.91,
            "unauthorized": False,
            "unauthorized_confidence": 0.92,
        }


class Structured:
    def __init__(self, schema):
        self.schema = schema

    async def ainvoke(self, messages):
        props = self.schema.get("properties", {})
        if "order" in props:
            return {"order": [1]}
        if "grounded" in props:
            return {
                "grounded": True,
                "answers_from_sources": True,
                "covers_asked_entity": True,
                "used_citations": [1],
            }
        if "rep_ids" in props:
            return {"rep_ids": ["rep-vel-001"]}
        return {}


class Chunk:
    def __init__(self, content):
        self.content = content


class FakeChat:
    def __init__(self, tokens=1):
        self.tokens = tokens
        self.summary_calls = 0

    def get_num_tokens(self, text):
        return self.tokens

    def with_structured_output(self, schema):
        return Structured(schema)

    async def ainvoke(self, messages):
        self.summary_calls += 1
        return AIMessage(content="Running summary of the earlier search.")

    async def astream(self, messages, config=None):
        yield Chunk("The eradication rate is 94.2%. [1]")


class FakeRetriever:
    def __init__(self, hits=None):
        self.calls = 0
        self._hits = hits or []

    async def search(self, scope, query, *, brand, intent, explicit_product=True):
        self.calls += 1
        return Retrieval(
            hits=self._hits,
            latency_ms=4.2,
            summary={"company_id": scope.company_id, "play_ids": list(scope.play_ids)},
        )


class Deps:
    def __init__(self, settings, decisions, retriever, chat):
        self.settings = settings
        self.decisions = decisions
        self.retriever = retriever
        self.chat = chat


def scope_dict():
    return {
        "user_id": "user-1",
        "username": "aaron-veldra",
        "display_name": "Aaron Montgomery",
        "role": "Sales Representative",
        "segment": "North America",
        "company_id": "comp-veldra-001",
        "company_name": "Veldra Therapeutics",
        "company_description": "Wellness",
        "play_ids": ["play-vel-001"],
        "assigned_plays": [
            {
                "id": "play-vel-001",
                "title": "Amproxin: Antibiotic Excellence",
                "description": "Antibiotic",
                "company_id": "comp-veldra-001",
                "is_active": True,
                "products": ["Amproxin"],
            }
        ],
        "unassigned_plays": [],
        "reps": [
            {
                "id": "rep-vel-001",
                "prompt_title": "Amproxin Guide",
                "prompt_type": "watch",
                "prompt_text": "Review the guide",
                "play_id": "play-vel-001",
                "play_title": "Amproxin",
            }
        ],
        "dropped_play_ids": [],
    }


def settings(**overrides):
    base = dict(
        gemini_input_token_limit=1_000_000,
        gemini_output_token_reserve=1000,
        context_budget_ratio=0.9,
        recent_messages_to_keep=4,
        decision_confidence_threshold=0.6,
    )
    base.update(overrides)
    return Settings(**base)


async def _run(decision, retriever, chat, thread, query="What is the eradication rate?", **setting_overrides):
    deps = Deps(
        settings(**setting_overrides),
        DecisionService(jev=decision, gemini=FakeGemini(), settings=settings(**setting_overrides)),
        retriever,
        chat,
    )
    graph = build_query_graph(deps, checkpointer=MemorySaver())
    return await graph.ainvoke(
        {"user_id": "user-1", "thread_id": thread, "query": query, "scope": scope_dict()},
        {"configurable": {"thread_id": f"user-1:{thread}"}},
    )


def test_unauthorized_is_not_treated_as_out_of_scope():
    from app.graphs.query_graph import _guard_target

    assert _guard_target({"decision": {"tier": "boundary", "unauthorized": True}}) == "retrieve"
    assert _guard_target({"decision": {"tier": "boundary", "unauthorized": False}}) == "refuse"


async def test_boundary_does_not_retrieve():
    retriever = FakeRetriever()
    result = await _run(FakeJev(JevResponse("boundary", intent="none")), retriever, FakeChat(), "boundary")
    assert result["answer"] == BOUNDARY_MESSAGE
    assert retriever.calls == 0
    assert result["route"] == "boundary"


async def test_unauthorized_is_exact_no_results():
    retriever = FakeRetriever(
        [Hit(0.2, {"text": "secret", "citation_label": "x", "company_id": "comp-veldra-001"})]
    )
    result = await _run(
        FakeJev(JevResponse("company_specific", unauthorized=0.9)),
        retriever,
        FakeChat(),
        "unauth",
    )
    assert result["answer"] == NO_RESULTS_MESSAGE
    assert retriever.calls == 1
    assert result["route"] == "unauthorized"


async def test_empty_company_fact_is_proprietary_message():
    retriever = FakeRetriever([])
    result = await _run(FakeJev(JevResponse("company_specific")), retriever, FakeChat(), "empty")
    assert result["answer"] == PROPRIETARY_MESSAGE


class RefusalChat(FakeChat):
    def __init__(self, rewrite):
        super().__init__()
        self.rewrite = rewrite

    async def astream(self, messages, config=None):
        yield Chunk(PROPRIETARY_MESSAGE)

    async def ainvoke(self, messages):
        return AIMessage(content=self.rewrite)


def _nuvia_hit():
    return Hit(
        0.8,
        {
            "text": "Nuvia is the low-dose Lydrenex option for calm focus.",
            "snippet": "Nuvia is the low-dose Lydrenex option.",
            "citation_label": "nuvia_lowdose.pdf · Page 1",
            "asset_title": "Nuvia",
            "page": 1,
            "company_id": "comp-veldra-001",
        },
    )


async def test_refusal_with_citations_is_rewritten():
    result = await _run(
        FakeJev(JevResponse("company_specific")),
        FakeRetriever([_nuvia_hit()]),
        RefusalChat("Nuvia is a low-dose option for calm focus. [1]"),
        "rewrite",
    )
    assert result["route"] == "grounded"
    assert result["answer"] != PROPRIETARY_MESSAGE
    assert "low-dose" in result["answer"]
    assert result["citations"][0]["asset_title"] == "Nuvia"


async def test_repeated_refusal_uses_retrieved_snippets():
    result = await _run(
        FakeJev(JevResponse("company_specific")),
        FakeRetriever([_nuvia_hit()]),
        RefusalChat(PROPRIETARY_MESSAGE),
        "extract",
    )
    assert result["route"] == "grounded"
    assert "Nuvia is the low-dose Lydrenex option" in result["answer"]
    assert result["citations"]


class HangChat(FakeChat):
    async def astream(self, messages, config=None):
        await asyncio.sleep(5)
        yield Chunk("late")


class CoverageChat(FakeChat):
    def __init__(self):
        super().__init__()
        self.temperature = 0.8
        self.checks: list[tuple] = []

    def model_copy(self, update=None):
        copied = CoverageChat()
        copied.temperature = (update or {}).get("temperature", self.temperature)
        copied.checks = self.checks
        return copied

    def with_structured_output(self, schema, method=None):
        parent = self

        class Bound:
            async def ainvoke(self, prompt):
                if "grounded" in schema.get("properties", {}):
                    parent.checks.append((parent.temperature, method, str(prompt)))
                    return {
                        "grounded": True,
                        "answers_from_sources": True,
                        "covers_asked_entity": False,
                        "used_citations": [],
                    }
                return {"rep_ids": ["rep-vel-001"]}

        return Bound()

    async def astream(self, messages, config=None):
        yield Chunk("Amproxin mortality is 2 percent. [1]")


async def test_stream_deadline_returns_a_safe_error():
    result = await _run(
        FakeJev(JevResponse("company_specific")),
        FakeRetriever([_nuvia_hit()]),
        HangChat(),
        "hang",
        stream_timeout_seconds=0.05,
    )
    assert result["error"] == SEARCH_TIMEOUT_MESSAGE
    assert result["route"] == "error"
    assert "late" not in (result.get("answer") or "")


async def test_uncovered_product_becomes_the_cannot_find_sentence():
    chat = CoverageChat()
    result = await _run(
        FakeJev(JevResponse("company_specific", brand="Amproxin")),
        FakeRetriever([_nuvia_hit()]),
        chat,
        "vax",
        query="What is the mortality rate for Vax-Alpha?",
    )
    assert result["answer"] == PROPRIETARY_MESSAGE
    assert result["route"] == "proprietary"
    assert result["citations"] == []
    assert chat.summary_calls == 0
    assert chat.checks
    temperature, method, prompt = chat.checks[0]
    assert temperature == 0
    assert method == "json_schema"
    assert "What is the mortality rate for Vax-Alpha?" in prompt


class SlowGraph:
    async def astream_events(self, graph_input, config, version="v2"):
        await asyncio.sleep(2)
        yield {"event": "on_chain_start", "name": "load_context", "data": {}}

    async def aget_state(self, config):
        return None


def test_coverage_schema_accepts_a_category_and_rejects_a_different_product():
    description = VERIFY_SCHEMA["properties"]["covers_asked_entity"]["description"]
    assert "category" in description
    assert "antibiotics" in description
    assert "Vax-Alpha" in description
    assert "K-Stream" in description


class CategoryChat(CoverageChat):
    def model_copy(self, update=None):
        copied = CategoryChat()
        copied.temperature = (update or {}).get("temperature", self.temperature)
        copied.checks = self.checks
        return copied

    def with_structured_output(self, schema, method=None):
        parent = self

        class Bound:
            async def ainvoke(self, prompt):
                if "grounded" in schema.get("properties", {}):
                    parent.checks.append((parent.temperature, method, str(prompt)))
                    return {
                        "grounded": True,
                        "answers_from_sources": True,
                        "covers_asked_entity": True,
                        "used_citations": [1],
                    }
                return {"rep_ids": ["rep-vel-001"]}

        return Bound()

    async def astream(self, messages, config=None):
        yield Chunk("The eradication rate is 94 percent. [1]")


def _aaron_pitch():
    return Hit(
        0.9,
        {
            "text": "Regarding Amproxin, it showed a 94 percent eradication rate.",
            "snippet": "94 percent eradication rate",
            "citation_label": "vel_user_sub_002.json",
            "file_name": "vel_user_sub_002.json",
            "asset_title": "Amproxin Pitch",
            "products": [],
            "visibility": "private",
            "owner_user_id": "user-1",
            "company_id": "comp-veldra-001",
        },
    )


async def test_category_pitch_keeps_the_submission_citation():
    chat = CategoryChat()
    result = await _run(
        FakeJev(JevResponse("company_specific", intent="history", brand="Amproxin")),
        FakeRetriever([_aaron_pitch()]),
        chat,
        "antibiotics",
        query="Show me Aaron's pitch about antibiotics.",
    )
    assert "94" in result["answer"]
    assert result["route"] == "grounded"
    assert result["citations"][0]["file_name"] == "vel_user_sub_002.json"
    assert chat.checks
    _temperature, method, prompt = chat.checks[0]
    assert method == "json_schema"
    assert "antibiotics" in prompt
    assert "category" in prompt


async def test_request_deadline_emits_an_sse_error():
    started = time.perf_counter()
    events = [
        event
        async for event in stream_graph(SlowGraph(), {"thread_id": "slow"}, {}, deadline=0.05)
    ]
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5
    assert events[0]["event"] == "meta"
    assert events[-1] == {"event": "error", "data": {"message": SEARCH_TIMEOUT_MESSAGE}}
    await asyncio.sleep(0)


async def test_grounded_answer_uses_retrieved_chunks():
    hit = Hit(
        0.8,
        {
            "text": "The eradication rate for Streptococcus pneumoniae is 94.2%.",
            "citation_label": "amproxin_guide.pdf · Page 1",
            "asset_title": "Amproxin Guide",
            "page": 1,
            "chunk_type": "table",
            "company_id": "comp-veldra-001",
        },
    )
    result = await _run(FakeJev(JevResponse("company_specific")), FakeRetriever([hit]), FakeChat(), "grounded")
    assert "94.2%" in result["answer"]
    assert result["route"] == "grounded"
    assert result["citations"][0]["citation_label"].startswith("amproxin_guide")
    assert result["recommendations"][0]["rep_id"] == "rep-vel-001"


async def test_low_confidence_uses_gemini_fallback():
    retriever = FakeRetriever([])
    result = await _run(
        FakeJev(JevResponse("boundary", confidence=0.1)),
        retriever,
        FakeChat(),
        "fallback",
    )
    # Fallback rewrites the weak boundary decision into a company-specific lookup with no hits.
    assert result["answer"] == PROPRIETARY_MESSAGE
    assert result["decision"]["tier"] == "company_specific"
    assert any(field["source"] == "gemini" for field in result["decision"]["fields"])
    assert any(field["jev"] for field in result["decision"]["fields"])


def test_summary_update_removes_older_turns():
    messages = [HumanMessage(content=str(index), id=f"m{index}") for index in range(6)]
    assert should_summarize(500, 30, messages, keep=2)
    assert not should_summarize(10, 30, messages, keep=2)
    updates = summary_update(messages, "condensed", keep=2)
    merged = add_messages(messages, updates)
    contents = [message.content for message in merged if not isinstance(message, SystemMessage)]
    assert contents == ["4", "5"]
    summaries = [message for message in merged if isinstance(message, SystemMessage)]
    assert summaries and summaries[0].additional_kwargs["kind"] == "summary"


async def test_small_budget_forces_summarization():
    chat = FakeChat(tokens=100_000)
    retriever = FakeRetriever()
    deps = Deps(
        settings(
            gemini_input_token_limit=200,
            gemini_output_token_reserve=20,
            context_budget_ratio=0.5,
            recent_messages_to_keep=2,
        ),
        DecisionService(
            jev=FakeJev(JevResponse("boundary", intent="none")),
            gemini=FakeGemini(),
            settings=settings(),
        ),
        retriever,
        chat,
    )
    graph = build_query_graph(deps, checkpointer=MemorySaver())
    prior = [HumanMessage(content=f"turn {index}", id=f"old{index}") for index in range(6)]
    result = await graph.ainvoke(
        {
            "messages": prior,
            "user_id": "user-1",
            "thread_id": "sum",
            "query": "What is the eradication rate?",
            "scope": scope_dict(),
        },
        {"configurable": {"thread_id": "user-1:sum"}},
    )
    assert chat.summary_calls >= 1
    assert retriever.calls == 0
    assert result["answer"] == BOUNDARY_MESSAGE
    kept = [message.content for message in result["messages"] if isinstance(message, HumanMessage)]
    assert "turn 0" not in kept
    assert any(
        isinstance(message, SystemMessage) and message.additional_kwargs.get("kind") == "summary"
        for message in result["messages"]
    )
