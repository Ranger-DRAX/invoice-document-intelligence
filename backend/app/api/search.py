"""Hybrid search API endpoint."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.api import DocumentStatus, SearchResponse
from app.search.embeddings import get_embedder, get_vector_store
from app.search.hybrid import SearchMode, search_documents

router = APIRouter(tags=["search"])


@router.get(
    "/search",
    response_model=SearchResponse,
    summary="Search processed invoices via keyword, semantic, or hybrid RRF",
)
def search_invoices(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    q: Annotated[str, Query(description="Search query text")] = "",
    mode: Annotated[SearchMode, Query()] = "hybrid",
    doc_status: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    supplier: Annotated[str | None, Query()] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    min_amount: Annotated[Decimal | None, Query()] = None,
    max_amount: Annotated[Decimal | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SearchResponse:
    """Search indexed document chunks using PostgreSQL FTS, ChromaDB, or hybrid RRF."""
    return search_documents(
        db,
        q=q,
        mode=mode,
        status=doc_status.value if doc_status else None,
        supplier=supplier,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        limit=limit,
        offset=offset,
        embedder=get_embedder(settings),
        vector_store=get_vector_store(settings),
        settings=settings,
    )
