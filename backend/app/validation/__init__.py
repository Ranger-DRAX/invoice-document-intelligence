"""Pure-function invoice validation engine package."""

from app.validation.duplicates import (
    DuplicateRepository,
    ExistingInvoiceRecord,
    InMemoryDuplicateRepository,
)
from app.validation.engine import ValidationOutcome, validate_extraction

__all__ = [
    "DuplicateRepository",
    "ExistingInvoiceRecord",
    "InMemoryDuplicateRepository",
    "ValidationOutcome",
    "validate_extraction",
]
