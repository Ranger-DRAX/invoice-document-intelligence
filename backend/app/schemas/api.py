"""API request/response schemas and DocumentStatus state machine."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.extraction import ExtractionResult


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


class DocumentPageOut(BaseModel):
    """Extracted text for a page/sheet stored in DB."""

    model_config = ConfigDict(from_attributes=True)

    page_no: int
    text: str
    method: str
    ocr_confidence: float | None = None


class ExtractionOut(BaseModel):
    """Versioned extraction payload."""

    id: UUID
    version: int
    is_current: bool
    model: str
    overall_confidence: float
    created_at: datetime
    result: ExtractionResult


class ValidationIssueOut(BaseModel):
    """Serialized validation issue."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    field: str
    severity: str
    message: str


class CorrectionOut(BaseModel):
    """Serialized field correction audit log."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    extraction_id: UUID
    field: str
    old_value: str | None = None
    new_value: str | None = None
    corrected_by: str
    created_at: datetime


class DocumentResultResponse(BaseModel):
    """Full document inspection response for GET /documents/{id}/result."""

    id: UUID
    filename: str
    mime_type: str
    file_type: str
    sha256: str
    status: DocumentStatus
    uploaded_at: datetime
    last_error: str | None = None
    extraction: ExtractionOut | None = None
    issues: list[ValidationIssueOut] = Field(default_factory=list)
    pages: list[DocumentPageOut] = Field(default_factory=list)
    corrections: list[CorrectionOut] = Field(default_factory=list)


class DocumentSummaryItem(BaseModel):
    """Row summary returned by GET /documents."""

    id: UUID
    filename: str
    file_type: str
    status: DocumentStatus
    uploaded_at: datetime
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    total_amount: Decimal | None = None
    currency: str | None = None
    overall_confidence: float | None = None
    issue_count: int = 0


class DocumentListResponse(BaseModel):
    """Paginated response for GET /documents."""

    items: list[DocumentSummaryItem]
    total: int
    limit: int
    offset: int


class CorrectionLineItemIn(BaseModel):
    """Editable line item payload for PATCH /documents/{id}/result."""

    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class CorrectionPatchRequest(BaseModel):
    """Manual correction payload creating a new extraction version."""

    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    line_items: list[CorrectionLineItemIn] | None = None
    corrected_by: str = "reviewer"


class ReprocessResponse(BaseModel):
    """Response for POST /documents/{id}/reprocess."""

    id: UUID
    status: DocumentStatus
    message: str


class SearchHitItem(BaseModel):
    """Single search hit returned by GET /search."""

    document_id: UUID
    filename: str
    status: DocumentStatus
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    total_amount: Decimal | None = None
    currency: str | None = None
    score: float
    snippet: str
    page_no: int | None = None
    matched_by: list[str] = Field(default_factory=list)


class SearchResponse(BaseModel):
    """Search response payload for GET /search."""

    query: str
    mode: str
    total: int
    items: list[SearchHitItem]


class ErrorResponse(BaseModel):
    """Consistent error envelope returned by API error handlers."""

    error: str
    detail: str
    code: str
