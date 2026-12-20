"""Unit tests for image OCR extraction (PNG, JPG, multi-frame TIFF, rotation, blur)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from app.extraction.router import extract_document


def _make_invoice_image(lines: list[str], size: tuple[int, int] = (1200, 800)) -> Image.Image:
    img = Image.new("RGB", size, color="white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=34)
    y = 70
    for line in lines:
        draw.text((70, y), line, fill="black", font=font)
        y += 60
    return img


def test_extract_png_and_jpg_images(tmp_path: Path) -> None:
    """PNG and JPEG invoices extract text with OCR confidence."""
    img = _make_invoice_image(
        [
            "INVOICE # IMG-2026-42",
            "SUPPLIER: APEX CLOUD SERVICES",
            "TOTAL: 1250.00 USD",
        ]
    )
    png_path = tmp_path / "invoice.png"
    jpg_path = tmp_path / "invoice.jpg"
    img.save(png_path, format="PNG")
    img.save(jpg_path, format="JPEG", quality=95)

    png_doc = extract_document(png_path)
    assert png_doc.source_type == "image"
    assert len(png_doc.pages) == 1
    assert png_doc.pages[0].method == "ocr"
    assert png_doc.pages[0].ocr_confidence is not None
    assert "APEX" in png_doc.pages[0].text.upper()

    jpg_doc = extract_document(jpg_path)
    assert jpg_doc.source_type == "image"
    assert len(jpg_doc.pages) == 1
    assert "1250" in jpg_doc.pages[0].text or "APEX" in jpg_doc.pages[0].text.upper()


def test_extract_multiframe_tiff(tmp_path: Path) -> None:
    """Multi-frame TIFF extracts every frame as a separate PageText."""
    frame1 = _make_invoice_image(["PAGE ONE INVOICE TIFF-01", "SUPPLIER: BETA HARDWARE"])
    frame2 = _make_invoice_image(["PAGE TWO SUMMARY", "TOTAL DUE: 550.00 EUR"])
    tiff_path = tmp_path / "multi.tiff"
    frame1.save(tiff_path, format="TIFF", save_all=True, append_images=[frame2])

    doc = extract_document(tiff_path)
    assert doc.source_type == "image"
    assert len(doc.pages) == 2
    assert [p.page_no for p in doc.pages] == [1, 2]
    assert "BETA" in doc.pages[0].text.upper()
    assert "550" in doc.pages[1].text or "SUMMARY" in doc.pages[1].text.upper()


def test_extract_rotated_image_recovers_text(tmp_path: Path) -> None:
    """90-degree rotated invoice image is oriented and OCR'd."""
    img = _make_invoice_image(
        [
            "INVOICE NUMBER ROT-777",
            "VENDOR: HORIZON MEDICAL",
            "SUBTOTAL 300.00",
            "TAX 30.00",
            "TOTAL 330.00 USD",
        ],
        size=(1200, 900),
    )
    rotated = img.rotate(90, expand=True)
    rot_path = tmp_path / "rotated.png"
    rotated.save(rot_path, format="PNG")

    doc = extract_document(rot_path)
    assert doc.source_type == "image"
    assert len(doc.pages) == 1
    upper_text = doc.pages[0].text.upper()
    assert "HORIZON" in upper_text or "ROT-777" in upper_text or "330" in upper_text


def test_extract_blurry_low_contrast_emits_low_ocr_quality_warning(tmp_path: Path) -> None:
    """Blurry, low-contrast image emits low_ocr_quality warning."""
    img = _make_invoice_image(["INVOICE BLUR-01", "TOTAL 99.00 USD"], size=(900, 600))
    # Severe Gaussian blur + extreme low contrast
    blurry = img.filter(ImageFilter.GaussianBlur(radius=9))
    low_contrast = ImageEnhance.Contrast(blurry).enhance(0.12)
    blur_path = tmp_path / "blurry.png"
    low_contrast.save(blur_path, format="PNG")

    doc = extract_document(blur_path)
    assert doc.source_type == "image"
    assert "low_ocr_quality" in doc.warnings
