"""Qdrant collection tuned for multi-tenant latency.

Dense vectors stay in RAM. The global HNSW graph is disabled (m=0) and a
per-company graph is built (payload_m) on the company_id tenant index.
Every search passes that tenant filter, so Qdrant walks one company's graph.
"""

import logging

from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models
from qdrant_client.http.exceptions import UnexpectedResponse

from app.config import Settings, get_settings
from app.payload import RESPONSE_PAYLOAD_FIELDS

log = logging.getLogger(__name__)

DENSE_NAME = "dense"
SPARSE_NAME = "bm25"


def dense_vector_params(settings: Settings) -> models.VectorParams:
    return models.VectorParams(
        size=settings.embedding_dimensionality,
        distance=models.Distance.COSINE,
        on_disk=False,
        hnsw_config=models.HnswConfigDiff(
            m=settings.hnsw_m,
            payload_m=settings.hnsw_payload_m,
            on_disk=False,
        ),
    )


def sparse_vector_params() -> models.SparseVectorParams:
    # fastembed Qdrant/bm25 emits term frequencies. Qdrant applies IDF in RAM.
    return models.SparseVectorParams(
        modifier=models.Modifier.IDF,
        index=models.SparseIndexParams(on_disk=False),
    )


def collection_hnsw(settings: Settings) -> models.HnswConfigDiff:
    return models.HnswConfigDiff(
        m=settings.hnsw_m,
        payload_m=settings.hnsw_payload_m,
        on_disk=False,
    )


def optimizers(settings: Settings) -> models.OptimizersConfigDiff:
    # memmap_threshold is kilobytes. Keep the demo corpus in RAM.
    del settings
    return models.OptimizersConfigDiff(memmap_threshold=10_000_000)


def _keyword() -> models.KeywordIndexParams:
    return models.KeywordIndexParams(type="keyword", on_disk=False)


def payload_index_specs() -> list[tuple[str, object]]:
    """Every field the filter uses, plus the page and timestamp facets from the brief."""
    return [
        (
            "company_id",
            models.KeywordIndexParams(type="keyword", is_tenant=True, on_disk=False),
        ),
        ("play_ids", _keyword()),
        ("owner_user_id", _keyword()),
        ("visibility", _keyword()),
        ("products", _keyword()),
        ("asset_type", _keyword()),
        ("chunk_type", _keyword()),
        ("page", models.IntegerIndexParams(type="integer", lookup=True, range=True, on_disk=False)),
        ("start_sec", models.FloatIndexParams(type="float", on_disk=False)),
    ]


class QdrantStore:
    def __init__(self, settings: Settings | None = None, client: AsyncQdrantClient | None = None) -> None:
        self.settings = settings or get_settings()
        self.client = client or AsyncQdrantClient(
            url=self.settings.qdrant_url,
            api_key=self.settings.qdrant_api_key or None,
            timeout=self.settings.qdrant_timeout_seconds,
        )
        self.collection = self.settings.qdrant_collection

    async def close(self) -> None:
        await self.client.close()

    async def ensure(self, *, reset: bool = False) -> None:
        if reset:
            await self.client.delete_collection(self.collection)
        exists = await self._exists()
        if not exists:
            await self._create()
        else:
            await self._warn_if_not_tenant_tuned()
        await self._ensure_indexes()

    async def _exists(self) -> bool:
        try:
            collections = await self.client.get_collections()
        except UnexpectedResponse:
            raise
        names = [item.name for item in collections.collections]
        return self.collection in names

    async def _create(self) -> None:
        settings = self.settings
        try:
            await self.client.create_collection(
                collection_name=self.collection,
                vectors_config={DENSE_NAME: dense_vector_params(settings)},
                sparse_vectors_config={SPARSE_NAME: sparse_vector_params()},
                hnsw_config=collection_hnsw(settings),
                optimizers_config=optimizers(settings),
                on_disk_payload=False,
            )
        except UnexpectedResponse as exc:
            if "already exists" not in str(exc).lower():
                raise
        log.info("qdrant collection ready", extra={"event": "qdrant_ensure"})

    async def _warn_if_not_tenant_tuned(self) -> None:
        info = await self.client.get_collection(self.collection)
        vectors = info.config.params.vectors
        dense = None
        if isinstance(vectors, dict):
            dense = vectors.get(DENSE_NAME)
        if dense is not None and dense.hnsw_config is not None and dense.hnsw_config.m not in (0, None):
            log.warning(
                "dense HNSW m is %s; expected 0 so searches use the per-company graph",
                dense.hnsw_config.m,
            )

    async def _ensure_indexes(self) -> None:
        info = await self.client.get_collection(self.collection)
        existing = set((info.payload_schema or {}).keys())
        for field_name, schema in payload_index_specs():
            if field_name in existing:
                continue
            await self.client.create_payload_index(
                collection_name=self.collection,
                field_name=field_name,
                field_schema=schema,
            )
            log.info("created payload index %s", field_name, extra={"event": "payload_index"})

    async def ready(self) -> bool:
        info = await self.client.get_collection(self.collection)
        return info.status is not None

    async def upsert(self, point_id: str, dense: list[float], sparse_indices: list[int], sparse_values: list[float], payload: dict) -> None:
        await self.client.upsert(
            collection_name=self.collection,
            points=[
                models.PointStruct(
                    id=point_id,
                    vector={
                        DENSE_NAME: dense,
                        SPARSE_NAME: models.SparseVector(indices=sparse_indices, values=sparse_values),
                    },
                    payload=payload,
                )
            ],
            wait=True,
        )

    async def set_payload(self, point_id: str, payload: dict) -> None:
        await self.client.set_payload(
            collection_name=self.collection,
            payload=payload,
            points=[point_id],
            wait=True,
        )

    async def retrieve(self, ids: list[str]) -> dict[str, dict]:
        if not ids:
            return {}
        records = await self.client.retrieve(
            collection_name=self.collection,
            ids=ids,
            with_payload=True,
            with_vectors=False,
        )
        found: dict[str, dict] = {}
        for record in records:
            payload = record.payload or {}
            found[str(record.id)] = payload
        return found

    async def delete_ids(self, ids: list[str]) -> None:
        if not ids:
            return
        await self.client.delete(
            collection_name=self.collection,
            points_selector=models.PointIdsList(points=ids),
            wait=True,
        )

    async def scroll_ids(self) -> list[str]:
        ids: list[str] = []
        offset = None
        while True:
            points, offset = await self.client.scroll(
                collection_name=self.collection,
                limit=256,
                offset=offset,
                with_payload=False,
                with_vectors=False,
            )
            ids.extend(str(point.id) for point in points)
            if offset is None:
                break
        return ids

    async def query(
        self,
        *,
        dense: list[float],
        sparse_indices: list[int],
        sparse_values: list[float],
        query_filter: models.Filter,
        limit: int,
        prefetch_limit: int,
        hnsw_ef: int,
    ):
        params = models.SearchParams(hnsw_ef=hnsw_ef, exact=False)
        return await self.client.query_points(
            collection_name=self.collection,
            prefetch=[
                models.Prefetch(
                    query=dense,
                    using=DENSE_NAME,
                    filter=query_filter,
                    limit=prefetch_limit,
                    params=params,
                ),
                models.Prefetch(
                    query=models.SparseVector(indices=sparse_indices, values=sparse_values),
                    using=SPARSE_NAME,
                    filter=query_filter,
                    limit=prefetch_limit,
                    params=params,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=query_filter,
            limit=limit,
            with_payload=list(RESPONSE_PAYLOAD_FIELDS),
            with_vectors=False,
            search_params=params,
        )
