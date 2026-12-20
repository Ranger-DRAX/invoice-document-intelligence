"""Spreadsheet extraction for XLSX, legacy XLS, and CSV files."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import chardet
import openpyxl
import xlrd

from app.exceptions import CorruptFileError
from app.schemas.document_text import DocumentText, SheetText


def _is_numeric_like(val: str) -> bool:
    cleaned = val.strip().replace(",", "").replace(".", "").lstrip("+-")
    return bool(cleaned) and cleaned.isdigit()


def _detect_header_row(rows: list[list[Any]]) -> int | None:
    """Find the most plausible 0-based header row index."""
    first_non_empty: int | None = None
    for idx, row in enumerate(rows[:25]):
        non_empty = [str(c).strip() for c in row if c is not None and str(c).strip() != ""]
        if not non_empty:
            continue
        if first_non_empty is None:
            first_non_empty = idx
        if len(non_empty) >= 2:
            text_cells = sum(1 for c in non_empty if not _is_numeric_like(c))
            if text_cells >= len(non_empty) / 2:
                return idx
    return first_non_empty


def _format_rows(rows: list[list[Any]]) -> tuple[int | None, str]:
    header_row = _detect_header_row(rows)
    if header_row is None:
        return None, ""

    lines: list[str] = []
    for row in rows[header_row:]:
        cells = ["" if c is None else str(c).strip() for c in row]
        while cells and cells[-1] == "":
            cells.pop()
        if any(cells):
            lines.append(" | ".join(cells))
    return header_row, "\n".join(lines)


def _extract_xlsx(path: Path) -> DocumentText:
    sheets: list[SheetText] = []
    warnings: list[str] = []
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        raise CorruptFileError(f"Failed to read XLSX '{path.name}': {exc}") from exc

    try:
        for name in wb.sheetnames:
            ws = wb[name]
            rows = [list(row) for row in ws.iter_rows(values_only=True)]
            header_row, text = _format_rows(rows)
            if not text:
                warnings.append(f"empty_sheet:{name}")
            sheets.append(SheetText(name=name, header_row=header_row, text=text))
    except Exception as exc:
        raise CorruptFileError(f"Failed while parsing XLSX '{path.name}': {exc}") from exc
    finally:
        wb.close()

    return DocumentText(source_type="spreadsheet", pages=[], sheets=sheets, warnings=warnings)


def _extract_xls(path: Path) -> DocumentText:
    sheets: list[SheetText] = []
    warnings: list[str] = []
    try:
        wb = xlrd.open_workbook(str(path))
    except Exception as exc:
        raise CorruptFileError(f"Failed to read XLS '{path.name}': {exc}") from exc

    for sheet in wb.sheets():
        rows = [sheet.row_values(r) for r in range(sheet.nrows)]
        header_row, text = _format_rows(rows)
        if not text:
            warnings.append(f"empty_sheet:{sheet.name}")
        sheets.append(SheetText(name=sheet.name, header_row=header_row, text=text))

    return DocumentText(source_type="spreadsheet", pages=[], sheets=sheets, warnings=warnings)


def _decode_csv_bytes(raw: bytes, filename: str) -> str:
    if not raw or b"\x00" in raw[:1024]:
        raise CorruptFileError(f"CSV '{filename}' is empty or contains binary NUL bytes.")

    bad_ctrl = sum(1 for b in raw[:4096] if b < 32 and b not in (9, 10, 13))
    if bad_ctrl > 0:
        raise CorruptFileError(f"CSV '{filename}' contains non-text control characters.")

    detected = chardet.detect(raw[:16384])
    candidates: list[str] = ["utf-8-sig"]
    enc = detected.get("encoding")
    if isinstance(enc, str) and enc:
        candidates.append(enc)
    candidates.extend(["utf-8", "cp1252", "latin-1"])

    seen: set[str] = set()
    for candidate in candidates:
        norm = candidate.lower()
        if norm in seen:
            continue
        seen.add(norm)
        try:
            return raw.decode(candidate)
        except (UnicodeDecodeError, LookupError):
            continue

    raise CorruptFileError(f"Unable to decode CSV '{filename}' with supported text encodings.")


def _detect_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in (";", ",", "\t", "|")}
        best = max(counts, key=lambda d: counts[d])
        return best if counts[best] > 0 else ","


def _extract_csv(path: Path) -> DocumentText:
    raw = path.read_bytes()
    decoded = _decode_csv_bytes(raw, path.name)
    delimiter = _detect_delimiter(decoded[:4096])

    reader = csv.reader(decoded.splitlines(), delimiter=delimiter)
    rows: list[list[Any]] = [list(r) for r in reader]
    header_row, text = _format_rows(rows)

    warnings: list[str] = []
    if not text:
        warnings.append("empty_sheet:csv")

    return DocumentText(
        source_type="spreadsheet",
        pages=[],
        sheets=[SheetText(name="csv", header_row=header_row, text=text)],
        warnings=warnings,
    )


def extract_spreadsheet(path: Path, subtype: str) -> DocumentText:
    """Dispatch XLSX, legacy XLS, or CSV spreadsheet extraction."""
    if subtype == "xlsx":
        return _extract_xlsx(path)
    if subtype == "xls":
        return _extract_xls(path)
    if subtype == "csv":
        return _extract_csv(path)
    raise CorruptFileError(f"Unsupported spreadsheet subtype '{subtype}' for '{path.name}'.")
