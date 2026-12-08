"""OpenAI chat model (gpt-6-luna) behind the LangChain chat-model interface.

Uses the official OpenAI Python SDK (Responses API). It stands in for the Gemini
chat model in every text-LLM step: Jev fallback router, generation (streamed),
verifier/coverage, suggest-actions, and the Cohere-rerank fallback.
Embeddings stay on gemini-embedding-2 and reranking stays on Cohere.
"""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from openai import AsyncOpenAI
from pydantic import ConfigDict, PrivateAttr

from app.summarize import message_text

_ROLES = {"system": "system", "human": "user", "ai": "assistant"}


def _to_input(messages: Sequence[BaseMessage]) -> list[dict]:
    items = []
    for message in messages:
        items.append({"role": _ROLES.get(message.type, "user"), "content": message_text(message)})
    return items


def _strict_schema(schema: dict) -> dict:
    """Copy a JSON schema with additionalProperties false on every object (strict mode)."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if isinstance(value, dict):
            out[key] = _strict_schema(value)
        elif isinstance(value, list):
            out[key] = [_strict_schema(item) if isinstance(item, dict) else item for item in value]
        else:
            out[key] = value
    if out.get("type") == "object":
        out["additionalProperties"] = False
    return out


class OpenAIResponsesChat(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    model_name: str = "gpt-6-luna"
    api_key: str = ""
    reasoning_effort: str | None = None
    max_output_tokens: int = 2048
    request_timeout: float = 30.0
    _client: AsyncOpenAI | None = PrivateAttr(default=None)

    @property
    def _llm_type(self) -> str:
        return "openai-responses"

    @property
    def model(self) -> str:
        return self.model_name

    def client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(api_key=self.api_key, timeout=self.request_timeout, max_retries=0)
        return self._client

    def _params(self, messages: Sequence[BaseMessage]) -> dict:
        params: dict[str, Any] = {
            "model": self.model_name,
            "input": _to_input(messages),
            "max_output_tokens": self.max_output_tokens,
            "store": False,
        }
        if self.reasoning_effort:
            params["reasoning"] = {"effort": self.reasoning_effort}
        return params

    def _generate(self, messages, stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        raise NotImplementedError("OpenAIResponsesChat is async only")

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        response = await self.client().responses.create(**self._params(messages))
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=response.output_text or ""))])

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        stream = await self.client().responses.create(stream=True, **self._params(messages))
        async for event in stream:
            if event.type == "response.output_text.delta" and event.delta:
                chunk = ChatGenerationChunk(message=AIMessageChunk(content=event.delta))
                if run_manager:
                    await run_manager.on_llm_new_token(event.delta, chunk=chunk)
                yield chunk

    def with_structured_output(
        self,
        schema: dict | type,
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable:
        if not isinstance(schema, dict):
            raise TypeError("OpenAIResponsesChat supports dict JSON schemas only")
        strict = _strict_schema(schema)
        name = str(schema.get("title") or "result")

        async def call(prompt: Any) -> dict:
            messages = _prompt_to_messages(prompt)
            params = self._params(messages)
            params["text"] = {"format": {"type": "json_schema", "name": name, "schema": strict, "strict": True}}
            response = await self.client().responses.create(**params)
            return json.loads(response.output_text)

        return RunnableLambda(call)

    def get_num_tokens(self, text: str) -> int:
        import tiktoken

        return len(tiktoken.get_encoding("o200k_base").encode(text))


def _prompt_to_messages(prompt: Any) -> list[BaseMessage]:
    if isinstance(prompt, str):

        return [HumanMessage(content=prompt)]
    if isinstance(prompt, BaseMessage):
        return [prompt]
    if hasattr(prompt, "to_messages"):
        return list(prompt.to_messages())
    out: list[BaseMessage] = []
    for item in prompt:
        if isinstance(item, BaseMessage):
            out.append(item)
        elif isinstance(item, tuple) and len(item) == 2:

            role, text = item
            cls = {"system": SystemMessage, "human": HumanMessage, "ai": AIMessage}.get(role, HumanMessage)
            out.append(cls(content=text))
    return out
