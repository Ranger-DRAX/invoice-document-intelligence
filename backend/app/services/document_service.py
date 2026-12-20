"""Document ingestion, query, correction, and reprocess services."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    Correction,
    Document,
    Extraction,
    LineItem,
    ProcessingEvent,
    ProcessingJob,
    ValidationIssueRecord,
)
from app.db.repositories.document_repo import SqlAlchemyDuplicateRepository
from app.exceptions import DocumentNotFoundError, InvalidStateTransitionError
from app.extraction.sniffer import sniff_bytes_best_effort
from app.schemas.api import (
    CorrectionOut,
    CorrectionPatchRequest,
    DocumentListResponse,
    DocumentPageOut,
    DocumentResultResponse,
    DocumentStatus,
    DocumentStatusResponse,
    DocumentSummaryItem,
    DocumentUploadItem,
    ExtractionOut,
    ProcessingEventOut,
    ReprocessResponse,
    ValidationIssueOut,
)
from app.schemas.extraction import ExtractedField, ExtractionResult, LineItemExtracted
from app.validation.engine import validate_extraction

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def enqueue_document_task(doc_id: str) -> None:
    """Enqueue background document processing on Celery/Redis."""
    from app.workers.tasks import process_document

    process_document.delay(doc_id)


def _sanitize_filename(filename: str | None) -> str:
    raw = Path(filename or "upload.bin").name
    cleaned = _SAFE_NAME_RE.sub("_", raw).strip("._")
    return cleaned or "upload.bin"


def ingest_uploads(
    db: Session,
    files: list[UploadFile],
    settings: Settings,
) -> list[DocumentUploadItem]:
    """Persist uploaded files to storage and create initial DB rows."""
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    created: list[Document] = []

    for upload in files:
        content = upload.file.read()
        safe_name = _sanitize_filename(upload.filename)
        doc_id = uuid.uuid4()
        dest_path = settings.storage_dir / f"{doc_id}_{safe_name}"
        dest_path.write_bytes(content)

        sha256 = hashlib.sha256(content).hexdigest()
        sniffed = sniff_bytes_best_effort(content, filename=safe_name)

        doc = Document(
            id=doc_id,
            filename=upload.filename or safe_name,
            mime_type=sniffed.mime_type,
            file_type=sniffed.file_type,
            sha256=sha256,
            storage_path=str(dest_path),
            status=DocumentStatus.QUEUED.value,
        )
        job = ProcessingJob(document_id=doc_id, attempts=0)
        event = ProcessingEvent(
            document_id=doc_id,
            stage=DocumentStatus.QUEUED.value,
            message=f"Stored {len(content)} bytes ({sniffed.file_type}/{sniffed.subtype})",
        )

        db.add(doc)
        db.add(job)
        db.add(event)
        created.append(doc)

    db.commit()
    for doc in created:
        db.refresh(doc)
        enqueue_document_task(str(doc.id))

    return [
        DocumentUploadItem(
            id=doc.id,
            filename=doc.filename,
            mime_type=doc.mime_type,
            file_type=doc.file_type,
            sha256=doc.sha256,
            status=DocumentStatus(doc.status),
            uploaded_at=doc.uploaded_at,
        )
        for doc in created
    ]


def get_document_status(db: Session, document_id: uuid.UUID) -> DocumentStatusResponse:
    """Fetch document status, job attempts/error, and chronological processing events."""
    stmt = (
        select(Document)
        .where(Document.id == document_id)
        .options(selectinload(Document.jobs), selectinload(Document.events))
    )
    doc = db.scalar(stmt)
    if doc is None:
        raise DocumentNotFoundError(f"Document {document_id} was not found.")

    latest_job = doc.jobs[-1] if doc.jobs else None
    return DocumentStatusResponse(
        id=doc.id,
        filename=doc.filename,
        mime_type=doc.mime_type,
        file_type=doc.file_type,
        sha256=doc.sha256,
        status=DocumentStatus(doc.status),
        uploaded_at=doc.uploaded_at,
        attempts=latest_job.attempts if latest_job else 0,
        last_error=latest_job.last_error if latest_job else None,
        events=[ProcessingEventOut.model_validate(ev) for ev in doc.events],
    )


def get_document_file_info(db: Session, document_id: uuid.UUID) -> tuple[Path, str, str]:
    """Return (storage_path, filename, mime_type) for serving the original document."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise DocumentNotFoundError(f"Document {document_id} was not found.")
    path = Path(doc.storage_path)
    if not path.exists():
        raise DocumentNotFoundError(f"Stored file for document {document_id} was not found.")
    return path, doc.filename, doc.mime_type


def get_document_result(db: Session, document_id: uuid.UUID) -> DocumentResultResponse:
    """Return current extraction, validation issues, extracted pages, and corrections."""
    stmt = (
        select(Document)
        .where(Document.id == document_id)
        .options(
            selectinload(Document.jobs),
            selectinload(Document.pages),
            selectinload(Document.extractions).selectinload(Extraction.validation_issues),
            selectinload(Document.extractions).selectinload(Extraction.corrections),
        )
    )
    doc = db.scalar(stmt)
    if doc is None:
        raise DocumentNotFoundError(f"Document {document_id} was not found.")

    latest_job = doc.jobs[-1] if doc.jobs else None
    current_ext = next((e for e in doc.extractions if e.is_current), None)
    all_corrections: list[Correction] = []
    for ext in doc.extractions:
        all_corrections.extend(ext.corrections)
    all_corrections.sort(key=lambda c: c.created_at)

    ext_out: ExtractionOut | None = None
    issues_out: list[ValidationIssueOut] = []
    if current_ext is not None:
        parsed_result = ExtractionResult.model_validate(current_ext.result)
        ext_out = ExtractionOut(
            id=current_ext.id,
            version=current_ext.version,
            is_current=current_ext.is_current,
            model=current_ext.model,
            overall_confidence=current_ext.overall_confidence,
            created_at=current_ext.created_at,
            result=parsed_result,
        )
        issues_out = [
            ValidationIssueOut.model_validate(iss) for iss in current_ext.validation_issues
        ]

    return DocumentResultResponse(
        id=doc.id,
        filename=doc.filename,
        mime_type=doc.mime_type,
        file_type=doc.file_type,
        sha256=doc.sha256,
        status=DocumentStatus(doc.status),
        uploaded_at=doc.uploaded_at,
        last_error=latest_job.last_error if latest_job else None,
        extraction=ext_out,
        issues=issues_out,
        pages=[DocumentPageOut.model_validate(p) for p in doc.pages],
        corrections=[CorrectionOut.model_validate(c) for c in all_corrections],
    )


def _build_list_filters(
    *,
    status: DocumentStatus | None,
    supplier: str | None,
    date_from: date | None,
    date_to: date | None,
    min_amount: Decimal | None,
    max_amount: Decimal | None,
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = []
    if status is not None:
        filters.append(Document.status == status.value)
    if supplier:
        filters.append(Extraction.supplier_name.ilike(f"%{supplier.strip()}%"))
    if date_from is not None:
        filters.append(Extraction.invoice_date >= date_from)
    if date_to is not None:
        filters.append(Extraction.invoice_date <= date_to)
    if min_amount is not None:
        filters.append(Extraction.total_amount >= min_amount)
    if max_amount is not None:
        filters.append(Extraction.total_amount <= max_amount)
    return filters


def list_documents(
    db: Session,
    *,
    status: DocumentStatus | None = None,
    supplier: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    limit: int = 20,
    offset: int = 0,
) -> DocumentListResponse:
    """List documents with optional metadata filters and pagination."""
    base_stmt = select(Document, Extraction).outerjoin(
        Extraction,
        (Extraction.document_id == Document.id) & (Extraction.is_current.is_(True)),
    )
    filters = _build_list_filters(
        status=status,
        supplier=supplier,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
    )
    filtered = base_stmt.where(*filters)

    count_stmt = select(func.count()).select_from(filtered.subquery())
    total = int(db.scalar(count_stmt) or 0)

    rows = db.execute(
        filtered.order_by(Document.uploaded_at.desc()).limit(limit).offset(offset)
    ).all()

    ext_ids = [ext.id for _, ext in rows if ext is not None]
    issue_counts: dict[uuid.UUID, int] = {}
    if ext_ids:
        counts_rows = db.execute(
            select(ValidationIssueRecord.extraction_id, func.count(ValidationIssueRecord.id))
            .where(ValidationIssueRecord.extraction_id.in_(ext_ids))
            .group_by(ValidationIssueRecord.extraction_id)
        ).all()
        issue_counts = {ext_id: int(cnt) for ext_id, cnt in counts_rows}

    items: list[DocumentSummaryItem] = []
    for doc, ext in rows:
        items.append(
            DocumentSummaryItem(
                id=doc.id,
                filename=doc.filename,
                file_type=doc.file_type,
                status=DocumentStatus(doc.status),
                uploaded_at=doc.uploaded_at,
                invoice_number=ext.invoice_number if ext else None,
                invoice_date=ext.invoice_date if ext else None,
                supplier_name=ext.supplier_name if ext else None,
                total_amount=ext.total_amount if ext else None,
                currency=ext.currency if ext else None,
                overall_confidence=ext.overall_confidence if ext else None,
                issue_count=issue_counts.get(ext.id, 0) if ext else 0,
            )
        )

    return DocumentListResponse(items=items, total=total, limit=limit, offset=offset)


def apply_corrections(
    db: Session,
    document_id: uuid.UUID,
    patch: CorrectionPatchRequest,
) -> DocumentResultResponse:
    """Create a new extraction version from manual corrections, log edits, and re-validate."""
    doc = db.scalar(
        select(Document)
        .where(Document.id == document_id)
        .options(selectinload(Document.extractions))
    )
    if doc is None:
        raise DocumentNotFoundError(f"Document {document_id} was not found.")

    current_ext = next((e for e in doc.extractions if e.is_current), None)
    if current_ext is None:
        raise InvalidStateTransitionError(
            f"Document {document_id} has no extraction to correct (status: {doc.status})."
        )

    updated = ExtractionResult.model_validate(current_ext.result)
    changed_fields: list[tuple[str, str | None, str | None]] = []

    scalar_fields = (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
    )
    for field_name in scalar_fields:
        if field_name not in patch.model_fields_set:
            continue
        new_val = getattr(patch, field_name)
        if field_name == "currency" and isinstance(new_val, str):
            new_val = new_val.strip().upper() or None
        old_field = getattr(updated, field_name)
        old_val = old_field.value
        if old_val != new_val:
            changed_fields.append(
                (
                    field_name,
                    str(old_val) if old_val is not None else None,
                    str(new_val) if new_val is not None else None,
                )
            )
            setattr(
                updated,
                field_name,
                ExtractedField(
                    value=new_val,
                    confidence=1.0 if new_val is not None else 0.0,
                    evidence=old_field.evidence or "manual_correction",
                    page=old_field.page,
                ),
            )

    if "line_items" in patch.model_fields_set and patch.line_items is not None:
        old_len = len(updated.line_items)
        updated.line_items = [
            LineItemExtracted(
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                amount=li.amount,
                confidence=1.0,
                evidence="manual_correction",
                page=1,
            )
            for li in patch.line_items
        ]
        changed_fields.append(
            ("line_items", f"{old_len} items", f"{len(updated.line_items)} items")
        )

    outcome = validate_extraction(
        updated,
        document_id=str(doc.id),
        sha256=doc.sha256,
        duplicate_repo=SqlAlchemyDuplicateRepository(db),
    )

    db.execute(update(Extraction).where(Extraction.document_id == doc.id).values(is_current=False))
    new_ext = Extraction(
        document_id=doc.id,
        version=current_ext.version + 1,
        is_current=True,
        result=updated.model_dump(mode="json"),
        model="human_correction",
        overall_confidence=outcome.overall_confidence,
        invoice_number=updated.invoice_number.value,
        invoice_date=updated.invoice_date.value,
        supplier_name=updated.supplier_name.value,
        total_amount=updated.total.value,
        currency=updated.currency.value,
    )
    db.add(new_ext)
    db.flush()

    for item in updated.line_items:
        db.add(
            LineItem(
                extraction_id=new_ext.id,
                description=item.description,
                quantity=item.quantity,
                unit_price=item.unit_price,
                amount=item.amount,
            )
        )
    for issue in outcome.issues:
        db.add(
            ValidationIssueRecord(
                extraction_id=new_ext.id,
                code=issue.code,
                field=issue.field,
                severity=issue.severity,
                message=issue.message,
            )
        )
    for field_name, old_s, new_s in changed_fields:
        db.add(
            Correction(
                extraction_id=new_ext.id,
                field=field_name,
                old_value=old_s,
                new_value=new_s,
                corrected_by=patch.corrected_by,
            )
        )

    doc.status = outcome.status.value
    db.add(
        ProcessingEvent(
            document_id=doc.id,
            stage="corrected",
            message=f"Created extraction v{new_ext.version} with {len(changed_fields)} edit(s)",
        )
    )
    db.commit()
    db.expire_all()
    return get_document_result(db, doc.id)


def reprocess_document(db: Session, document_id: uuid.UUID) -> ReprocessResponse:
    """Re-queue a failed document for background processing."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise DocumentNotFoundError(f"Document {document_id} was not found.")
    if doc.status != DocumentStatus.FAILED.value:
        raise InvalidStateTransitionError(
            f"Only failed documents can be reprocessed (current status: {doc.status})."
        )

    doc.status = DocumentStatus.QUEUED.value
    db.add(ProcessingJob(document_id=doc.id, attempts=0))
    db.add(
        ProcessingEvent(
            document_id=doc.id,
            stage=DocumentStatus.QUEUED.value,
            message="Reprocessing requested",
        )
    )
    db.commit()
    enqueue_document_task(str(doc.id))
    return ReprocessResponse(
        id=doc.id,
        status=DocumentStatus.QUEUED,
        message="Document re-queued for processing.",
    )
