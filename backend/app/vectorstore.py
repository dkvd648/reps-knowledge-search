"""LangChain Qdrant hybrid store with a flat payload.

Stock LangChain nests metadata under one key. Tenant HNSW and the citation
path need company_id and the other filter fields at the top level, in RAM.
"""

from typing import Any

from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore, RetrievalMode
from qdrant_client import QdrantClient
from qdrant_client.http import models

from app.config import Settings, get_settings
from app.payload import RESPONSE_PAYLOAD_FIELDS
from app.qdrant_store import DENSE_NAME, SPARSE_NAME

CONTENT_KEY = "text"


def flatten_payload(text: str, metadata: dict | None, *, content_key: str = CONTENT_KEY) -> dict:
    payload: dict[str, Any] = {content_key: text}
    for key, value in (metadata or {}).items():
        if key.startswith("_"):
            continue
        payload[key] = value
    return payload


class RepsVectorStore(QdrantVectorStore):
    """Hybrid dense + BM25 retriever. Payload indexes stay on the collection."""

    def __init__(self, *args: Any, settings: Settings | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        cfg = settings or get_settings()
        self.prefetch_limit = cfg.retrieval_prefetch_limit
        self.hnsw_ef = cfg.hnsw_ef
        self.payload_fields = list(RESPONSE_PAYLOAD_FIELDS)

    def _build_payloads(self, texts, metadatas, content_payload_key, metadata_payload_key):  # type: ignore[override]
        del metadata_payload_key
        payloads = []
        for index, text in enumerate(texts):
            metadata = metadatas[index] if metadatas else None
            payloads.append(flatten_payload(text, metadata, content_key=content_payload_key))
        return payloads

    @classmethod
    def _document_from_point(cls, scored_point, collection_name, content_payload_key, metadata_payload_key):  # type: ignore[override]
        payload = dict(scored_point.payload or {})
        text = payload.pop(content_payload_key, "") or ""
        nested = payload.pop(metadata_payload_key, None)
        if isinstance(nested, dict):
            for key, value in nested.items():
                payload.setdefault(key, value)
        payload["_id"] = scored_point.id
        payload["_collection_name"] = collection_name
        return Document(page_content=text, metadata=payload)

    def similarity_search(self, query: str, k: int = 4, **kwargs: Any) -> list[Document]:
        pairs = self.similarity_search_with_score(query, k=k, **kwargs)
        documents: list[Document] = []
        for document, score in pairs:
            document.metadata["_score"] = float(score or 0)
            documents.append(document)
        return documents

    def similarity_search_with_score(self, query, k=4, filter=None, search_params=None, **kwargs):  # type: ignore[override]
        kwargs["with_payload"] = list(self.payload_fields)
        if search_params is None:
            search_params = models.SearchParams(hnsw_ef=self.hnsw_ef, exact=False)
        if self.retrieval_mode != RetrievalMode.HYBRID:
            return super().similarity_search_with_score(
                query, k=k, filter=filter, search_params=search_params, **kwargs
            )
        embeddings = self._require_embeddings("HYBRID mode")
        dense = embeddings.embed_query(query)
        sparse = self.sparse_embeddings.embed_query(query)
        prefetch_limit = self.prefetch_limit or k
        points = self.client.query_points(
            collection_name=self.collection_name,
            prefetch=[
                models.Prefetch(
                    using=self.vector_name,
                    query=dense,
                    filter=filter,
                    limit=prefetch_limit,
                    params=search_params,
                ),
                models.Prefetch(
                    using=self.sparse_vector_name,
                    query=models.SparseVector(indices=list(sparse.indices), values=list(sparse.values)),
                    filter=filter,
                    limit=prefetch_limit,
                    params=search_params,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=filter,
            search_params=search_params,
            limit=k,
            with_payload=kwargs["with_payload"],
            with_vectors=False,
        ).points
        return [
            (
                self._document_from_point(point, self.collection_name, self.content_payload_key, self.metadata_payload_key),
                point.score,
            )
            for point in points
        ]


def build_vector_store(client: QdrantClient, embeddings, sparse, settings: Settings | None = None) -> RepsVectorStore:
    settings = settings or get_settings()
    return RepsVectorStore(
        client=client,
        collection_name=settings.qdrant_collection,
        embedding=embeddings,
        sparse_embedding=sparse,
        retrieval_mode=RetrievalMode.HYBRID,
        vector_name=DENSE_NAME,
        sparse_vector_name=SPARSE_NAME,
        content_payload_key=CONTENT_KEY,
        distance=models.Distance.COSINE,
        validate_embeddings=False,
        validate_collection_config=False,
        settings=settings,
    )
