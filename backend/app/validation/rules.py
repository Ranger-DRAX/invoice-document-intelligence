"""Pure validation rule functions (no network or file I/O)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.ai.postprocess import is_valid_iso4217
from app.schemas.extraction import ExtractionResult
from app.schemas.validation import ValidationIssue

TOLERANCE = Decimal("0.01")
REQUIRED_FIELDS: tuple[str, ...] = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "total",
    "currency",
)
LOW_CONFIDENCE_THRESHOLD = 0.70


def check_required_fields(result: ExtractionResult) -> list[ValidationIssue]:
    """Ensure required invoice metadata fields are non-null."""
    issues: list[ValidationIssue] = []
    for field_name in REQUIRED_FIELDS:
        field_obj = getattr(result, field_name)
        if field_obj.value is None or (
            isinstance(field_obj.value, str) and not field_obj.value.strip()
        ):
            issues.append(
                ValidationIssue(
                    code=f"MISSING_{field_name.upper()}",
                    field=field_name,
                    severity="error",
                    message=f"Required field '{field_name}' is missing.",
                )
            )
    return issues


def check_numeric_sanity(result: ExtractionResult) -> list[ValidationIssue]:
    """Verify monetary fields and line item numbers are finite and non-negative."""
    issues: list[ValidationIssue] = []
    for field_name in ("subtotal", "tax", "total"):
        val: Decimal | None = getattr(result, field_name).value
        if val is None:
            continue
        if not val.is_finite():
            issues.append(
                ValidationIssue(
                    code="INVALID_NUMBER",
                    field=field_name,
                    severity="error",
                    message=f"Field '{field_name}' is not a finite number.",
                )
            )
        elif val < Decimal("0"):
            issues.append(
                ValidationIssue(
                    code="NEGATIVE_AMOUNT",
                    field=field_name,
                    severity="error",
                    message=f"Field '{field_name}' cannot be negative ({val}).",
                )
            )

    if result.total.value is not None and result.total.value == Decimal("0"):
        issues.append(
            ValidationIssue(
                code="ZERO_TOTAL",
                field="total",
                severity="warning",
                message="Invoice total is zero (0.00).",
            )
        )

    for idx, item in enumerate(result.line_items):
        for sub_field in ("quantity", "unit_price", "amount"):
            num: Decimal | None = getattr(item, sub_field)
            if num is None:
                continue
            if not num.is_finite():
                issues.append(
                    ValidationIssue(
                        code="INVALID_NUMBER",
                        field=f"line_items[{idx}].{sub_field}",
                        severity="error",
                        message=f"Line item {idx + 1} '{sub_field}' is not finite.",
                    )
                )
            elif num < Decimal("0"):
                issues.append(
                    ValidationIssue(
                        code="NEGATIVE_AMOUNT",
                        field=f"line_items[{idx}].{sub_field}",
                        severity="error",
                        message=f"Line item {idx + 1} '{sub_field}' cannot be negative ({num}).",
                    )
                )
    return issues


def check_totals_math(result: ExtractionResult) -> list[ValidationIssue]:
    """Verify subtotal + tax == total within 0.01 tolerance."""
    sub = result.subtotal.value
    tax = result.tax.value
    tot = result.total.value
    if sub is None or tax is None or tot is None:
        return []

    expected = sub + tax
    diff = abs(expected - tot)
    if diff > TOLERANCE:
        return [
            ValidationIssue(
                code="TOTAL_MISMATCH",
                field="total",
                severity="error",
                message=f"Subtotal ({sub}) + tax ({tax}) = {expected}, differs from total ({tot}).",
            )
        ]
    return []


def check_line_items_math(result: ExtractionResult) -> list[ValidationIssue]:
    """Verify qty * unit_price == amount per line and sum(line amounts) == subtotal."""
    issues: list[ValidationIssue] = []
    line_sum = Decimal("0")
    has_any_amount = False

    for idx, item in enumerate(result.line_items):
        if item.quantity is not None and item.unit_price is not None and item.amount is not None:
            expected = item.quantity * item.unit_price
            if abs(expected - item.amount) > TOLERANCE:
                issues.append(
                    ValidationIssue(
                        code="LINE_ITEM_MATH_MISMATCH",
                        field=f"line_items[{idx}].amount",
                        severity="error",
                        message=(
                            f"Line item {idx + 1}: {item.quantity} x {item.unit_price} "
                            f"= {expected:.2f}, differs from amount ({item.amount})."
                        ),
                    )
                )
        if item.amount is not None:
            line_sum += item.amount
            has_any_amount = True

    if has_any_amount and result.subtotal.value is not None:
        diff = abs(line_sum - result.subtotal.value)
        if diff > TOLERANCE:
            issues.append(
                ValidationIssue(
                    code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                    field="subtotal",
                    severity="error",
                    message=(
                        f"Sum of line item amounts ({line_sum:.2f}) differs from "
                        f"subtotal ({result.subtotal.value})."
                    ),
                )
            )
    return issues


def check_date(
    result: ExtractionResult, *, reference_date: date | None = None
) -> list[ValidationIssue]:
    """Verify invoice_date is not in the future."""
    inv_date = result.invoice_date.value
    if inv_date is None:
        return []
    today = reference_date or date.today()
    if inv_date > today:
        return [
            ValidationIssue(
                code="FUTURE_INVOICE_DATE",
                field="invoice_date",
                severity="error",
                message=(
                    f"Invoice date {inv_date.isoformat()} is in the future "
                    f"(after {today.isoformat()})."
                ),
            )
        ]
    return []


def check_currency(result: ExtractionResult) -> list[ValidationIssue]:
    """Verify currency is a valid ISO 4217 3-letter code."""
    cur = result.currency.value
    if cur is None:
        return []
    if not is_valid_iso4217(cur):
        return [
            ValidationIssue(
                code="INVALID_CURRENCY",
                field="currency",
                severity="error",
                message=f"Currency '{cur}' is not a valid ISO 4217 code.",
            )
        ]
    return []


def check_tax_rate(result: ExtractionResult) -> list[ValidationIssue]:
    """Flag implausible effective tax rates (>35% warning, >50% error)."""
    sub = result.subtotal.value
    tax = result.tax.value
    if sub is None or tax is None or sub <= Decimal("0") or tax < Decimal("0"):
        return []

    rate = tax / sub
    if rate > Decimal("0.50"):
        return [
            ValidationIssue(
                code="IMPLAUSIBLE_TAX_RATE",
                field="tax",
                severity="error",
                message=f"Effective tax rate {rate * 100:.1f}% exceeds 50%.",
            )
        ]
    if rate > Decimal("0.35"):
        return [
            ValidationIssue(
                code="IMPLAUSIBLE_TAX_RATE",
                field="tax",
                severity="warning",
                message=f"Effective tax rate {rate * 100:.1f}% exceeds 35%.",
            )
        ]
    return []


def check_confidence(result: ExtractionResult) -> tuple[list[ValidationIssue], bool]:
    """Detect low-confidence extracted fields that require human review."""
    issues: list[ValidationIssue] = []
    has_low_conf = False
    for field_name in (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "subtotal",
        "tax",
        "total",
        "currency",
    ):
        field_obj = getattr(result, field_name)
        if field_obj.value is not None and field_obj.confidence < LOW_CONFIDENCE_THRESHOLD:
            has_low_conf = True
            issues.append(
                ValidationIssue(
                    code="LOW_CONFIDENCE",
                    field=field_name,
                    severity="warning",
                    message=(
                        f"Field '{field_name}' has low extraction confidence "
                        f"({field_obj.confidence:.2f} < {LOW_CONFIDENCE_THRESHOLD:.2f})."
                    ),
                )
            )
    return issues, has_low_conf
