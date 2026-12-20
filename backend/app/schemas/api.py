"""API request/response schemas and DocumentStatus state machine."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class DocumentStatus(StrEnum):
    """Document processing state machine (AGENTS.md Section 5)."""

    QUEUED = "queued"
    EXTRACTING = "extracting"
    OCR = "ocr"
    AI_EXTRACTION = "ai_extraction"
    VALIDATING = "validating"
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


class ProcessingEventOut(BaseModel):
    """Serialized processing timeline event."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    stage: str
    message: str
    created_at: datetime


class DocumentUploadItem(BaseModel):
    """Metadata returned for each uploaded file."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    mime_type: str
    file_type: str
    sha256: str
    status: DocumentStatus
    uploaded_at: datetime


class DocumentUploadResponse(BaseModel):
    """Response for POST /documents."""

    documents: list[DocumentUploadItem]


class DocumentStatusResponse(BaseModel):
    """Response for GET /documents/{id}/status."""

    id: UUID
    filename: str
    mime_type: str
    file_type: str
    sha256: str
    status: DocumentStatus
    uploaded_at: datetime
    attempts: int
    last_error: str | None = None
    events: list[ProcessingEventOut]


class ErrorResponse(BaseModel):
    """Consistent error envelope returned by API error handlers."""

    error: str
    detail: str
    code: str
