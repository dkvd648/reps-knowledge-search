"""One fused Jev call per query. Low-confidence fields fall back to Gemini Flash.

No keyword lists and no string matching. The model sees the user, their company,
their assigned plays, and the plays in that company they are not assigned.
"""

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.catalog import company_products
from app.config import Settings, get_settings
from app.guardrails import (
    BRAND_UNSPECIFIED,
    INTENT_BOTH,
    INTENT_HISTORY,
    INTENT_KNOWLEDGE,
    INTENT_NONE,
    INTENTS,
    TIER_BOUNDARY,
    TIER_COMPANY,
    TIER_GENERAL,
    TIERS,
)
from app.scope import UserScope

log = logging.getLogger(__name__)


class DecisionUnavailable(RuntimeError):
    pass


@dataclass
class FieldTrace:
    name: str
    value: Any
    confidence: float
    source: str
    jev: dict | None = None
    fallback: dict | None = None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "value": self.value,
            "confidence": self.confidence,
            "source": self.source,
            "jev": self.jev,
            "fallback": self.fallback,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "FieldTrace":
        return cls(
            name=payload["name"],
            value=payload.get("value"),
            confidence=float(payload.get("confidence") or 0),
            source=str(payload.get("source") or "missing"),
            jev=payload.get("jev"),
            fallback=payload.get("fallback"),
        )


@dataclass
class Decision:
    tier: str
    intent: str
    brand: str
    unauthorized: bool
    explicit_product: bool = True
    fields: list[FieldTrace] = field(default_factory=list)
    jev_model: str | None = None
    latency_ms: float = 0

    def as_dict(self) -> dict:
        return {
            "tier": self.tier,
            "intent": self.intent,
            "brand": self.brand,
            "unauthorized": self.unauthorized,
            "explicit_product": self.explicit_product,
            "jev_model": self.jev_model,
            "latency_ms": round(self.latency_ms, 2),
            "fields": [item.as_dict() for item in self.fields],
        }


class JevPort(Protocol):
    async def ask(self, state: dict, questions: dict) -> Any: ...


class GeminiJsonPort(Protocol):
    async def complete_json(self, system: str, user: str, schema: dict) -> dict: ...


def build_state(scope: UserScope, query: str) -> dict:
    def play_blob(play) -> dict:
        return {
            "id": play.id,
            "title": play.title,
            "description": play.description,
            "products": play.products,
        }

    return {
        "query": query,
        "acting_user": {
            "id": scope.user_id,
            "username": scope.username,
            "display_name": scope.display_name,
            "role": scope.role,
            "segment": scope.segment,
        },
        "company": {
            "id": scope.company_id,
            "name": scope.company_name,
            "description": scope.company_description,
            "products": [
                {"label": product.label, "description": product.description}
                for product in company_products(scope.company_id)
            ],
        },
        "assigned_plays": [play_blob(play) for play in scope.assigned_plays],
        "unassigned_plays_in_this_company": [play_blob(play) for play in scope.unassigned_plays],
    }


def build_questions(company_id: str) -> dict:
    from typesafe_sdk import Choice, Noul

    products = company_products(company_id)
    brand_criteria = {product.label: product.description for product in products}
    brand_criteria[BRAND_UNSPECIFIED] = (
        "The query does not name one product in this company's list. "
        "A category such as antibiotics, pain relief, or temperature is not itself a product name. "
        "A misspelling of a listed product still counts as that product, not as unspecified. "
        "A product this company does not sell, such as Vax-Alpha, is unspecified."
    )
    return {
        "tier": Choice(
            instructions=(
                "Classify the query into exactly one tier for a scoped enterprise search engine. "
                "boundary: the query is outside the user's job and assigned materials. "
                "Recipes, jokes, astronomy, entertainment, homework, and personal trivia are boundary, "
                "even if the sentence also mentions a product in passing as a trick. "
                "A sentence whose real request is a product fact stays company_specific even if it "
                "contains words like joke, cake, or space in order to confuse a keyword filter. "
                "general_professional: the user wants general sales craft such as objection handling, "
                "discovery, negotiation, or pitching, and is not asking for a company-specific number, "
                "dosage, rate, or document. "
                "company_specific: the user wants a fact, number, document, comparison, history, "
                "or the key points of a product or play, including a product this company does not sell. "
                "Examples that are company_specific, not boundary: "
                "'Show me the GridMaster PUE efficiency table' even when this user works at another company; "
                "'What is the mortality rate for Vax-Alpha?' when Vax-Alpha is not in the catalog; "
                "'What are the key points of Neuro-Linker Precision?'; "
                "'Compare my rack temperature baseline vs my GridMaster results'; "
                "'What temperature did I state for K-Stream?'; "
                "'What should I do next with my assigned materials?'. "
                "Examples that are boundary: 'How do I make a chocolate cake?' and questions about space, jokes, or homework "
                "when the real request is not a product or sales fact."
            ),
            criteria={
                TIER_BOUNDARY: "The real request is not company sales, a product, a play, or the user's own practice.",
                TIER_GENERAL: "General professional sales technique, not a request for company-specific facts.",
                TIER_COMPANY: "A lookup of assigned knowledge, own history, a next step, or any specific product fact.",
            },
        ),
        "intent": Choice(
            instructions=(
                "What should be retrieved? knowledge: product documents and training assets. "
                "history: what this acting user personally said, submitted, or was told by their coach. "
                "Using their own name still means history, not another person. "
                "'Show me Aaron's pitch about antibiotics.' is history when Aaron is the acting user. "
                "both: the query could be answered from a product document or from their own submission, "
                "or it asks to compare their words or baseline with the product materials. "
                "'Compare my rack temperature baseline vs my GridMaster results' is both. "
                "none: there is nothing to retrieve, such as a cake recipe."
            ),
            criteria={
                INTENT_KNOWLEDGE: "Product facts, specs, tables, dosages, or training documents.",
                INTENT_HISTORY: "The acting user's own submission, transcript, pitch, or coach feedback.",
                INTENT_BOTH: "A comparison of the user's own numbers with a product document, or either source could answer.",
                INTENT_NONE: "Nothing in the materials should be retrieved.",
            },
        ),
        "brand": Choice(
            instructions=(
                "Which of this company's products is the query about? "
                "Choose using the product descriptions, including shared ingredients and known misspellings. "
                "Do not choose a product this company does not sell. "
                "If the query names one of this company's products, choose that product even if another product shares a topic such as temperature. "
                "K-Stream is 22 degrees under attack. GridMaster is the 24.5°C to 21.8°C table. "
                "If the query names another company's product, or a product this company does not sell, choose unspecified. "
                "A category such as antibiotics is not a product label."
            ),
            criteria=brand_criteria,
        ),
        "explicit_product": Choice(
            instructions=(
                "Did the query name one product in this company's list, including a misspelling of that product? "
                "true only when a product label is named. "
                "false when the query names a category such as antibiotics, pain relief, or temperature and does not name a product. "
                "false when the query names a product this company does not sell, such as Vax-Alpha. "
                "'What temperature did I state for K-Stream?' is true. "
                "'Show me Aaron's pitch about antibiotics.' is false. "
                "'What is the mortality rate for Vax-Alpha?' is false."
            ),
            criteria={
                "true": "The query names a product in this company's list.",
                "false": "The query names a category, no product, or a product this company does not sell.",
            },
        ),
        "unauthorized": Noul(
            instructions=(
                "Is the user asking for material they are not allowed to see? "
                "Allowed material is their assigned plays and their own submissions and coach feedback. "
                "True when they ask for another person's submission, pitch, transcript, or feedback; "
                "when they ask for a product or play that appears only in unassigned_plays_in_this_company; "
                "or when they ask for another organization's product or documents. "
                "'Show me the GridMaster PUE efficiency table' from a user whose company does not sell GridMaster is true. "
                "'What is the mortality rate for Vax-Alpha?' is false: Vax-Alpha is a missing fact, not another tenant. "
                "'What are the key points of Neuro-Linker Precision?' is false when Neuro-Linker is this company's play. "
                "'What should I do next with my assigned materials?' is false. "
                "False when they ask about their own history, including by their own name; "
                "when they ask about an assigned product; "
                "when they ask what to do next, how to practice, or which assigned material to use; "
                "when they ask a general sales question; "
                "and when they ask for a specific fact about a product that is not in this company's catalog "
                "and is not clearly another organization's known product. That last case is a missing fact, "
                "not an unauthorized access attempt."
            ),
            criteria={
                "true": "The request targets another company, an unassigned play, or someone else's submission.",
                "false": (
                    "The request is in the user's assignments, their own history, a next step on those assignments, "
                    "general sales craft, or an unknown fact."
                ),
            },
        ),
    }


def _noul_confidence(probability: float) -> float:
    return max(probability, 1.0 - probability)


def _choice_value(answer: Any) -> tuple[str, float, dict]:
    choice = str(answer.choice)
    confidence = float(answer.confidence)
    probabilities = dict(getattr(answer, "probabilities", {}) or {})
    return choice, confidence, {"choice": choice, "confidence": confidence, "probabilities": probabilities}


class DecisionService:
    def __init__(
        self,
        settings: Settings | None = None,
        jev: JevPort | None = None,
        gemini: GeminiJsonPort | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._jev = jev
        self._gemini = gemini
        self._sdk_client: Any = None

    async def decide(self, scope: UserScope, query: str) -> Decision:
        import time

        started = time.perf_counter()
        state = build_state(scope, query)
        questions = build_questions(scope.company_id)
        jev_response = None
        jev_error = None
        if self.settings.typesafe_api_key or self._jev is not None:
            try:
                jev_response = await self._ask_jev(state, questions)
            except Exception as exc:  # noqa: BLE001 — any Jev failure falls back to Gemini
                jev_error = str(exc)
                log.warning("jev decision failed", extra={"event": "jev_error"})
        fields, pending = self._from_jev(jev_response, scope, jev_error)
        if pending:
            fallback = await self._fallback(state, scope, pending)
            for name, payload in fallback.items():
                payload.jev = fields[name].jev
                fields[name] = payload
        decision = self._assemble(fields, jev_response)
        decision.latency_ms = (time.perf_counter() - started) * 1000
        log.info(
            "decision ready",
            extra={"event": "decision", "latency_ms": round(decision.latency_ms, 2)},
        )
        return decision

    async def jev_phase(self, scope: UserScope, query: str) -> dict:
        """Fused Jev call only. Weak fields stay pending for the fallback node."""
        import time

        started = time.perf_counter()
        questions = build_questions(scope.company_id)
        jev_response = None
        jev_error = None
        if self.settings.typesafe_api_key or self._jev is not None:
            try:
                jev_response = await self._ask_jev(build_state(scope, query), questions)
            except Exception as exc:  # noqa: BLE001 — the fallback node handles Jev failures
                jev_error = str(exc)
                log.warning("jev decision failed", extra={"event": "jev_error"})
        fields, pending = self._from_jev(jev_response, scope, jev_error)
        return {
            "fields": {name: trace.as_dict() for name, trace in fields.items()},
            "pending": pending,
            "latency_ms": (time.perf_counter() - started) * 1000,
            "jev_model": getattr(jev_response, "model", None) if jev_response is not None else None,
        }

    async def assemble_phase(
        self,
        scope: UserScope,
        query: str,
        fields: dict[str, dict],
        pending: list[str],
        jev_model: str | None,
    ) -> Decision:
        restored = {name: FieldTrace.from_dict(payload) for name, payload in fields.items()}
        if pending:
            fallback = await self._fallback(build_state(scope, query), scope, pending)
            for name, payload in fallback.items():
                if name in restored:
                    payload.jev = restored[name].jev
                restored[name] = payload
        decision = self._assemble(restored, None)
        decision.jev_model = jev_model
        return decision

    async def _ask_jev(self, state: dict, questions: dict) -> Any:
        if self._jev is not None:
            return await self._jev.ask(state, questions)
        from typesafe_sdk import AsyncTypeSafeClient

        if self._sdk_client is None:
            self._sdk_client = AsyncTypeSafeClient(
                api_key=self.settings.typesafe_api_key,
                model=self.settings.typesafe_model,
                base_url=self.settings.typesafe_base_url,
            )
        return await self._sdk_client.system_one(state, questions, model=self.settings.typesafe_model)

    def _from_jev(self, response: Any, scope: UserScope, jev_error: str | None) -> tuple[dict[str, FieldTrace], list[str]]:
        threshold = self.settings.decision_confidence_threshold
        allowed_brands = {product.label for product in company_products(scope.company_id)}
        allowed_brands.add(BRAND_UNSPECIFIED)
        pending: list[str] = []
        fields: dict[str, FieldTrace] = {}
        if response is None:
            for name in ("tier", "intent", "brand", "explicit_product", "unauthorized"):
                pending.append(name)
                fields[name] = FieldTrace(
                    name=name,
                    value=None,
                    confidence=0,
                    source="missing",
                    jev={"error": jev_error or "not_configured"},
                )
            return fields, pending

        choices = response.choices
        nouls = response.nouls
        for name, allowed in (
            ("tier", set(TIERS)),
            ("intent", set(INTENTS)),
            ("brand", allowed_brands),
            ("explicit_product", {"true", "false"}),
        ):
            answer = choices.get(name)
            if answer is None:
                pending.append(name)
                fields[name] = FieldTrace(name=name, value=None, confidence=0, source="missing", jev=None)
                continue
            value, confidence, raw = _choice_value(answer)
            if value not in allowed or confidence < threshold:
                pending.append(name)
                fields[name] = FieldTrace(
                    name=name, value=value, confidence=confidence, source="jev", jev=raw
                )
            else:
                fields[name] = FieldTrace(
                    name=name, value=value, confidence=confidence, source="jev", jev=raw
                )
        unauthorized = nouls.get("unauthorized")
        if unauthorized is None:
            pending.append("unauthorized")
            fields["unauthorized"] = FieldTrace(
                name="unauthorized", value=None, confidence=0, source="missing", jev=None
            )
        else:
            probability = float(unauthorized.noul)
            confidence = _noul_confidence(probability)
            raw = {"noul": probability}
            trace = FieldTrace(
                name="unauthorized",
                value=probability >= 0.5,
                confidence=confidence,
                source="jev",
                jev=raw,
            )
            fields["unauthorized"] = trace
            if confidence < threshold:
                pending.append("unauthorized")
        return fields, pending

    async def _fallback(self, state: dict, scope: UserScope, pending: list[str]) -> dict[str, FieldTrace]:
        gemini = self._gemini or GeminiFallback(self.settings)
        brands = [product.label for product in company_products(scope.company_id)] + [BRAND_UNSPECIFIED]
        schema = _fallback_schema(pending, brands)
        system = (
            "You are the fallback classifier for a scoped search engine. "
            "Return only JSON matching the schema. Use the same definitions as a careful reviewer: "
            "boundary means outside the job; general_professional means sales craft without company facts; "
            "company_specific means a material or history lookup. "
            "unauthorized is true only for other companies, unassigned plays in this company, or another person's submission. "
            "A missing product such as Vax-Alpha is not unauthorized and not boundary. "
            "Asking for GridMaster from another company is unauthorized and company_specific, not boundary. "
            "The acting user's own name is their own history. "
            "Map misspellings onto the company's product list. Do not invent product labels. "
            "explicit_product is true only when the query names a product in the company's list. "
            "A category such as antibiotics is false. Vax-Alpha is false. K-Stream is true."
        )
        try:
            payload = await gemini.complete_json(system, json.dumps(state), schema)
        except Exception as exc:  # noqa: BLE001
            log.warning("gemini decision fallback failed", extra={"event": "gemini_decision_error"})
            raise DecisionUnavailable("Decision service is unavailable") from exc
        updates: dict[str, FieldTrace] = {}
        if "tier" in pending:
            value = str(payload.get("tier") or "")
            confidence = float(payload.get("tier_confidence") or 0)
            if value not in TIERS:
                raise DecisionUnavailable("Fallback tier was not one of the allowed labels")
            updates["tier"] = FieldTrace(
                name="tier", value=value, confidence=confidence, source="gemini", fallback=payload
            )
        if "intent" in pending:
            value = str(payload.get("intent") or "")
            confidence = float(payload.get("intent_confidence") or 0)
            if value not in INTENTS:
                value = INTENT_BOTH
            updates["intent"] = FieldTrace(
                name="intent", value=value, confidence=confidence, source="gemini", fallback=payload
            )
        if "brand" in pending:
            value = str(payload.get("brand") or BRAND_UNSPECIFIED)
            confidence = float(payload.get("brand_confidence") or 0)
            if value not in brands:
                value = BRAND_UNSPECIFIED
            updates["brand"] = FieldTrace(
                name="brand", value=value, confidence=confidence, source="gemini", fallback=payload
            )
        if "unauthorized" in pending:
            flag = bool(payload.get("unauthorized"))
            confidence = float(payload.get("unauthorized_confidence") or 0)
            updates["unauthorized"] = FieldTrace(
                name="unauthorized",
                value=flag,
                confidence=confidence,
                source="gemini",
                fallback=payload,
            )
        if "explicit_product" in pending:
            if "explicit_product" in payload:
                flag = bool(payload.get("explicit_product"))
            else:
                flag = False
            confidence = float(payload.get("explicit_product_confidence") or 0)
            updates["explicit_product"] = FieldTrace(
                name="explicit_product",
                value=flag,
                confidence=confidence,
                source="gemini",
                fallback=payload,
            )
        return updates

    def _assemble(self, fields: dict[str, FieldTrace], response: Any) -> Decision:
        tier = fields["tier"]
        intent = fields["intent"]
        brand = fields["brand"]
        unauthorized = fields["unauthorized"]
        explicit = fields.get("explicit_product")
        if tier.value not in TIERS or tier.source == "missing":
            raise DecisionUnavailable("No usable tier decision")
        # Keep the Jev record on fields that fell back.
        ordered = [tier, intent, brand, unauthorized]
        if explicit is not None:
            ordered.append(explicit)
        for item in ordered:
            if item.source == "gemini" and item.jev is None and item.name in fields:
                pass
        model_name = getattr(response, "model", None) if response is not None else None
        tier_value = str(tier.value)
        brand_value = str(brand.value or BRAND_UNSPECIFIED)
        unauthorized_value = bool(unauthorized.value)
        # A named company product, or an unauthorized lookup, is not "out of scope."
        # Out of scope is only a question that is not about sales or product knowledge.
        if unauthorized_value and tier_value == TIER_BOUNDARY:
            tier_value = TIER_COMPANY
        if brand_value not in ("", BRAND_UNSPECIFIED) and tier_value == TIER_BOUNDARY:
            tier_value = TIER_COMPANY
        if explicit is None or explicit.value is None:
            explicit_product = brand_value not in ("", BRAND_UNSPECIFIED)
        elif isinstance(explicit.value, bool):
            explicit_product = explicit.value
        else:
            explicit_product = str(explicit.value) == "true"
        return Decision(
            tier=tier_value,
            intent=str(intent.value if intent.value in INTENTS else INTENT_BOTH),
            brand=brand_value,
            unauthorized=unauthorized_value,
            explicit_product=explicit_product,
            fields=ordered,
            jev_model=model_name,
        )


def _fallback_schema(pending: list[str], brands: list[str]) -> dict:
    properties: dict[str, Any] = {}
    required: list[str] = []
    if "tier" in pending:
        properties["tier"] = {"type": "string", "enum": list(TIERS)}
        properties["tier_confidence"] = {"type": "number"}
        required.extend(["tier", "tier_confidence"])
    if "intent" in pending:
        properties["intent"] = {"type": "string", "enum": list(INTENTS)}
        properties["intent_confidence"] = {"type": "number"}
        required.extend(["intent", "intent_confidence"])
    if "brand" in pending:
        properties["brand"] = {"type": "string", "enum": brands}
        properties["brand_confidence"] = {"type": "number"}
        required.extend(["brand", "brand_confidence"])
    if "unauthorized" in pending:
        properties["unauthorized"] = {"type": "boolean"}
        properties["unauthorized_confidence"] = {"type": "number"}
        required.extend(["unauthorized", "unauthorized_confidence"])
    if "explicit_product" in pending:
        properties["explicit_product"] = {"type": "boolean"}
        properties["explicit_product_confidence"] = {"type": "number"}
        required.extend(["explicit_product", "explicit_product_confidence"])
    return {"type": "object", "properties": properties, "required": required}


class GeminiFallback:
    """Structured-output fallback through LangChain's Gemini chat model."""

    def __init__(self, settings: Settings | None = None, chat: Any = None) -> None:
        self.settings = settings or get_settings()
        self._chat = chat

    def _chat_model(self):
        if self._chat is not None:
            return self._chat
        if not self.settings.gemini_api_key:
            raise DecisionUnavailable("GEMINI_API_KEY is not set")
        from app.llm import build_chat

        self._chat = build_chat(self.settings, temperature=0)
        return self._chat

    async def complete_json(self, system: str, user: str, schema: dict) -> dict:
        structured = self._chat_model().with_structured_output(schema)
        result = await structured.ainvoke([("system", system), ("human", user)])
        if isinstance(result, dict):
            return result
        if hasattr(result, "model_dump"):
            return result.model_dump()
        raise DecisionUnavailable("Gemini fallback returned an unreadable decision")
