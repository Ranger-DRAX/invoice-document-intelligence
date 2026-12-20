"""Unit tests for PDF extraction (digital, scanned, mixed, multi-page)."""

from __future__ import annotations

import io
from pathlib import Path

import fitz
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from app.extraction.router import extract_document


def _make_digital_pdf(path: Path, pages: list[list[str]]) -> None:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    for page_lines in pages:
        y = 740
        for line in page_lines:
            c.drawString(72, y, line)
            y -= 20
        c.showPage()
    c.save()


def _render_text_image(lines: list[str]) -> bytes:
    img = Image.new("RGB", (1200, 900), color="white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=32)
    y = 80
    for line in lines:
        draw.text((80, y), line, fill="black", font=font)
        y += 55
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_extract_digital_multipage_pdf(tmp_path: Path) -> None:
    """Multi-page digital PDF uses text_layer with null ocr_confidence."""
    pdf_path = tmp_path / "digital_multi.pdf"
    _make_digital_pdf(
        pdf_path,
        [
            [
                "INVOICE INV-2026-001",
                "Supplier: Acme Industrial Supplies Ltd",
                "Customer: CareGuide Health Inc",
                "Date: 2026-03-15",
            ],
            [
                "Line Items Continued",
                "Widget Alpha Qty 2 Unit Price 50.00 Amount 100.00",
                "Subtotal: 100.00 Tax: 10.00 Total: 110.00 USD",
            ],
        ],
    )

    doc = extract_document(pdf_path)
    assert doc.source_type == "pdf_digital"
    assert len(doc.pages) == 2
    assert all(p.method == "text_layer" for p in doc.pages)
    assert all(p.ocr_confidence is None for p in doc.pages)
    assert "INV-2026-001" in doc.pages[0].text
    assert "Total: 110.00 USD" in doc.pages[1].text


def test_extract_scanned_pdf_uses_ocr(tmp_path: Path) -> None:
    """Scanned PDF with image-only pages falls back to 300 DPI OCR."""
    pdf_path = tmp_path / "scanned.pdf"
    img_bytes = _render_text_image(
        [
            "INVOICE NO: SC-9981",
            "SUPPLIER: NORTHSTAR LOGISTICS",
            "TOTAL AMOUNT: 450.00 USD",
        ]
    )
    pdf = fitz.open()
    page = pdf.new_page(width=612, height=792)
    page.insert_image(fitz.Rect(36, 36, 576, 460), stream=img_bytes)
    pdf.save(str(pdf_path))
    pdf.close()

    doc = extract_document(pdf_path)
    assert doc.source_type == "pdf_scanned"
    assert len(doc.pages) == 1
    assert doc.pages[0].method == "ocr"
    assert doc.pages[0].ocr_confidence is not None
    assert doc.pages[0].ocr_confidence > 0
    assert "SC-9981" in doc.pages[0].text or "NORTHSTAR" in doc.pages[0].text.upper()


def test_extract_mixed_pdf_per_page_decision(tmp_path: Path) -> None:
    """Mixed PDF uses text_layer on digital pages and OCR on scanned pages."""
    pdf_path = tmp_path / "mixed.pdf"
    digital_tmp = tmp_path / "page1.pdf"
    _make_digital_pdf(
        digital_tmp,
        [["INVOICE MIX-100", "Supplier: Digital Corp", "Customer: CareGuide", "Subtotal: 200.00"]],
    )
    pdf = fitz.open(str(digital_tmp))
    img_bytes = _render_text_image(
        ["PAGE 2 SCANNED ATTACHMENT", "TAX: 20.00 USD", "GRAND TOTAL: 220.00 USD"]
    )
    page2 = pdf.new_page(width=612, height=792)
    page2.insert_image(fitz.Rect(36, 36, 576, 460), stream=img_bytes)
    pdf.save(str(pdf_path))
    pdf.close()

    doc = extract_document(pdf_path)
    assert doc.source_type == "pdf_mixed"
    assert len(doc.pages) == 2
    assert doc.pages[0].method == "text_layer"
    assert doc.pages[0].ocr_confidence is None
    assert doc.pages[1].method == "ocr"
    assert doc.pages[1].ocr_confidence is not None
    assert "Digital Corp" in doc.pages[0].text
    assert "220.00" in doc.pages[1].text or "TOTAL" in doc.pages[1].text.upper()
