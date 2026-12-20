"""Document text chunking by page/sheet or ~500-token sliding windows."""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.document_text import DocumentText


@dataclass(frozen=True)
class TextChunk:
    """Single searchable text chunk."""

    chunk_no: int
    page_no: int | None
    text: str


def _split_words_into_windows(text: str, max_tokens: int, overlap_tokens: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    if len(words) <= max_tokens:
        return [" ".join(words)]

    step = max(1, max_tokens - overlap_tokens)
    windows: list[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + max_tokens)
        windows.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start += step
    return windows


def chunk_document_text(
    doc: DocumentText,
    *,
    max_tokens: int = 500,
    overlap_tokens: int = 50,
) -> list[TextChunk]:
    """Split DocumentText into page/sheet-aligned chunks of at most ~max_tokens words."""
    chunks: list[TextChunk] = []
    chunk_no = 0

    if doc.pages:
        for page in doc.pages:
            for window in _split_words_into_windows(page.text, max_tokens, overlap_tokens):
                chunks.append(TextChunk(chunk_no=chunk_no, page_no=page.page_no, text=window))
                chunk_no += 1
    else:
        for sheet_idx, sheet in enumerate(doc.sheets, start=1):
            prefixed = f"[Sheet: {sheet.name}]\n{sheet.text}".strip()
            for window in _split_words_into_windows(prefixed, max_tokens, overlap_tokens):
                chunks.append(TextChunk(chunk_no=chunk_no, page_no=sheet_idx, text=window))
                chunk_no += 1

    return chunks
