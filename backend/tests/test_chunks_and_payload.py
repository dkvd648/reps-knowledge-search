"""Structure-aware chunks, flat payload, and tenant HNSW settings."""

import ast
from pathlib import Path

from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.chunk_docs import enrich_documents
from app.chunking import chunk_pdf
from app.config import Settings
from app.ingest import parse_dataset
from app.llm import SingleInputEmbeddings
from app.payload import RESPONSE_PAYLOAD_FIELDS, build_payload, ChunkMeta
from app.qdrant_store import collection_hnsw, dense_vector_params, optimizers, payload_index_specs
from app.vectorstore import flatten_payload
from app.vectorstore import RepsVectorStore

ROOT = Path(__file__).resolve().parents[2]


def test_transcript_keeps_each_speaker():
    from app.chunking import chunk_transcript, overlap_windows

    drafts = chunk_transcript(
        [
            {"start": "0:01", "end": "0:04", "speaker": "Ada", "text": "Hello"},
            {"start": "0:04", "end": "0:08", "speaker": "Bea", "text": "There"},
        ]
    )
    assert drafts[0].speaker == "Ada"
    assert drafts[0].timestamp_label == "00:01 - 00:04"
    assert overlap_windows(drafts)[0].speaker == "Ada · Bea"


def test_known_visuals_get_a_frontend_thumbnail():
    from app.catalog import thumbnail_path

    assert thumbnail_path("kstream_v_vorex.json") == "/media/kstream_v_vorex.webp"
    assert thumbnail_path("neuro_linker_diagram.json") == "/media/neuro_linker_diagram.webp"
    assert thumbnail_path("nuvia_lowdose.json") is None
    assert thumbnail_path("secret.pdf") is None


def test_pdf_tables_are_their_own_chunks():
    import json

    pages = json.loads((ROOT / "data" / "assets" / "amproxin_guide.json").read_text())
    drafts = chunk_pdf(pages)
    tables = [draft for draft in drafts if draft.chunk_type == "table"]
    assert tables
    assert any("94.2%" in draft.text and draft.page == 1 for draft in tables)
    assert drafts[0].prev_locator is None
    assert drafts[0].next_locator == drafts[1].locator


def test_private_chunks_drop_play_ids():
    meta = ChunkMeta(
        asset_id="asset-1",
        asset_title="Pitch",
        asset_type="submission",
        file_name="vel_user_sub_002.json",
        source_name="vel_user_sub_002.json",
        source_url="/files/assets/vel_user_sub_002.json",
        thumbnail_url=None,
        company_id="comp-veldra-001",
        company_name="Veldra",
        visibility="private",
        play_ids=["play-vel-001"],
        play_titles=["Amproxin"],
        products=["Amproxin"],
        rep_id="rep-1",
        prompt_title="Pitch",
        prompt_type="practice",
        owner_user_id="user-1",
        owner_display_name="Aaron",
        submission_id="sub-1",
        feedback_id=None,
        created_at="2024-01-01T00:00:00+00:00",
        embedding_model="gemini-embedding-2",
    )
    from app.chunking import ChunkDraft

    payload = build_payload(meta, ChunkDraft(locator="seg-0", chunk_type="transcript_window", text="94 percent"))
    assert payload["play_ids"] == []
    assert payload["owner_user_id"] == "user-1"
    assert payload["visibility"] == "private"
    assert payload["company_id"] == "comp-veldra-001"
    assert "content_hash" in payload
    assert payload["embedding_model"] == "gemini-embedding-2"


def test_dataset_enrichment_keeps_full_payload():
    _tables, documents, contexts = parse_dataset(ROOT / "data")
    chunks = enrich_documents(documents, contexts, "gemini-embedding-2")
    assert len(chunks) > 50
    rates = [doc for doc in chunks if "94.2%" in doc.page_content]
    assert rates
    assert rates[0].metadata["company_id"] == "comp-veldra-001"
    assert rates[0].metadata["page"] == 1
    private = [doc for doc in chunks if doc.metadata["visibility"] == "private"]
    assert private
    assert all(doc.metadata["play_ids"] == [] for doc in private)
    assert all(doc.metadata["owner_user_id"] for doc in private)
    shared = [doc for doc in chunks if doc.metadata["visibility"] == "shared"]
    assert shared
    assert all(doc.metadata["play_ids"] for doc in shared)
    linked = [doc for doc in chunks if doc.metadata.get("next_chunk_id")]
    assert linked
    sample = chunks[0].metadata
    for field in ("chunk_id", "asset_title", "source_url", "products", "content_hash", "language", "token_count"):
        assert field in sample
    visual = [doc for doc in chunks if doc.metadata.get("file_name") == "kstream_v_vorex.json"]
    assert visual
    assert visual[0].metadata["thumbnail_url"] == "/media/kstream_v_vorex.webp"
    assert visual[0].metadata["speaker"]
    assert "speaker" in RESPONSE_PAYLOAD_FIELDS


def test_response_fields_are_explicit_and_flat():
    payload = flatten_payload("hello", {"company_id": "c", "page": 1, "_score": 9})
    assert payload["text"] == "hello"
    assert payload["company_id"] == "c"
    assert "_score" not in payload
    assert "text" in RESPONSE_PAYLOAD_FIELDS
    assert "content_hash" not in RESPONSE_PAYLOAD_FIELDS

    class Point:
        id = "p1"
        payload = {"text": "body", "company_id": "c", "page": 2}

    document = RepsVectorStore._document_from_point(Point(), "reps_chunks", "text", "metadata")
    assert document.page_content == "body"
    assert document.metadata["company_id"] == "c"


def test_collection_is_tenant_scoped_and_in_ram():
    settings = Settings()
    dense = dense_vector_params(settings)
    assert dense.on_disk is False
    assert dense.hnsw_config.m == 0
    assert dense.hnsw_config.payload_m == 16
    assert dense.hnsw_config.on_disk is False
    assert collection_hnsw(settings).m == 0
    assert optimizers(settings).memmap_threshold >= 1_000_000
    indexes = dict(payload_index_specs())
    tenant = indexes["company_id"]
    assert tenant.is_tenant is True
    assert tenant.on_disk is False
    for name in ("play_ids", "owner_user_id", "visibility", "products", "asset_type", "chunk_type"):
        assert indexes[name].on_disk is False
    assert indexes["page"].type == "integer"
    assert indexes["start_sec"].type == "float"


def test_embeddings_send_one_string_per_call(monkeypatch):
    seen = {}

    def fake(self, texts, **kwargs):
        seen["batch"] = kwargs.get("batch_size")
        seen["count"] = len(list(texts))
        return [[0.0, 0.1, 0.2] for _ in list(texts)]

    monkeypatch.setattr(GoogleGenerativeAIEmbeddings, "embed_documents", fake)
    model = SingleInputEmbeddings.model_construct(model="gemini-embedding-2")
    vectors = model.embed_documents(["one", "two"])
    assert seen["batch"] == 1
    assert seen["count"] == 2
    assert len(vectors) == 2


def test_python_sources_do_not_import_re_or_text_splitters():
    root = ROOT / "backend" / "app"
    banned = {"re"}
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
                assert not (set(names) & banned), path
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned
                assert "text_splitter" not in node.module
                assert "RecursiveCharacterTextSplitter" not in [alias.name for alias in node.names]
    # The enrich path must not reference separator splitters.
    source = (ROOT / "backend" / "app" / "chunking.py").read_text(encoding="utf-8")
    assert "RecursiveCharacterTextSplitter" not in source
    assert "CharacterTextSplitter" not in source
