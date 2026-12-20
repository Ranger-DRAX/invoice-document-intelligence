"""SQLAlchemy implementation of DuplicateRepository."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Document, Extraction
from app.validation.duplicates import ExistingInvoiceRecord


class SqlAlchemyDuplicateRepository:
    """Queries existing documents and current extractions for duplicate detection."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def find_by_sha256(
        self, sha256: str, *, exclude_document_id: str
    ) -> list[ExistingInvoiceRecord]:
        excluded = uuid.UUID(str(exclude_document_id))
        stmt = select(Document).where(Document.sha256 == sha256, Document.id != excluded)
        docs = self._db.scalars(stmt).all()
        return [ExistingInvoiceRecord(document_id=str(doc.id), sha256=doc.sha256) for doc in docs]

    def find_by_invoice_number(
        self, invoice_number: str, *, exclude_document_id: str
    ) -> list[ExistingInvoiceRecord]:
        excluded = uuid.UUID(str(exclude_document_id))
        norm_no = invoice_number.strip().lower()
        stmt = (
            select(Document, Extraction)
            .join(Extraction, Extraction.document_id == Document.id)
            .where(
                Document.id != excluded,
                Extraction.is_current.is_(True),
                func.lower(func.trim(Extraction.invoice_number)) == norm_no,
            )
        )
        rows = self._db.execute(stmt).all()
        return [
            ExistingInvoiceRecord(
                document_id=str(doc.id),
                sha256=doc.sha256,
                invoice_number=ext.invoice_number,
                supplier_name=ext.supplier_name,
                total_amount=ext.total_amount,
            )
            for doc, ext in rows
        ]
