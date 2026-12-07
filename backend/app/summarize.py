"""Context-window policy.

Tokens are counted with the Gemini count_tokens API (ChatGoogleGenerativeAI.get_num_tokens).
When history plus retrieved context reaches 90% of the input limit, after reserving
room for output, older turns are condensed and removed with RemoveMessage.
"""

import asyncio
from collections.abc import Callable, Sequence

from langchain_core.messages import BaseMessage, RemoveMessage, SystemMessage

from app.prompts import SUMMARY_PROMPT

SUMMARY_KIND = "summary"


def is_summary(message: BaseMessage) -> bool:
    kwargs = getattr(message, "additional_kwargs", None) or {}
    return kwargs.get("kind") == SUMMARY_KIND


def nonsummary(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    return [message for message in messages if not is_summary(message)]


def should_summarize(token_count: int, budget: int, messages: Sequence[BaseMessage], keep: int) -> bool:
    return token_count >= budget and len(nonsummary(messages)) > keep


def summary_update(messages: Sequence[BaseMessage], summary_text: str, keep: int) -> list[BaseMessage]:
    """Remove older turns and store one running summary. Recent turns stay."""
    kept = nonsummary(messages)[-keep:]
    kept_ids = {message.id for message in kept if message.id}
    removals = [RemoveMessage(id=message.id) for message in messages if message.id and message.id not in kept_ids]
    summary = SystemMessage(
        content=summary_text,
        additional_kwargs={"kind": SUMMARY_KIND},
    )
    return [*removals, summary]


def transcript(messages: Sequence[BaseMessage]) -> str:
    lines = []
    for message in messages:
        role = message.type
        content = message.content if isinstance(message.content, str) else str(message.content)
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


async def count_text(counter: Callable[[str], int], parts: Sequence[str]) -> int:
    blob = "\n\n".join(part for part in parts if part)
    if not blob:
        return 0
    return int(await asyncio.to_thread(counter, blob))


async def summarize_messages(chat, messages: Sequence[BaseMessage], keep: int) -> list[BaseMessage]:
    prompt = SUMMARY_PROMPT.invoke({"transcript": transcript(messages)})
    result = await chat.ainvoke(prompt.to_messages())
    text = result.content if isinstance(result.content, str) else str(result.content)
    return summary_update(messages, text.strip() or "Earlier conversation condensed.", keep)


def message_text(message: BaseMessage) -> str:
    content = message.content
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
    return str(content or "")
