"""Unified extraction router dispatching by magic-byte sniffed type."""

from __future__ import annotations

from pathlib import Path

from app.config import Settings, get_settings
from app.exceptions import CorruptFileError, UnsupportedFormat
from app.extraction.image_ocr import extract_image
from app.extraction.pdf import extract_pdf
from app.extraction.sniffer import sniff_bytes
from app.extraction.spreadsheet import extract_spreadsheet
from app.schemas.document_text import DocumentText


def extract_document(path: Path, settings: Settings | None = None) -> DocumentText:
    """Sniff file magic bytes and extract normalized DocumentText."""
    if not path.exists():
        raise CorruptFileError(f"Stored file '{path}' does not exist.")

    data = path.read_bytes()
    sniffed = sniff_bytes(data, filename=path.name)
    cfg = settings or get_settings()

    if sniffed.file_type == "pdf":
        return extract_pdf(path, settings=cfg)
    if sniffed.file_type == "image":
        return extract_image(path, settings=cfg)
    if sniffed.file_type == "spreadsheet":
        return extract_spreadsheet(path, subtype=sniffed.subtype)

    raise UnsupportedFormat(f"Unsupported file type '{sniffed.file_type}' for '{path.name}'.")
