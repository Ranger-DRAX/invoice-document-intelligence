"""PDF extractor with per-page text-layer vs 300 DPI OCR fallback."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Literal

import pymupdf
from pdf2image import convert_from_path

from app.config import Settings, get_settings
from app.exceptions import CorruptFileError, OcrFailed
from app.extraction.image_ocr import ocr_pil_image
from app.schemas.document_text import DocumentText, PageText

_MIN_TEXT_LAYER_CHARS = 30


def _resolve_poppler_path(settings: Settings) -> str | None:
    if settings.poppler_path:
        p = Path(settings.poppler_path)
        if p.exists():
            return str(p)
    found = shutil.which("pdftoppm")
    if found:
        return str(Path(found).parent)
    scoop_shims = Path.home() / "scoop" / "shims"
    if (scoop_shims / "pdftoppm.exe").exists():
        return str(scoop_shims)
    return None


def extract_pdf(path: Path, settings: Settings | None = None) -> DocumentText:
    """Extract PDF pages using text layer when present, falling back to 300 DPI OCR per page."""
    cfg = settings or get_settings()
    pages: list[PageText] = []
    warnings: list[str] = []

    try:
        pdf_doc: Any = pymupdf.open(path)  # type: ignore[no-untyped-call]
    except Exception as exc:
        raise CorruptFileError(f"Failed to open PDF '{path.name}': {exc}") from exc

    try:
        if pdf_doc.is_encrypted or pdf_doc.needs_pass:
            raise CorruptFileError(f"PDF '{path.name}' is password-protected.")
        if pdf_doc.page_count == 0:
            raise CorruptFileError(f"PDF '{path.name}' contains 0 pages.")

        poppler_dir: str | None = None
        for idx in range(pdf_doc.page_count):
            page_no = idx + 1
            page = pdf_doc.load_page(idx)
            raw_text = str(page.get_text("text") or "").strip()
            non_ws_len = len("".join(raw_text.split()))

            if non_ws_len >= _MIN_TEXT_LAYER_CHARS:
                pages.append(
                    PageText(
                        page_no=page_no,
                        text=raw_text,
                        method="text_layer",
                        ocr_confidence=None,
                    )
                )
                continue

            if poppler_dir is None:
                poppler_dir = _resolve_poppler_path(cfg)
                if poppler_dir is None:
                    raise OcrFailed(
                        "Poppler (pdftoppm) not found on PATH or POPPLER_PATH for PDF OCR."
                    )

            try:
                rendered = convert_from_path(
                    str(path),
                    dpi=300,
                    first_page=page_no,
                    last_page=page_no,
                    poppler_path=poppler_dir,
                )
            except Exception as exc:
                raise OcrFailed(
                    f"Poppler failed to rasterize page {page_no} of '{path.name}': {exc}"
                ) from exc

            if not rendered:
                raise OcrFailed(f"Poppler returned no image for page {page_no} of '{path.name}'.")

            ocr_text, ocr_conf, page_warnings = ocr_pil_image(rendered[0], settings=cfg)
            pages.append(
                PageText(
                    page_no=page_no,
                    text=ocr_text,
                    method="ocr",
                    ocr_confidence=ocr_conf,
                )
            )
            for w in page_warnings:
                if w not in warnings:
                    warnings.append(w)
    finally:
        pdf_doc.close()

    methods = {p.method for p in pages}
    source_type: Literal["pdf_digital", "pdf_scanned", "pdf_mixed"]
    if methods == {"text_layer"}:
        source_type = "pdf_digital"
    elif methods == {"ocr"}:
        source_type = "pdf_scanned"
    else:
        source_type = "pdf_mixed"

    return DocumentText(
        source_type=source_type,
        pages=pages,
        sheets=[],
        warnings=warnings,
    )
