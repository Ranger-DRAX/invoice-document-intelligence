"""Failure-path tests for corrupted, encrypted, empty, and unreadable files."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest

from app.exceptions import CorruptFileError, UnsupportedFormat
from app.extraction.router import extract_document


def test_zero_byte_file_raises_corrupt_file(tmp_path: Path) -> None:
    """0-byte file fails cleanly with CorruptFileError."""
    p = tmp_path / "empty.pdf"
    p.write_bytes(b"")
    with pytest.raises(CorruptFileError):
        extract_document(p)


def test_corrupted_pdf_raises_corrupt_file(tmp_path: Path) -> None:
    """Malformed PDF bytes fail cleanly with CorruptFileError."""
    p = tmp_path / "corrupt.pdf"
    p.write_bytes(b"%PDF-1.4\n%%corrupted garbage stream")
    with pytest.raises(CorruptFileError):
        extract_document(p)


def test_password_protected_pdf_raises_corrupt_file(tmp_path: Path) -> None:
    """Password-protected PDF raises CorruptFileError."""
    p = tmp_path / "encrypted.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Secret Invoice")
    pdf.save(
        str(p),
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="user123",
    )
    pdf.close()

    with pytest.raises(CorruptFileError, match="password"):
        extract_document(p)


def test_truncated_images_raise_corrupt_file(tmp_path: Path) -> None:
    """Truncated PNG and JPEG headers raise CorruptFileError."""
    bad_png = tmp_path / "trunc.png"
    bad_png.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00")
    with pytest.raises(CorruptFileError):
        extract_document(bad_png)

    bad_jpg = tmp_path / "trunc.jpg"
    bad_jpg.write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00")
    with pytest.raises(CorruptFileError):
        extract_document(bad_jpg)


def test_corrupt_xlsx_and_unsupported_binary(tmp_path: Path) -> None:
    """Fake XLSX and unknown binary payloads raise typed exceptions."""
    fake_xlsx = tmp_path / "broken.xlsx"
    fake_xlsx.write_bytes(b"not an excel zip file")
    with pytest.raises(CorruptFileError):
        extract_document(fake_xlsx)

    unknown_bin = tmp_path / "garbage.dat"
    unknown_bin.write_bytes(bytes(range(256)))
    with pytest.raises(UnsupportedFormat):
        extract_document(unknown_bin)


def test_unreadable_binary_csv_raises_error(tmp_path: Path) -> None:
    """NUL-containing binary data masquerading as CSV fails cleanly."""
    bad_csv = tmp_path / "binary.csv"
    bad_csv.write_bytes(b"\x00\x01\x02\xff\xfe\xfd\x00\x89\x90")
    with pytest.raises((CorruptFileError, UnsupportedFormat)):
        extract_document(bad_csv)
