"""End-to-end document processing pipeline orchestrated by the Celery worker."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ai.extractor import extract_invoice_data
from app.ai.gemini_client import GeminiLLMClient
from app.ai.llm_client import LLMClient
from app.config import Settings, get_settings
from app.db.models import (
    Document,
    DocumentPage,
    Extraction,
    LineItem,
    ProcessingEvent,
    ProcessingJob,
    ValidationIssueRecord,
)
from app.db.repositories.document_repo import SqlAlchemyDuplicateRepository
from app.exceptions import (
    AppError,
    DocumentNotFoundError,
    PermanentProcessingError,
    TransientProcessingError,
)
from app.extraction.router import extract_document
from app.logging import get_logger
from app.schemas.api import DocumentStatus
from app.schemas.document_text import DocumentText
from app.search.hybrid import index_document_chunks
from app.validation.engine import validate_extraction

logger = get_logger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _record_stage(db: Session, doc: Document, stage: DocumentStatus, message: str) -> None:
    doc.status = stage.value
    db.add(ProcessingEvent(document_id=doc.id, stage=stage.value, message=message))
    db.commit()


def _save_pages(db: Session, doc_id: uuid.UUID, doc_text: DocumentText) -> None:
    existing = db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc_id)).all()
    for row in existing:
        db.delete(row)
    db.flush()

    if doc_text.pages:
        for page in doc_text.pages:
            db.add(
                DocumentPage(
                    document_id=doc_id,
                    page_no=page.page_no,
                    text=page.text,
                    method=page.method,
                    ocr_confidence=page.ocr_confidence,
                )
            )
    else:
        for idx, sheet in enumerate(doc_text.sheets, start=1):
            db.add(
                DocumentPage(
                    document_id=doc_id,
                    page_no=idx,
                    text=f"[Sheet: {sheet.name}]\n{sheet.text}".strip(),
                    method="text_layer",
                    ocr_confidence=None,
                )
            )
    db.commit()


def _default_llm_client(settings: Settings) -> LLMClient:
    return GeminiLLMClient(api_key=settings.gemini_api_key, model=settings.gemini_model)


def run_document_pipeline(
    *,
    db: Session,
    document_id: uuid.UUID,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    index_hook: Callable[[Session, uuid.UUID, DocumentText], None] | None = None,
) -> DocumentStatus:
    """Execute extraction, AI parsing, validation, and optional indexing for one document."""
    cfg = settings or get_settings()
    doc = db.get(Document, document_id)
    if doc is None:
        raise DocumentNotFoundError(f"Document {document_id} not found.")

    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.document_id == document_id)
        .order_by(ProcessingJob.started_at.asc().nullsfirst())
    )
    if job is None:
        job = ProcessingJob(document_id=document_id, attempts=0)
        db.add(job)
        db.flush()

    job.attempts += 1
    if job.started_at is None:
        job.started_at = _utc_now()
    db.commit()

    try:
        _record_stage(
            db,
            doc,
            DocumentStatus.EXTRACTING,
            f"Extracting text from {doc.filename} (attempt {job.attempts})",
        )
        doc_text = extract_document(Path(doc.storage_path), settings=cfg)

        if any(p.method == "ocr" for p in doc_text.pages):
            _record_stage(
                db,
                doc,
                DocumentStatus.OCR,
                f"OCR processed {sum(1 for p in doc_text.pages if p.method == 'ocr')} page(s)",
            )
        _save_pages(db, doc.id, doc_text)

        _record_stage(db, doc, DocumentStatus.AI_EXTRACTION, "Running AI structured extraction")
        active_llm = llm_client or _default_llm_client(cfg)
        extraction_result = extract_invoice_data(doc_text, llm_client=active_llm)

        _record_stage(db, doc, DocumentStatus.VALIDATING, "Validating extracted invoice fields")
        dup_repo = SqlAlchemyDuplicateRepository(db)
        outcome = validate_extraction(
            extraction_result,
            document_id=str(doc.id),
            sha256=doc.sha256,
            duplicate_repo=dup_repo,
        )

        max_ver = db.scalar(
            select(func.coalesce(func.max(Extraction.version), 0)).where(
                Extraction.document_id == doc.id
            )
        )
        next_ver = int(max_ver or 0) + 1
        db.execute(
            update(Extraction).where(Extraction.document_id == doc.id).values(is_current=False)
        )

        ext_row = Extraction(
            document_id=doc.id,
            version=next_ver,
            is_current=True,
            result=extraction_result.model_dump(mode="json"),
            model=active_llm.model_name,
            overall_confidence=outcome.overall_confidence,
            invoice_number=extraction_result.invoice_number.value,
            invoice_date=extraction_result.invoice_date.value,
            supplier_name=extraction_result.supplier_name.value,
            total_amount=extraction_result.total.value,
            currency=extraction_result.currency.value,
        )
        db.add(ext_row)
        db.flush()

        for item in extraction_result.line_items:
            db.add(
                LineItem(
                    extraction_id=ext_row.id,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    amount=item.amount,
                )
            )
        for issue in outcome.issues:
            db.add(
                ValidationIssueRecord(
                    extraction_id=ext_row.id,
                    code=issue.code,
                    field=issue.field,
                    severity=issue.severity,
                    message=issue.message,
                )
            )

        if index_hook is not None:
            index_hook(db, doc.id, doc_text)
        else:
            index_document_chunks(db, doc.id, doc_text, settings=cfg)

        job.last_error = None
        job.finished_at = _utc_now()
        _record_stage(
            db,
            doc,
            outcome.status,
            f"Completed validation with {len(outcome.issues)} issue(s)",
        )
        return outcome.status

    except TransientProcessingError as exc:
        job.last_error = f"{exc.code}: {exc.message}"
        db.add(
            ProcessingEvent(
                document_id=doc.id,
                stage="retry_scheduled",
                message=f"Transient error: {exc.code}: {exc.message}",
            )
        )
        db.commit()
        raise

    except PermanentProcessingError as exc:
        job.last_error = f"{exc.code}: {exc.message}"
        job.finished_at = _utc_now()
        _record_stage(
            db, doc, DocumentStatus.FAILED, f"Permanent failure ({exc.code}): {exc.message}"
        )
        return DocumentStatus.FAILED

    except AppError as exc:
        job.last_error = f"{exc.code}: {exc.message}"
        job.finished_at = _utc_now()
        _record_stage(
            db, doc, DocumentStatus.FAILED, f"Processing failed ({exc.code}): {exc.message}"
        )
        return DocumentStatus.FAILED

    except Exception as exc:
        logger.exception("unexpected_pipeline_failure", document_id=str(document_id))
        job.last_error = f"unexpected_error: {exc}"
        job.finished_at = _utc_now()
        _record_stage(db, doc, DocumentStatus.FAILED, f"Unexpected failure: {exc}")
        return DocumentStatus.FAILED
