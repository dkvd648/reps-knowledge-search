"""LangChain loaders.

PDFs, transcripts, and images are already parsed into JSON (pages, headings,
tables, timestamps, OCR). These loaders turn that structure into Documents.
They do not split on separators. CSV rows use LangChain's CSVLoader, and the
column values stay in metadata for the Postgres record step.
"""

import json
from pathlib import Path

from langchain_community.document_loaders import CSVLoader
from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document

from app.chunking import (
    ChunkDraft,
    chunk_image,
    chunk_pdf,
    chunk_plain_text,
    chunk_transcript,
)


def _docs(drafts: list[ChunkDraft], base: dict) -> list[Document]:
    documents: list[Document] = []
    for draft in drafts:
        metadata = dict(base)
        metadata.update(
            {
                "locator": draft.locator,
                "chunk_type": draft.chunk_type,
                "page": draft.page,
                "section_title": draft.section_title,
                "table_id": draft.table_id,
                "start_sec": draft.start_sec,
                "end_sec": draft.end_sec,
                "timestamp_label": draft.timestamp_label,
                "speaker": draft.speaker,
                "tags": list(draft.tags),
            }
        )
        documents.append(Document(page_content=draft.text, metadata=metadata))
    return documents


class StructuredPdfLoader(BaseLoader):
    """One document per page overview, heading section, and table."""

    def __init__(self, path: Path, *, asset_id: str, file_name: str) -> None:
        self.path = path
        self.asset_id = asset_id
        self.file_name = file_name

    def lazy_load(self):
        pages = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(pages, list):
            return
        drafts = chunk_pdf(pages)
        yield from _docs(
            drafts,
            {"asset_id": self.asset_id, "file_name": self.file_name, "structure": "pdf"},
        )


class TranscriptLoader(BaseLoader):
    """One document per transcript segment. Overlap windows are added in the chunk node."""

    def __init__(self, path: Path, *, asset_id: str, file_name: str) -> None:
        self.path = path
        self.asset_id = asset_id
        self.file_name = file_name

    def lazy_load(self):
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        segments = payload.get("segments") if isinstance(payload, dict) else None
        if not segments and isinstance(payload, dict) and payload.get("full_transcript"):
            segments = [{"start": "0", "end": "0", "text": payload["full_transcript"]}]
        drafts = chunk_transcript(segments or [])
        yield from _docs(
            drafts,
            {
                "asset_id": self.asset_id,
                "file_name": self.file_name,
                "structure": "transcript_segment",
            },
        )


class ImageOcrLoader(BaseLoader):
    """One document from alt text, OCR text, and visual elements."""

    def __init__(self, path: Path, *, asset_id: str, file_name: str) -> None:
        self.path = path
        self.asset_id = asset_id
        self.file_name = file_name

    def lazy_load(self):
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        drafts = chunk_image(payload if isinstance(payload, dict) else {})
        yield from _docs(
            drafts,
            {"asset_id": self.asset_id, "file_name": self.file_name, "structure": "image"},
        )


class TextDocumentLoader(BaseLoader):
    """One document for a text submission. No separator splitting."""

    def __init__(self, path: Path, *, asset_id: str, file_name: str) -> None:
        self.path = path
        self.asset_id = asset_id
        self.file_name = file_name

    def lazy_load(self):
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        text = ""
        if isinstance(payload, dict):
            text = str(payload.get("full_text") or payload.get("full_transcript") or "")
        elif isinstance(payload, str):
            text = payload
        drafts = chunk_plain_text(text, chunk_type="submission_text")
        yield from _docs(
            drafts,
            {"asset_id": self.asset_id, "file_name": self.file_name, "structure": "text"},
        )


def load_asset_documents(path: Path, *, asset_id: str, file_name: str, asset_type: str) -> list[Document]:
    """Pick a loader from the asset's stored type, not from the file bytes."""
    if asset_type == "pdf":
        loader: BaseLoader = StructuredPdfLoader(path, asset_id=asset_id, file_name=file_name)
    elif asset_type in {"video", "audio"}:
        loader = TranscriptLoader(path, asset_id=asset_id, file_name=file_name)
    elif asset_type == "image":
        loader = ImageOcrLoader(path, asset_id=asset_id, file_name=file_name)
    elif asset_type in {"text", "submission"}:
        # Submission JSON is either transcript-shaped or full_text. Peek at keys via json
        # only to choose the loader that matches the file's schema, which is data loading.
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "segments" in payload:
            loader = TranscriptLoader(path, asset_id=asset_id, file_name=file_name)
        elif isinstance(payload, dict) and ("alt_text" in payload or "ocr_text" in payload):
            loader = ImageOcrLoader(path, asset_id=asset_id, file_name=file_name)
        elif isinstance(payload, list):
            loader = StructuredPdfLoader(path, asset_id=asset_id, file_name=file_name)
        else:
            loader = TextDocumentLoader(path, asset_id=asset_id, file_name=file_name)
    else:
        loader = TextDocumentLoader(path, asset_id=asset_id, file_name=file_name)
    return list(loader.load())


def load_csv_documents(path: Path) -> list[Document]:
    import csv

    with path.open(newline="", encoding="utf-8") as handle:
        header = next(csv.reader(handle))
    columns = [column.strip() for column in header if column and column.strip()]
    loader = CSVLoader(
        file_path=str(path),
        metadata_columns=columns,
        content_columns=columns[:1],
        encoding="utf-8",
    )
    return list(loader.load())
