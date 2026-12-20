"""DocumentText contract produced by the extraction layer."""

from typing import Literal

from pydantic import BaseModel, Field


class PageText(BaseModel):
    """Extracted text for a single document page or image frame."""

    page_no: int = Field(ge=1)
    text: str = ""
    method: Literal["text_layer", "ocr"]
    ocr_confidence: float | None = Field(default=None, ge=0.0, le=100.0)


class SheetText(BaseModel):
    """Extracted text for a single spreadsheet worksheet or CSV table."""

    name: str
    header_row: int | None = Field(default=None, ge=0)
    text: str = ""


class DocumentText(BaseModel):
    """Normalized extraction payload conforming to AGENTS.md Section 5."""

    source_type: Literal["pdf_digital", "pdf_scanned", "pdf_mixed", "image", "spreadsheet"]
    pages: list[PageText] = Field(default_factory=list)
    sheets: list[SheetText] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def combined_text(self) -> str:
        """Return concatenated text across pages and sheets for AI/search consumers."""
        parts: list[str] = []
        for page in self.pages:
            if page.text:
                parts.append(f"[Page {page.page_no}]\n{page.text}")
        for sheet in self.sheets:
            if sheet.text:
                parts.append(f"[Sheet {sheet.name}]\n{sheet.text}")
        return "\n\n".join(parts)
