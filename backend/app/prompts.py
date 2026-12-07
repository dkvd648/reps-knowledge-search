"""Answer, rerank, verify, and recommendation prompts. Citations are numbered sources."""

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

from app.guardrails import GENERAL_DISCLAIMER, PROPRIETARY_MESSAGE

GROUNDED_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are the answer stage of a scoped enterprise search engine. "
            "Use only the numbered sources. Do not use outside knowledge and do not invent numbers. "
            "Write a direct answer in a few sentences with citation markers like [1]. "
            "If a product focus is named and a source lists several products, report only that product's figures. "
            "If the sources do not contain the answer, reply with exactly: {proprietary}",
        ),
        MessagesPlaceholder("history"),
        (
            "human",
            "Product focus: {brand}\n\nSources:\n{sources}\n\nQuestion: {query}",
        ),
    ]
)

GENERAL_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer a general professional sales question for a sales representative. "
            "Do not invent company-specific dosages, rates, or documents. "
            "Do not add a disclaimer; the application already attached it.",
        ),
        MessagesPlaceholder("history"),
        ("human", "{query}"),
    ]
)

SUMMARY_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Condense earlier turns of a sales-search conversation into one running summary. "
            "Keep product names, numbers, decisions, and what the user asked. "
            "Do not add facts that were not stated.",
        ),
        ("human", "{transcript}"),
    ]
)

RERANK_SCHEMA = {
    "type": "object",
    "properties": {
        "order": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Source numbers, most relevant first. Use only numbers that were listed.",
        }
    },
    "required": ["order"],
}

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "grounded": {
            "type": "boolean",
            "description": "True only if every factual claim in the answer is supported by the sources.",
        },
        "used_citations": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["grounded", "used_citations"],
}

RECOMMEND_SCHEMA = {
    "type": "object",
    "properties": {"rep_ids": {"type": "array", "items": {"type": "string"}}},
    "required": ["rep_ids"],
}


def source_block(hits: list[dict]) -> str:
    blocks = []
    for index, hit in enumerate(hits, start=1):
        label = hit.get("citation_label") or hit.get("asset_title") or f"source {index}"
        blocks.append(f"[{index}] {label}\n{hit.get('text') or ''}")
    return "\n\n".join(blocks)


def disclaimer_prefix() -> str:
    return GENERAL_DISCLAIMER + " "


PROPRIETARY = PROPRIETARY_MESSAGE
