"""Unit tests for duplicate detection (exact file hash & fuzzy business key)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.schemas.api import DocumentStatus
from app.schemas.extraction import ExtractedField, ExtractionResult
from app.validation.duplicates import ExistingInvoiceRecord, InMemoryDuplicateRepository
from app.validation.engine import validate_extraction


def _extraction(
    invoice_number: str = "INV-777",
    supplier: str = "Northstar Logistics Inc.",
    total: Decimal = Decimal("500.00"),
) -> ExtractionResult:
    return ExtractionResult(
        invoice_number=ExtractedField[str](value=invoice_number, confidence=0.95),
        invoice_date=ExtractedField[date](value=date(2026, 4, 1), confidence=0.95),
        supplier_name=ExtractedField[str](value=supplier, confidence=0.95),
        total=ExtractedField[Decimal](value=total, confidence=0.95),
        currency=ExtractedField[str](value="USD", confidence=0.95),
    )


def test_exact_sha256_duplicate_flagged() -> None:
    """Matching sha256 on another document flags DUPLICATE_FILE_HASH and needs_review."""
    repo = InMemoryDuplicateRepository(
        records=[
            ExistingInvoiceRecord(
                document_id="doc-existing",
                sha256="samehash123",
                invoice_number="INV-001",
                supplier_name="Other Supplier",
                total_amount=Decimal("100.00"),
            )
        ]
    )
    outcome = validate_extraction(
        _extraction(),
        document_id="doc-new",
        sha256="samehash123",
        duplicate_repo=repo,
        reference_date=date(2026, 5, 1),
    )
    assert outcome.status == DocumentStatus.NEEDS_REVIEW
    assert any(i.code == "DUPLICATE_FILE_HASH" and i.severity == "error" for i in outcome.issues)


def test_business_key_duplicate_with_fuzzy_supplier_flagged() -> None:
    """Matching invoice_number + total + fuzzy supplier name flags DUPLICATE_INVOICE."""
    repo = InMemoryDuplicateRepository(
        records=[
            ExistingInvoiceRecord(
                document_id="doc-existing",
                sha256="hash-a",
                invoice_number="inv-777",
                supplier_name="Northstar Logistics Incorporated",
                total_amount=Decimal("500.00"),
            )
        ]
    )
    outcome = validate_extraction(
        _extraction(
            invoice_number="INV-777", supplier="Northstar Logistics Inc.", total=Decimal("500.00")
        ),
        document_id="doc-new",
        sha256="hash-b",
        duplicate_repo=repo,
        reference_date=date(2026, 5, 1),
    )
    assert outcome.status == DocumentStatus.NEEDS_REVIEW
    assert any(i.code == "DUPLICATE_INVOICE" and i.severity == "error" for i in outcome.issues)


def test_same_document_revalidation_does_not_flag_self_as_duplicate() -> None:
    """Re-validating the same document ID ignores itself in duplicate lookup."""
    repo = InMemoryDuplicateRepository(
        records=[
            ExistingInvoiceRecord(
                document_id="doc-self",
                sha256="hash-self",
                invoice_number="INV-777",
                supplier_name="Northstar Logistics Inc.",
                total_amount=Decimal("500.00"),
            )
        ]
    )
    outcome = validate_extraction(
        _extraction(),
        document_id="doc-self",
        sha256="hash-self",
        duplicate_repo=repo,
        reference_date=date(2026, 5, 1),
    )
    assert not any(i.code.startswith("DUPLICATE_") for i in outcome.issues)
