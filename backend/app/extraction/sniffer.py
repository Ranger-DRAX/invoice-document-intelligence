"""Magic-byte file sniffer that identifies file type without trusting extensions."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.exceptions import CorruptFileError, UnsupportedFormat


@dataclass(frozen=True)
class SniffedFile:
    """Detected file metadata from magic-byte inspection."""

    file_type: str  # "pdf" | "image" | "spreadsheet"
    subtype: str  # "pdf" | "png" | "jpeg" | "tiff" | "xlsx" | "xls" | "csv"
    mime_type: str


def _looks_like_xlsx(data: bytes) -> bool:
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            return "[Content_Types].xml" in names and any(n.startswith("xl/") for n in names)
    except zipfile.BadZipFile:
        return False


def _looks_like_csv_or_text(data: bytes) -> bool:
    if not data or b"\x00" in data[:1024]:
        return False
    sample = data[:4096]
    # Reject obvious binary control chars other than tab/newline/CR
    bad_ctrl = sum(1 for b in sample if b < 32 and b not in (9, 10, 13))
    if bad_ctrl > 0:
        return False
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = sample.decode(enc)
            if any(delim in text for delim in (",", ";", "\t")) or "\n" in text:
                return True
        except UnicodeDecodeError:
            continue
    return False


def sniff_bytes(data: bytes, filename: str = "") -> SniffedFile:
    """Identify file format from magic bytes (strictly ignoring misleading extensions)."""
    if not data:
        raise CorruptFileError("Uploaded file is empty (0 bytes).")

    if data.startswith(b"%PDF-"):
        return SniffedFile(file_type="pdf", subtype="pdf", mime_type="application/pdf")

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return SniffedFile(file_type="image", subtype="png", mime_type="image/png")

    if data.startswith(b"\xff\xd8\xff"):
        return SniffedFile(file_type="image", subtype="jpeg", mime_type="image/jpeg")

    if data.startswith((b"II*\x00", b"MM\x00*")):
        return SniffedFile(file_type="image", subtype="tiff", mime_type="image/tiff")

    if data.startswith(b"PK\x03\x04"):
        if _looks_like_xlsx(data):
            return SniffedFile(
                file_type="spreadsheet",
                subtype="xlsx",
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        raise UnsupportedFormat(f"ZIP archive '{filename}' is not a valid XLSX workbook.")

    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return SniffedFile(
            file_type="spreadsheet",
            subtype="xls",
            mime_type="application/vnd.ms-excel",
        )

    ext = Path(filename).suffix.lower()
    if ext in {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".xlsx", ".xls"}:
        # Magic bytes did not match the claimed binary format
        if _looks_like_csv_or_text(data) and ext == ".csv":
            return SniffedFile(file_type="spreadsheet", subtype="csv", mime_type="text/csv")
        raise CorruptFileError(
            f"File '{filename}' has mismatched or corrupted magic bytes for '{ext}'."
        )

    if ext == ".csv" or _looks_like_csv_or_text(data):
        return SniffedFile(file_type="spreadsheet", subtype="csv", mime_type="text/csv")

    raise UnsupportedFormat(f"Unsupported or unrecognized file format for '{filename}'.")


def sniff_bytes_best_effort(data: bytes, filename: str = "") -> SniffedFile:
    """Sniff file type at upload time without failing ingestion on malformed files."""
    try:
        return sniff_bytes(data, filename=filename)
    except CorruptFileError:
        return SniffedFile(
            file_type="unknown", subtype="corrupt", mime_type="application/octet-stream"
        )
    except UnsupportedFormat:
        return SniffedFile(
            file_type="unknown", subtype="unsupported", mime_type="application/octet-stream"
        )
