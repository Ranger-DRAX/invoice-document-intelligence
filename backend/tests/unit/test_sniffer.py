"""Unit tests for magic-byte file sniffer."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.exceptions import CorruptFileError, UnsupportedFormat
from app.extraction.sniffer import sniff_bytes


def _make_minimal_xlsx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
    return buf.getvalue()


def test_sniff_pdf_ignores_wrong_extension() -> None:
    """Magic bytes determine type even if extension is misleading."""
    result = sniff_bytes(b"%PDF-1.7\n...", filename="invoice.jpg")
    assert result.file_type == "pdf"
    assert result.subtype == "pdf"
    assert result.mime_type == "application/pdf"


def test_sniff_images() -> None:
    """PNG, JPEG, and both TIFF byte orders are recognized."""
    assert sniff_bytes(b"\x89PNG\r\n\x1a\n123", "a.png").subtype == "png"
    assert sniff_bytes(b"\xff\xd8\xff\xe0123", "a.jpg").subtype == "jpeg"
    assert sniff_bytes(b"II*\x00123", "a.tif").subtype == "tiff"
    assert sniff_bytes(b"MM\x00*123", "a.tiff").subtype == "tiff"


def test_sniff_spreadsheets() -> None:
    """XLSX, XLS, and CSV formats are identified accurately."""
    xlsx = sniff_bytes(_make_minimal_xlsx_bytes(), "inv.xlsx")
    assert (xlsx.file_type, xlsx.subtype) == ("spreadsheet", "xlsx")

    xls = sniff_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "inv.xls")
    assert (xls.file_type, xls.subtype) == ("spreadsheet", "xls")

    csv = sniff_bytes(b"item;qty;price\nWidget;2;10.00\n", "inv.csv")
    assert (csv.file_type, csv.subtype) == ("spreadsheet", "csv")


def test_sniff_rejects_empty_corrupt_and_unsupported() -> None:
    """Empty, mismatched-magic, non-XLSX zip, and binary garbage raise typed errors."""
    with pytest.raises(CorruptFileError):
        sniff_bytes(b"", "empty.pdf")

    with pytest.raises(CorruptFileError):
        sniff_bytes(b"not really a pdf", "fake.pdf")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "hello")
    with pytest.raises(UnsupportedFormat):
        sniff_bytes(buf.getvalue(), "archive.zip")

    with pytest.raises(UnsupportedFormat):
        sniff_bytes(bytes(range(256)), "mystery.bin")
