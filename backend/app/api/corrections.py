"""Manual correction endpoints creating versioned extractions."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.api import CorrectionPatchRequest, DocumentResultResponse
from app.services.document_service import apply_corrections

router = APIRouter(prefix="/documents", tags=["corrections"])


@router.patch(
    "/{document_id}/result",
    response_model=DocumentResultResponse,
    summary="Submit manual corrections and re-validate",
)
def patch_document_result(
    document_id: uuid.UUID,
    payload: CorrectionPatchRequest,
    db: Annotated[Session, Depends(get_db)],
) -> DocumentResultResponse:
    """Create a new extraction version, log per-field corrections, and re-run validation."""
    return apply_corrections(db=db, document_id=document_id, patch=payload)
