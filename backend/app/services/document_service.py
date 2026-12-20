"""Document ingestion and status query service."""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import Document, ProcessingEvent, ProcessingJob
from app.exceptions import DocumentNotFoundError
from app.extraction.sniffer import sniff_bytes_best_effort
from app.schemas.api import (
    DocumentStatus,
    DocumentStatusResponse,
    DocumentUploadItem,
    ProcessingEventOut,
)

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
