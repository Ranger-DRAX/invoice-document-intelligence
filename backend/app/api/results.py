"""Document extraction result endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.api import DocumentResultResponse
from app.services.document_service import get_document_result

router = APIRouter(prefix="/documents", tags=["results"])


@router.get(
    "/{document_id}/result",
    response_model=DocumentResultResponse,
    summary="Get full extraction result, validation issues, pages, and corrections",
)
def document_result(
    document_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> DocumentResultResponse:
    """Return full document inspection payload."""
    return get_document_result(db=db, document_id=document_id)
