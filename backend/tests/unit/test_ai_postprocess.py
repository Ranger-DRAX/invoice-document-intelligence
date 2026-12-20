"""Unit tests for AI post-processing: JSON repair, Decimal parsing, dates, ISO 4217."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.ai.postprocess import (
    build_extraction_result,
    cross_check_with_regex,
    is_valid_iso4217,
    normalize_currency,
    parse_decimal,
    parse_iso_date,
    repair_and_parse_json,
)
from app.exceptions import LLMInvalidResponseError
from app.schemas.document_text import DocumentText, SheetText


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1234.56", Decimal("1234.56")),
        ("1,234.56", Decimal("1234.56")),
        ("1.234,56", Decimal("1234.56")),
        ("420,50", Decimal("420.50")),
        ("$ 1,250.00", Decimal("1250.00")),
        ("EUR 99,95", Decimal("99.95")),
        ("1 234,50", Decimal("1234.50")),
        ("(45.00)", Decimal("-45.00")),
        (100, Decimal("100")),
        (None, None),
        ("", None),
        ("N/A", None),
    ],
)
def test_parse_decimal_formats(raw: object, expected: Decimal | None) -> None:
    """US, European, currency-prefixed, and negative number strings parse cleanly."""
    assert parse_decimal(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-03-15", date(2026, 3, 15)),
        ("2026/03/15", date(2026, 3, 15)),
        ("15.03.2026", date(2026, 3, 15)),
        ("15/03/2026", date(2026, 3, 15)),
        ("03/25/2026", date(2026, 3, 25)),
        ("Mar 15, 2026", date(2026, 3, 15)),
        ("15 March 2026", date(2026, 3, 15)),
        (None, None),
        ("", None),
        ("not-a-date", None),
    ],
)
def test_parse_iso_date_formats(raw: object, expected: date | None) -> None:
    """Common invoice date formats normalize to datetime.date."""
    assert parse_iso_date(raw) == expected


def test_normalize_currency_and_iso4217() -> None:
    """Currency normalization and ISO 4217 membership checks."""
    assert normalize_currency("usd") == "USD"
    assert normalize_currency(" € ") == "EUR"
    assert normalize_currency("£") == "GBP"
    assert normalize_currency(None) is None
    assert is_valid_iso4217("USD") is True
    assert is_valid_iso4217("EUR") is True
    assert is_valid_iso4217("XYZ") is False


def test_repair_and_parse_json_handles_fences_and_trailing_commas() -> None:
    """Markdown-fenced JSON with trailing commas is repaired cleanly."""
    raw = """Here is the extraction:
```json
{
  "invoice_number": {"value": "INV-1", "confidence": 0.9, "evidence": "INV-1", "page": 1},
  "line_items": [],
}
```"""
    parsed = repair_and_parse_json(raw)
    assert parsed["invoice_number"]["value"] == "INV-1"
    assert parsed["line_items"] == []


def test_repair_and_parse_json_raises_on_unrecoverable_text() -> None:
    """Non-JSON gibberish raises LLMInvalidResponseError."""
    with pytest.raises(LLMInvalidResponseError):
        repair_and_parse_json("I cannot process this document.")


def test_parse_decimal_and_date_edge_cases() -> None:
    """Handle numeric primitives, comma-thousands, datetime, and non-finite Decimals."""
    assert parse_decimal(Decimal("12.34")) == Decimal("12.34")
    assert parse_decimal(Decimal("NaN")) is None
    assert parse_decimal(True) is None
    assert parse_decimal(12.5) == Decimal("12.5")
    assert parse_decimal("1,000,000") == Decimal("1000000")
    assert parse_decimal("+42.5") == Decimal("42.5")
    assert parse_decimal("-") is None

    assert parse_iso_date(date(2026, 1, 2)) == date(2026, 1, 2)
    assert parse_iso_date(datetime(2026, 1, 2, 10, 30)) == date(2026, 1, 2)


def test_build_extraction_result_warnings_and_regex_on_sheets() -> None:
    """Unparseable dates, non-ISO currencies, bad page/conf, and sheet regex fallback."""
    raw = {
        "invoice_number": "not_a_dict",
        "invoice_date": {
            "value": "32/13/2026",
            "confidence": "bad",
            "evidence": "32/13/2026",
            "page": 0,
        },
        "currency": {"value": "ZZZ", "confidence": 1.5, "evidence": "ZZZ", "page": "x"},
        "line_items": [
            "skip_me",
            {"description": None, "quantity": None, "unit_price": None, "amount": None},
            {
                "description": "Consulting",
                "quantity": "1",
                "unit_price": "50",
                "amount": "50",
                "confidence": 0.9,
                "evidence": "Consulting",
                "page": 1,
            },
        ],
    }
    res = build_extraction_result(raw)
    assert "unparseable_date:32/13/2026" in res.warnings
    assert "non_iso_currency:ZZZ" in res.warnings
    assert res.currency.confidence == 1.0
    assert res.currency.page is None
    assert len(res.line_items) == 1

    doc = DocumentText(
        source_type="spreadsheet",
        sheets=[
            SheetText(
                name="Sheet1",
                header_row=0,
                text="Invoice No: SHT-9001\nInvoice Date: 2026-06-01\nTotal: 50.00",
            )
        ],
    )
    checked = cross_check_with_regex(doc, res)
    assert checked.invoice_number.value == "SHT-9001"
    assert checked.invoice_date.value == date(2026, 6, 1)
