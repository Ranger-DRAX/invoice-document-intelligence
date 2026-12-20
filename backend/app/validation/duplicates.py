"""Duplicate invoice detection via injected repository (hash & fuzzy business key)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from rapidfuzz import fuzz

from app.schemas.extraction import ExtractionResult
from app.schemas.validation import ValidationIssue

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:inc(?:orporated)?|llc|ltd|limited|corp(?:oration)?|co|gmbh|ag|ab|plc)\b",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")


def _normalize_supplier(name: str) -> str:
    cleaned = _NON_ALNUM_RE.sub(" ", name.lower())
    stripped = _LEGAL_SUFFIX_RE.sub(" ", cleaned)
    return " ".join(stripped.split()) or " ".join(cleaned.split())


@dataclass(frozen=True)
class ExistingInvoiceRecord:
    """Minimal projection of an existing document/extraction for duplicate detection."""

    document_id: str
    sha256: str
    invoice_number: str | None = None
    supplier_name: str | None = None
    total_amount: Decimal | None = None


class DuplicateRepository(Protocol):
    """Repository abstraction injected into the validation engine."""

    def find_by_sha256(
        self, sha256: str, *, exclude_document_id: str
    ) -> list[ExistingInvoiceRecord]:
        """Return existing records sharing the exact file sha256."""

    def find_by_invoice_number(
        self, invoice_number: str, *, exclude_document_id: str
    ) -> list[ExistingInvoiceRecord]:
        """Return existing records with a matching invoice number."""


class InMemoryDuplicateRepository:
    """In-memory DuplicateRepository for pure unit tests."""

    def __init__(self, records: list[ExistingInvoiceRecord] | None = None) -> None:
        self._records = list(records or [])

    def find_by_sha256(
        self, sha256: str, *, exclude_document_id: str
    ) -> list[ExistingInvoiceRecord]:
        return [
            r
            for r in self._records
            if r.sha256 == sha256 and str(r.document_id) != str(exclude_document_id)
        ]

    def find_by_invoice_number(
        self, invoice_number: str, *, exclude_document_id: str
    ) -> list[ExistingInvoiceRecord]:
        target = invoice_number.strip().lower()
        return [
            r
            for r in self._records
            if r.invoice_number
            and r.invoice_number.strip().lower() == target
            and str(r.document_id) != str(exclude_document_id)
        ]


def check_duplicates(
    result: ExtractionResult,
    *,
    document_id: str,
    sha256: str,
    duplicate_repo: DuplicateRepository,
) -> list[ValidationIssue]:
    """Check exact sha256 hash and business-key (invoice_number + total + fuzzy supplier)."""
    issues: list[ValidationIssue] = []

    hash_hits = duplicate_repo.find_by_sha256(sha256, exclude_document_id=document_id)
    if hash_hits:
        other_ids = ", ".join(str(h.document_id) for h in hash_hits[:3])
        issues.append(
            ValidationIssue(
                code="DUPLICATE_FILE_HASH",
                field="sha256",
                severity="error",
                message=f"Exact duplicate file already uploaded (document: {other_ids}).",
            )
        )

    inv_no = result.invoice_number.value
    sup = result.supplier_name.value
    tot = result.total.value
    if inv_no and sup and tot is not None:
        candidates = duplicate_repo.find_by_invoice_number(inv_no, exclude_document_id=document_id)
        for cand in candidates:
            if cand.total_amount is None or abs(cand.total_amount - tot) > Decimal("0.01"):
                continue
            cand_sup = (cand.supplier_name or "").strip()
            if not cand_sup:
                continue
            similarity = fuzz.token_sort_ratio(
                _normalize_supplier(sup), _normalize_supplier(cand_sup)
            )
            if similarity >= 85.0:
                issues.append(
                    ValidationIssue(
                        code="DUPLICATE_INVOICE",
                        field="invoice_number",
                        severity="error",
                        message=(
                            f"Possible duplicate invoice '{inv_no}' from '{cand_sup}' "
                            f"(similarity {similarity:.0f}%, document: {cand.document_id})."
                        ),
                    )
                )
                break

    return issues
