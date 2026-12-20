"""Celery tasks for asynchronous document processing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.ai.llm_client import LLMClient
from app.config import Settings, get_settings
from app.db.models import Document, ProcessingEvent, ProcessingJob
from app.db.session import SessionLocal
from app.exceptions import TransientProcessingError
from app.logging import get_logger
from app.schemas.api import DocumentStatus
from app.services.pipeline import run_document_pipeline
from app.workers.celery_app import celery_app

logger = get_logger(__name__)
MAX_TASK_RETRIES = 3


def process_document_with_deps(
    *,
    db: Session,
    document_id: uuid.UUID,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    max_retries: int = MAX_TASK_RETRIES,
    current_retry: int = 0,
) -> DocumentStatus:
    """Run pipeline with explicit dependencies; marks FAILED if transient retries are exhausted."""
    try:
        return run_document_pipeline(
            db=db,
            document_id=document_id,
            settings=settings,
            llm_client=llm_client,
        )
    except TransientProcessingError as exc:
        if current_retry < max_retries:
            raise
        doc = db.get(Document, document_id)
        if doc is not None:
            doc.status = DocumentStatus.FAILED.value
            db.add(
                ProcessingEvent(
                    document_id=doc.id,
                    stage=DocumentStatus.FAILED.value,
                    message=f"Retries exhausted ({exc.code}): {exc.message}",
                )
            )
            if doc.jobs:
                latest_job: ProcessingJob = doc.jobs[-1]
                latest_job.last_error = f"{exc.code}: {exc.message}"
                latest_job.finished_at = datetime.now(UTC)
            db.commit()
        return DocumentStatus.FAILED


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True, name="app.workers.tasks.process_document", max_retries=MAX_TASK_RETRIES
)
def process_document(self: Any, doc_id: str) -> str:
    """Celery entrypoint for processing an uploaded document."""
    settings = get_settings()
    document_uuid = uuid.UUID(doc_id)
    with SessionLocal() as db:
        try:
            final_status = process_document_with_deps(
                db=db,
                document_id=document_uuid,
                settings=settings,
                max_retries=MAX_TASK_RETRIES,
                current_retry=int(getattr(self.request, "retries", 0) or 0),
            )
            return final_status.value
        except TransientProcessingError as exc:
            retries = int(getattr(self.request, "retries", 0) or 0)
            countdown = 2**retries
            logger.warning(
                "retrying_transient_error",
                document_id=doc_id,
                retries=retries,
                countdown=countdown,
                code=exc.code,
            )
            raise self.retry(exc=exc, countdown=countdown) from exc
