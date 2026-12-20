"""Unit tests for spreadsheet extraction (XLSX, XLS, CSV, empty sheets)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import xlwt

from app.extraction.router import extract_document


def test_extract_multisheet_xlsx_with_empty_sheet(tmp_path: Path) -> None:
    """Multi-sheet XLSX detects header rows and warns on empty sheets."""
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "InvoiceHeader"
    ws1.append(["Company Export"])
    ws1.append([])
    ws1.append(["Invoice Number", "Supplier", "Total", "Currency"])
    ws1.append(["INV-XLSX-1", "Nordic Paper AB", "420.50", "EUR"])

    ws2 = wb.create_sheet("LineItems")
    ws2.append(["Description", "Quantity", "Unit Price", "Amount"])
    ws2.append(["A4 Paper Box", 10, 42.05, 420.50])

    wb.create_sheet("EmptyNotes")

    xlsx_path = tmp_path / "invoice.xlsx"
    wb.save(xlsx_path)

    doc = extract_document(xlsx_path)
    assert doc.source_type == "spreadsheet"
    assert len(doc.sheets) == 3
    assert doc.sheets[0].name == "InvoiceHeader"
    assert doc.sheets[0].header_row == 2
    assert "Nordic Paper AB" in doc.sheets[0].text
    assert doc.sheets[1].name == "LineItems"
    assert doc.sheets[1].header_row == 0
    assert "A4 Paper Box" in doc.sheets[1].text
    assert any(w.startswith("empty_sheet:EmptyNotes") for w in doc.warnings)


def test_extract_legacy_xls(tmp_path: Path) -> None:
    """Legacy BIFF8 .xls workbook is parsed into SheetText entries."""
    wb = xlwt.Workbook()
    ws = wb.add_sheet("LegacyInvoice")
    ws.write(0, 0, "Invoice No")
    ws.write(0, 1, "Supplier")
    ws.write(0, 2, "Total")
    ws.write(1, 0, "XLS-2026-9")
    ws.write(1, 1, "OldMill Logistics")
    ws.write(1, 2, 875.25)

    xls_path = tmp_path / "legacy.xls"
    wb.save(str(xls_path))

    doc = extract_document(xls_path)
    assert doc.source_type == "spreadsheet"
    assert len(doc.sheets) == 1
    assert doc.sheets[0].name == "LegacyInvoice"
    assert doc.sheets[0].header_row == 0
    assert "OldMill Logistics" in doc.sheets[0].text
    assert "875.25" in doc.sheets[0].text


def test_extract_csv_semicolon_non_utf8_encoding(tmp_path: Path) -> None:
    """CSV with ';' delimiter and Windows-1252 encoding parses cleanly."""
    csv_text = (
        "InvoiceNumber;Supplier;Customer;Total;Currency\n"
        "INV-DE-88;Müller Büro GmbH;CareGuide AG;199.95;EUR\n"
    )
    csv_path = tmp_path / "german_invoice.csv"
    csv_path.write_bytes(csv_text.encode("cp1252"))

    doc = extract_document(csv_path)
    assert doc.source_type == "spreadsheet"
    assert len(doc.sheets) == 1
    assert doc.sheets[0].header_row == 0
    assert "Müller Büro GmbH" in doc.sheets[0].text
    assert "199.95" in doc.sheets[0].text
