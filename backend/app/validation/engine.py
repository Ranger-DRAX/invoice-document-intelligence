"""Validation engine combining all rules and computing final document status."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.schemas.api import DocumentStatus
from app.schemas.extraction import ExtractionResult
from app.schemas.validation import ValidationIssue
from app.validation.duplicates import DuplicateRepository, check_duplicates
from app.validation.rules import (
    LOW_CONFIDENCE_THRESHOLD,
    check_confidence,
    check_currency,
    check_date,
    check_line_items_math,
    check_numeric_sanity,
    check_required_fields,
    check_tax_rate,
    check_totals_math,
)


@dataclass(frozen=True)
class ValidationOutcome:
    """Result of running all validation rules on an ExtractionResult."""

    status: DocumentStatus
    issues: list[ValidationIssue]
    overall_confidence: float


def compute_overall_confidence(result: ExtractionResult) -> float:
    """Average confidence across core invoice fields."""
    fields = (
        result.invoice_number,
        result.invoice_date,
        result.supplier_name,
        result.customer_name,
        result.subtotal,
        result.tax,
        result.total,
        result.currency,
    )
    non_null_confs = [f.confidence for f in fields if f.value is not None]
    if not non_null_confs:
        return 0.0
    return round(sum(non_null_confs) / len(non_null_confs), 4)


def validate_extraction(
    result: ExtractionResult,
    *,
    document_id: str,
    sha256: str,
    duplicate_repo: DuplicateRepository,
    reference_date: date | None = None,
) -> ValidationOutcome:
    """Execute all pure validation rules and determine completed vs needs_review status."""
    issues: list[ValidationIssue] = []
    issues.extend(check_required_fields(result))
    issues.extend(check_numeric_sanity(result))
    issues.extend(check_totals_math(result))
    issues.extend(check_line_items_math(result))
    issues.extend(check_date(result, reference_date=reference_date))
    issues.extend(check_currency(result))
    issues.extend(check_tax_rate(result))
    issues.extend(
        check_duplicates(
            result,
            document_id=document_id,
            sha256=sha256,
            duplicate_repo=duplicate_repo,
        )
    )

    conf_issues, has_low_conf = check_confidence(result)
    issues.extend(conf_issues)

    overall_conf = compute_overall_confidence(result)
    has_error = any(issue.severity == "error" for issue in issues)

    if has_error or has_low_conf or overall_conf < LOW_CONFIDENCE_THRESHOLD:
        status = DocumentStatus.NEEDS_REVIEW
    else:
        status = DocumentStatus.COMPLETED

    return ValidationOutcome(status=status, issues=issues, overall_confidence=overall_conf)
