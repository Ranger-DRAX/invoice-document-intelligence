"""Failure-path tests for background pipeline and Celery worker retry/failure handling."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_client import FakeLLMClient
from app.config import Settings
from app.db.models import Document, ProcessingEvent, ProcessingJob
from app.exceptions import LLMError
from app.schemas.api import DocumentStatus
from app.services.pipeline import run_document_pipeline
from app.workers.tasks import process_document_with_deps


def test_corrupt_file_marks_job_failed_without_crashing(
    db_session: Session, tmp_path: Path
) -> None:
    """CorruptFileError marks document failed and stores error reason."""
    bad_pdf = tmp_path / "broken.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4 broken")

    doc_id = uuid.uuid4()
    db_session.add(
        Document(
            id=doc_id,
            filename="broken.pdf",
            mime_type="application/pdf",
            file_type="pdf",
            sha256="badhash",
            storage_path=str(bad_pdf),
            status=DocumentStatus.QUEUED.value,
        )
    )
    db_session.add(ProcessingJob(document_id=doc_id, attempts=0))
    db_session.commit()

    # Permanent failure should return cleanly (no unhandled crash)
    outcome_status = process_document_with_deps(
        db=db_session,
        document_id=doc_id,
        settings=Settings(storage_dir=tmp_path),
        llm_client=FakeLLMClient(),
        max_retries=3,
        current_retry=0,
    )
    assert outcome_status == DocumentStatus.FAILED

    doc = db_session.get(Document, doc_id)
    assert doc is not None
    assert doc.status == DocumentStatus.FAILED.value
    job = db_session.scalar(select(ProcessingJob).where(ProcessingJob.document_id == doc_id))
    assert job is not None
    assert job.attempts == 1
    assert job.last_error is not None and "corrupt_file" in job.last_error
    assert job.finished_at is not None


def test_transient_llm_error_triggers_retry_until_exhausted(
    db_session: Session, tmp_path: Path
) -> None:
    """Transient LLMError requests retry when retries remain, then marks failed when exhausted."""
    csv_file = tmp_path / "valid.csv"
    csv_file.write_text("invoice_number,total\nINV-1,50.00\n", encoding="utf-8")

    doc_id = uuid.uuid4()
    db_session.add(
        Document(
            id=doc_id,
            filename="valid.csv",
            mime_type="text/csv",
            file_type="spreadsheet",
            sha256="csvhash",
            storage_path=str(csv_file),
            status=DocumentStatus.QUEUED.value,
        )
    )
    db_session.add(ProcessingJob(document_id=doc_id, attempts=0))
    db_session.commit()

    failing_llm = FakeLLMClient(error=LLMError("429 rate limited"))

    # First attempt -> raises LLMError so Celery task can schedule retry
    with pytest.raises(LLMError):
        run_document_pipeline(
            db=db_session,
            document_id=doc_id,
            settings=Settings(storage_dir=tmp_path),
            llm_client=failing_llm,
        )

    # Final exhausted retry in worker -> marks FAILED cleanly
    final_status = process_document_with_deps(
        db=db_session,
        document_id=doc_id,
        settings=Settings(storage_dir=tmp_path),
        llm_client=failing_llm,
        max_retries=2,
        current_retry=2,
    )
    assert final_status == DocumentStatus.FAILED
    doc = db_session.get(Document, doc_id)
    assert doc is not None and doc.status == DocumentStatus.FAILED.value
    events = db_session.scalars(
        select(ProcessingEvent).where(ProcessingEvent.document_id == doc_id)
    ).all()
    assert any(e.stage == "failed" for e in events)
