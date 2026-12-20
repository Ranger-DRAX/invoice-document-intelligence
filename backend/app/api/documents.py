"""Document ingestion and status endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.api import DocumentStatusResponse, DocumentUploadResponse
from app.services.document_service import get_document_status, ingest_uploads

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post(
    "",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload one or more invoice documents",
)
def upload_documents(
    files: Annotated[
        list[UploadFile], File(description="Invoice PDF, image, or spreadsheet files")
    ],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentUploadResponse:
    """Store uploaded files, compute sha256, sniff type, and enqueue processing."""
    items = ingest_uploads(db=db, files=files, settings=settings)
    return DocumentUploadResponse(documents=items)


@router.get(
    "/{document_id}/status",
    response_model=DocumentStatusResponse,
    summary="Get document processing status and event history",
)
def document_status(
    document_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> DocumentStatusResponse:
    """Return current document status, job attempts, last error, and processing events."""
    return get_document_status(db=db, document_id=document_id)
