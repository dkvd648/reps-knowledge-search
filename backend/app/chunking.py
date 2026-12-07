"""Structure-aware chunking.

PDFs become one chunk per page overview, per section, and per table.
Transcripts become one chunk per segment plus an overlapping two-segment window.
Images become one chunk. Long text is split on paragraph and sentence boundaries.
"""

from dataclasses import dataclass, field

from app.textutil import timestamp_label, timestamp_to_seconds


@dataclass
class ChunkDraft:
    locator: str
    chunk_type: str
    text: str
    page: int | None = None
    section_title: str | None = None
    table_id: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    timestamp_label: str | None = None
    speaker: str | None = None
    tags: list[str] = field(default_factory=list)
    chunk_index: int = 0
    prev_locator: str | None = None
    next_locator: str | None = None


def link_neighbors(chunks: list[ChunkDraft]) -> list[ChunkDraft]:
    for index, chunk in enumerate(chunks):
        chunk.chunk_index = index
        chunk.prev_locator = chunks[index - 1].locator if index else None
        chunk.next_locator = chunks[index + 1].locator if index + 1 < len(chunks) else None
    return chunks


def chunk_pdf(pages: list[dict]) -> list[ChunkDraft]:
    drafts: list[ChunkDraft] = []
    for page in pages:
        page_no = int(page.get("page") or 0)
        overview = (page.get("text") or "").strip()
        if overview:
            drafts.append(
                ChunkDraft(
                    locator=f"page-{page_no}-overview",
                    chunk_type="section",
                    text=overview,
                    page=page_no,
                    section_title=f"Page {page_no}",
                )
            )
        for section in page.get("sections") or []:
            heading = (section.get("heading") or "").strip()
            content = (section.get("content") or "").strip()
            body = f"{heading}\n{content}".strip() if heading else content
            if not body:
                continue
            section_id = section.get("id") or heading or str(len(drafts))
            drafts.append(
                ChunkDraft(
                    locator=f"page-{page_no}-sec-{section_id}",
                    chunk_type="section",
                    text=body,
                    page=page_no,
                    section_title=heading or None,
                )
            )
        for table in page.get("tables") or []:
            table_id = str(table.get("id") or f"table-{len(drafts)}")
            title = (table.get("title") or "Table").strip()
            drafts.append(
                ChunkDraft(
                    locator=f"page-{page_no}-tbl-{table_id}",
                    chunk_type="table",
                    text=_render_table(table, page_no, title),
                    page=page_no,
                    section_title=title,
                    table_id=table_id,
                )
            )
    return link_neighbors(drafts)


def _render_table(table: dict, page_no: int, title: str) -> str:
    lines = [title, f"Page {page_no}"]
    headers = [str(header) for header in (table.get("headers") or [])]
    if headers:
        lines.append(" | ".join(headers))
    for row in table.get("rows") or []:
        lines.append(" | ".join(str(cell) for cell in row))
    return "\n".join(lines)


def chunk_transcript(segments: list[dict]) -> list[ChunkDraft]:
    parsed: list[dict] = []
    for segment in segments:
        text = (segment.get("text") or "").strip()
        if not text:
            continue
        start = timestamp_to_seconds(str(segment.get("start") or "0"))
        end = timestamp_to_seconds(str(segment.get("end") or "0"))
        speaker = (segment.get("speaker") or "").strip()
        body = f"{speaker}: {text}" if speaker else text
        parsed.append({"text": body, "start": start, "end": end, "speaker": speaker or None})

    drafts: list[ChunkDraft] = []
    for index, segment in enumerate(parsed):
        drafts.append(
            ChunkDraft(
                locator=f"seg-{index}",
                chunk_type="transcript_window",
                text=segment["text"],
                start_sec=segment["start"],
                end_sec=segment["end"],
                timestamp_label=timestamp_label(segment["start"], segment["end"]),
                speaker=segment["speaker"],
            )
        )
    return drafts


def overlap_windows(segments: list[ChunkDraft]) -> list[ChunkDraft]:
    """Pair neighboring transcript segments. This follows the segment structure, not a text splitter."""
    windows: list[ChunkDraft] = []
    for index in range(len(segments) - 1):
        first, second = segments[index], segments[index + 1]
        if first.start_sec is None or second.end_sec is None:
            continue
        windows.append(
            ChunkDraft(
                locator=f"win-{index}-{index + 1}",
                chunk_type="transcript_window",
                text=first.text.rstrip() + "\n" + second.text.lstrip(),
                start_sec=first.start_sec,
                end_sec=second.end_sec,
                timestamp_label=timestamp_label(first.start_sec, second.end_sec),
                speaker=_join_speakers(first.speaker, second.speaker),
            )
        )
    return windows


def _join_speakers(left: str | None, right: str | None) -> str | None:
    names: list[str] = []
    for name in (left, right):
        if name and name not in names:
            names.append(name)
    if not names:
        return None
    return " · ".join(names)


def chunk_image(data: dict) -> list[ChunkDraft]:
    lines: list[str] = []
    alt = (data.get("alt_text") or "").strip()
    ocr = (data.get("ocr_text") or "").strip()
    if alt:
        lines.append(f"Alt text: {alt}")
    if ocr:
        lines.append(f"OCR: {ocr}")
    for element in data.get("visual_elements") or []:
        label = (element.get("label") or "").strip()
        description = (element.get("description") or "").strip()
        if label or description:
            lines.append(f"{label}: {description}".strip(": "))
    tags = [str(tag) for tag in (data.get("tags") or [])]
    return link_neighbors(
        [
            ChunkDraft(
                locator="image",
                chunk_type="image_text",
                text="\n".join(lines).strip(),
                tags=tags,
            )
        ]
    )


def chunk_plain_text(text: str, *, chunk_type: str = "submission_text") -> list[ChunkDraft]:
    """Text submissions have no page or heading structure, so they stay one document."""
    cleaned = text.strip()
    if not cleaned:
        return []
    return [ChunkDraft(locator="text-0", chunk_type=chunk_type, text=cleaned)]


def chunk_asset_document(document: dict | list, asset_type: str) -> list[ChunkDraft]:
    """Dispatch on the JSON shape of a dataset asset. asset_type is the CSV type."""
    if isinstance(document, list):
        return chunk_pdf(document)
    if "segments" in document:
        return chunk_transcript(document.get("segments") or [])
    if "alt_text" in document or "ocr_text" in document:
        return chunk_image(document)
    if "full_text" in document:
        kind = "submission_text" if asset_type in {"text", "submission"} else "section"
        return chunk_plain_text(str(document.get("full_text") or ""), chunk_type=kind)
    if "full_transcript" in document:
        return chunk_transcript(
            [
                {
                    "start": "0",
                    "end": "0",
                    "text": document.get("full_transcript") or "",
                }
            ]
        )
    return []
