"""LangChain Gemini chat and one-input embeddings.

gemini-embedding-2 collapses every string in a single request into one vector.
embed_documents therefore sends one text per API call.
"""

from typing import Any

from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from app.config import Settings, get_settings


class SingleInputEmbeddings(GoogleGenerativeAIEmbeddings):
    def embed_documents(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        kwargs["batch_size"] = 1
        return super().embed_documents(list(texts), **kwargs)


def build_chat(settings: Settings | None = None, *, temperature: float = 0.2) -> ChatGoogleGenerativeAI:
    settings = settings or get_settings()
    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.gemini_api_key or None,
        temperature=temperature,
        max_output_tokens=2048,
        timeout=settings.llm_timeout_seconds,
    )


def build_embeddings(settings: Settings | None = None) -> SingleInputEmbeddings:
    settings = settings or get_settings()
    return SingleInputEmbeddings(
        model=settings.embedding_model,
        google_api_key=settings.gemini_api_key or None,
        output_dimensionality=settings.embedding_dimensionality,
    )
