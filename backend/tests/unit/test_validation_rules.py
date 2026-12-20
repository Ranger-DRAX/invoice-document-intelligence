"""Table-driven unit tests for every validation rule and boundary condition."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.schemas.api import DocumentStatus
from app.schemas.extraction import ExtractedField, ExtractionResult, LineItemExtracted
from app.validation.duplicates import InMemoryDuplicateRepository
from app.validation.engine import validate_extraction
from app.validation.rules import (
    check_currency,
    check_date,
    check_line_items_math,
    check_numeric_sanity,
    check_required_fields,
    check_tax_rate,
    check_totals_math,
)


def _valid_extraction(ref_date: date = date(2026, 5, 1)) -> ExtractionResult:
    return ExtractionResult(
        invoice_number=ExtractedField[str](
            value="INV-100", confidence=0.95, evidence="INV-100", page=1
        ),
        invoice_date=ExtractedField[date](
            value=ref_date, confidence=0.95, evidence="2026-05-01", page=1
        ),
        supplier_name=ExtractedField[str](
            value="Acme Corp", confidence=0.95, evidence="Acme Corp", page=1
        ),
        customer_name=ExtractedField[str](
            value="CareGuide Inc", confidence=0.95, evidence="CareGuide Inc", page=1
        ),
        subtotal=ExtractedField[Decimal](
            value=Decimal("100.00"), confidence=0.95, evidence="100.00", page=1
        ),
        tax=ExtractedField[Decimal](
            value=Decimal("10.00"), confidence=0.95, evidence="10.00", page=1
        ),
        total=ExtractedField[Decimal](
            value=Decimal("110.00"), confidence=0.95, evidence="110.00", page=1
        ),
        currency=ExtractedField[str](value="USD", confidence=0.98, evidence="USD", page=1),
        line_items=[
            LineItemExtracted(
                description="Widget",
                quantity=Decimal("2"),
                unit_price=Decimal("50.00"),
                amount=Decimal("100.00"),
                confidence=0.95,
                evidence="Widget 2 50.00 100.00",
                page=1,
            )
        ],
    )


@pytest.mark.parametrize(
    "missing_field",
    ["invoice_number", "invoice_date", "supplier_name", "total", "currency"],
)
def test_required_fields_rule(missing_field: str) -> None:
    """Missing any required field emits an error ValidationIssue."""
    res = _valid_extraction()
    setattr(res, missing_field, ExtractedField(value=None, confidence=0.0))
    issues = check_required_fields(res)
    assert any(i.field == missing_field and i.severity == "error" for i in issues)


@pytest.mark.parametrize(
    ("sub", "tax", "tot", "expect_error"),
    [
        (Decimal("100.00"), Decimal("10.00"), Decimal("110.00"), False),
        (Decimal("100.00"), Decimal("10.00"), Decimal("110.01"), False),  # 0.01 boundary
        (Decimal("100.00"), Decimal("10.00"), Decimal("109.99"), False),  # 0.01 boundary
        (Decimal("100.00"), Decimal("10.00"), Decimal("110.02"), True),  # > 0.01 fails
        (Decimal("100.00"), Decimal("10.00"), Decimal("109.98"), True),  # > 0.01 fails
    ],
)
def test_subtotal_plus_tax_equals_total_boundaries(
    sub: Decimal, tax: Decimal, tot: Decimal, expect_error: bool
) -> None:
    """Subtotal + tax = total respects exact 0.01 tolerance boundary."""
    res = _valid_extraction()
    res.subtotal.value = sub
    res.tax.value = tax
    res.total.value = tot
    issues = check_totals_math(res)
    has_err = any(i.code == "TOTAL_MISMATCH" and i.severity == "error" for i in issues)
    assert has_err is expect_error


@pytest.mark.parametrize(
    ("qty", "unit_price", "amount", "expect_line_err"),
    [
        (Decimal("2"), Decimal("50.00"), Decimal("100.00"), False),
        (Decimal("3"), Decimal("33.33"), Decimal("100.00"), False),  # 99.99 vs 100.00 -> 0.01 ok
        (Decimal("3"), Decimal("33.33"), Decimal("100.01"), True),  # diff 0.02 -> error
    ],
)
def test_line_item_qty_times_unit_price_boundaries(
    qty: Decimal, unit_price: Decimal, amount: Decimal, expect_line_err: bool
) -> None:
    """qty * unit_price = amount respects 0.01 tolerance."""
    res = _valid_extraction()
    res.line_items = [
        LineItemExtracted(
            description="Item", quantity=qty, unit_price=unit_price, amount=amount, confidence=0.95
        )
    ]
    issues = check_line_items_math(res)
    has_err = any(i.code == "LINE_ITEM_MATH_MISMATCH" for i in issues)
    assert has_err is expect_line_err


@pytest.mark.parametrize(
    ("line_amounts", "subtotal", "expect_err"),
    [
        ([Decimal("40.00"), Decimal("60.00")], Decimal("100.00"), False),
        ([Decimal("40.00"), Decimal("60.01")], Decimal("100.00"), False),  # 0.01 ok
        ([Decimal("40.00"), Decimal("60.02")], Decimal("100.00"), True),  # 0.02 fail
    ],
)
def test_sum_of_line_items_equals_subtotal_boundaries(
    line_amounts: list[Decimal], subtotal: Decimal, expect_err: bool
) -> None:
    """sum(line_items) = subtotal respects 0.01 tolerance."""
    res = _valid_extraction()
    res.subtotal.value = subtotal
    res.line_items = [
        LineItemExtracted(description=f"Item {idx}", amount=amt, confidence=0.95)
        for idx, amt in enumerate(line_amounts)
    ]
    issues = check_line_items_math(res)
    has_err = any(i.code == "LINE_ITEMS_SUBTOTAL_MISMATCH" for i in issues)
    assert has_err is expect_err


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("subtotal", Decimal("-10.00")),
        ("tax", Decimal("-1.00")),
        ("total", Decimal("-100.00")),
    ],
)
def test_negative_amounts_flagged_as_error(field_name: str, value: Decimal) -> None:
    """Negative monetary amounts produce NEGATIVE_AMOUNT errors."""
    res = _valid_extraction()
    getattr(res, field_name).value = value
    issues = check_numeric_sanity(res)
    assert any(i.code == "NEGATIVE_AMOUNT" and i.field == field_name for i in issues)


def test_negative_line_item_and_zero_total() -> None:
    """Negative line item values error; zero total warns."""
    res = _valid_extraction()
    res.total.value = Decimal("0.00")
    res.line_items[0].quantity = Decimal("-2")
    issues = check_numeric_sanity(res)
    assert any(i.code == "ZERO_TOTAL" and i.severity == "warning" for i in issues)
    assert any(i.code == "NEGATIVE_AMOUNT" and "line_items[0]" in i.field for i in issues)


@pytest.mark.parametrize(
    ("days_offset", "expect_err"),
    [
        (-5, False),
        (0, False),
        (1, True),
    ],
)
def test_future_invoice_date_rule(days_offset: int, expect_err: bool) -> None:
    """Dates strictly after reference date fail; today and past pass."""
    today = date(2026, 6, 15)
    res = _valid_extraction(ref_date=today + timedelta(days=days_offset))
    issues = check_date(res, reference_date=today)
    assert any(i.code == "FUTURE_INVOICE_DATE" for i in issues) is expect_err


@pytest.mark.parametrize(
    ("currency", "expect_err"),
    [
        ("USD", False),
        ("EUR", False),
        ("ZZZ", True),
        ("DOLLARS", True),
    ],
)
def test_currency_rule(currency: str, expect_err: bool) -> None:
    """Non-ISO-4217 currency codes produce INVALID_CURRENCY error."""
    res = _valid_extraction()
    res.currency.value = currency
    issues = check_currency(res)
    assert any(i.code == "INVALID_CURRENCY" for i in issues) is expect_err


@pytest.mark.parametrize(
    ("subtotal", "tax", "expected_severity"),
    [
        (Decimal("100.00"), Decimal("20.00"), None),  # 20% normal
        (Decimal("100.00"), Decimal("35.00"), None),  # 35% boundary
        (Decimal("100.00"), Decimal("40.00"), "warning"),  # > 35% warning
        (Decimal("100.00"), Decimal("60.00"), "error"),  # > 50% error
    ],
)
def test_implausible_tax_rate_rule(
    subtotal: Decimal, tax: Decimal, expected_severity: str | None
) -> None:
    """Implausible tax rates warn above 35% and error above 50%."""
    res = _valid_extraction()
    res.subtotal.value = subtotal
    res.tax.value = tax
    issues = check_tax_rate(res)
    if expected_severity is None:
        assert issues == []
    else:
        assert len(issues) == 1
        assert issues[0].code == "IMPLAUSIBLE_TAX_RATE"
        assert issues[0].severity == expected_severity


def test_engine_status_completed_vs_needs_review() -> None:
    """Clean extraction yields COMPLETED; low confidence or error yields NEEDS_REVIEW."""
    repo = InMemoryDuplicateRepository()
    clean = _valid_extraction()
    outcome_ok = validate_extraction(
        clean,
        document_id="doc-1",
        sha256="abc123",
        duplicate_repo=repo,
        reference_date=date(2026, 5, 10),
    )
    assert outcome_ok.status == DocumentStatus.COMPLETED
    assert outcome_ok.issues == []

    low_conf = _valid_extraction()
    low_conf.total.confidence = 0.50
    outcome_low = validate_extraction(
        low_conf,
        document_id="doc-2",
        sha256="def456",
        duplicate_repo=repo,
        reference_date=date(2026, 5, 10),
    )
    assert outcome_low.status == DocumentStatus.NEEDS_REVIEW
    assert any(i.code == "LOW_CONFIDENCE" for i in outcome_low.issues)
