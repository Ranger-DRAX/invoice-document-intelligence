"""Document ingestion, listing, status, file download, and reprocessing endpoints."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.api import (
    DocumentListResponse,
    DocumentStatus,
    DocumentStatusResponse,
    DocumentUploadResponse,
    ReprocessResponse,
)
from app.services.document_service import (
    get_document_file_info,
    get_document_status,
    ingest_uploads,
    list_documents,
    reprocess_document,
)

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post(
    "",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload one or more invoice documents",
)
def upload_documents(
    files: Annotated[
        list[UploadFile],
        File(description="Invoice PDF, image, or spreadsheet files"),
    ],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DocumentUploadResponse:
    """Store uploaded files, compute sha256, sniff type, and enqueue processing."""
    items = ingest_uploads(db=db, files=files, settings=settings)
    return DocumentUploadResponse(documents=items)


@router.get(
    "",
    response_model=DocumentListResponse,
    summary="List documents with metadata filters and pagination",
)
def get_documents(
    db: Annotated[Session, Depends(get_db)],
    doc_status: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    supplier: Annotated[str | None, Query()] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    min_amount: Annotated[Decimal | None, Query()] = None,
    max_amount: Annotated[Decimal | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentListResponse:
    """Return paginated document summaries filtered by status, supplier, dates, and total."""
    return list_documents(
        db=db,
        status=doc_status,
        supplier=supplier,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        limit=limit,
        offset=offset,
    )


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


@router.get(
    "/{document_id}/file",
    summary="Download or preview the original uploaded document file",
)
def download_document_file(
    document_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> FileResponse:
    """Stream the stored raw document for UI preview or download."""
    path, filename, mime_type = get_document_file_info(db=db, document_id=document_id)
    return FileResponse(
        path=path,
        media_type=mime_type,
        filename=filename,
        content_disposition_type="inline",
    )


@router.post(
    "/{document_id}/reprocess",
    response_model=ReprocessResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Reprocess a failed document",
)
def reprocess_failed_document(
    document_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> ReprocessResponse:
    """Re-enqueue a failed document; rejects documents in any non-failed status with 409."""
    return reprocess_document(db=db, document_id=document_id)
