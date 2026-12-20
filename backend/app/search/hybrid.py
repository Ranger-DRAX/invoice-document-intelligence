"""Hybrid search combining PostgreSQL tsvector FTS and ChromaDB via Reciprocal Rank Fusion."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Chunk, Document, Extraction
from app.schemas.api import DocumentStatus, SearchHitItem, SearchResponse
from app.schemas.document_text import DocumentText
from app.search.chunking import chunk_document_text
from app.search.embeddings import Embedder, VectorStore, get_embedder, get_vector_store

SearchMode = Literal["keyword", "semantic", "hybrid"]


def reciprocal_rank_fusion(
    *ranked_lists: list[str],
    k: int = 60,
) -> list[tuple[str, float]]:
    """Fuse multiple ordered ID lists via Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank_idx, doc_id in enumerate(ranked, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank_idx)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


def index_document_chunks(
    db: Session,
    document_id: uuid.UUID,
    doc_text: DocumentText,
    *,
    embedder: Embedder | None = None,
    vector_store: VectorStore | None = None,
    settings: Settings | None = None,
) -> int:
    """Chunk DocumentText, store PostgreSQL tsvector rows, and upsert ChromaDB vectors."""
    chunks = chunk_document_text(doc_text)
    db.execute(delete(Chunk).where(Chunk.document_id == document_id))

    active_embedder = embedder or get_embedder(settings)
    active_store = vector_store or get_vector_store(settings)

    if not chunks:
        active_store.delete_document(document_id)
        db.commit()
        return 0

    embeddings = active_embedder.embed_texts([c.text for c in chunks])
    chroma_ids = active_store.upsert_chunks(document_id, chunks, embeddings)

    for chunk, chroma_id in zip(chunks, chroma_ids, strict=True):
        db.add(
            Chunk(
                document_id=document_id,
                chunk_no=chunk.chunk_no,
                page_no=chunk.page_no,
                text=chunk.text,
                chroma_id=chroma_id,
            )
        )
    db.commit()
    return len(chunks)


def _filtered_document_ids(
    db: Session,
    *,
    status: str | None,
    supplier: str | None,
    date_from: date | None,
    date_to: date | None,
    min_amount: Decimal | None,
    max_amount: Decimal | None,
) -> list[uuid.UUID] | None:
    has_filters = any(
        x is not None and x != ""
        for x in (status, supplier, date_from, date_to, min_amount, max_amount)
    )
    if not has_filters:
        return None

    preds: list[ColumnElement[bool]] = []
    if status:
        preds.append(Document.status == status)
    if supplier:
        preds.append(Extraction.supplier_name.ilike(f"%{supplier.strip()}%"))
    if date_from is not None:
        preds.append(Extraction.invoice_date >= date_from)
    if date_to is not None:
        preds.append(Extraction.invoice_date <= date_to)
    if min_amount is not None:
        preds.append(Extraction.total_amount >= min_amount)
    if max_amount is not None:
        preds.append(Extraction.total_amount <= max_amount)

    stmt = (
        select(Document.id)
        .outerjoin(
            Extraction,
            (Extraction.document_id == Document.id) & (Extraction.is_current.is_(True)),
        )
        .where(*preds)
    )
    return list(db.scalars(stmt).all())


def _keyword_search(
    db: Session,
    query_text: str,
    *,
    candidate_doc_ids: list[uuid.UUID] | None,
    top_k: int,
) -> tuple[list[str], dict[str, tuple[str, int | None, float]]]:
    """Run PostgreSQL tsvector full-text search using plainto_tsquery (safe on punctuation)."""
    if candidate_doc_ids is not None and len(candidate_doc_ids) == 0:
        return [], {}

    tsq = func.plainto_tsquery("english", query_text)
    rank_expr = func.ts_rank_cd(Chunk.tsv, tsq)
    stmt = (
        select(Chunk.document_id, Chunk.text, Chunk.page_no, rank_expr.label("rank"))
        .where(Chunk.tsv.op("@@")(tsq))
        .order_by(rank_expr.desc())
        .limit(top_k * 3)
    )
    if candidate_doc_ids is not None:
        stmt = stmt.where(Chunk.document_id.in_(candidate_doc_ids))

    rows = db.execute(stmt).all()
    ranked_ids: list[str] = []
    snippets: dict[str, tuple[str, int | None, float]] = {}
    for doc_id, chunk_text, page_no, score in rows:
        key = str(doc_id)
        if key not in snippets:
            ranked_ids.append(key)
            snippets[key] = (chunk_text[:280], page_no, float(score))
    return ranked_ids, snippets


def search_documents(
    db: Session,
    *,
    q: str,
    mode: SearchMode = "hybrid",
    status: str | None = None,
    supplier: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    limit: int = 20,
    offset: int = 0,
    embedder: Embedder | None = None,
    vector_store: VectorStore | None = None,
    settings: Settings | None = None,
) -> SearchResponse:
    """Execute keyword, semantic, or RRF hybrid search across indexed invoice chunks."""
    cleaned = q.strip()
    if not cleaned:
        return SearchResponse(query=q, mode=mode, total=0, items=[])

    candidate_ids = _filtered_document_ids(
        db,
        status=status,
        supplier=supplier,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
    )
    if candidate_ids is not None and len(candidate_ids) == 0:
        return SearchResponse(query=q, mode=mode, total=0, items=[])

    fetch_k = max(limit + offset, 30)
    kw_ids: list[str] = []
    kw_snippets: dict[str, tuple[str, int | None, float]] = {}
    sem_ids: list[str] = []
    sem_snippets: dict[str, tuple[str, int | None, float]] = {}

    if mode in ("keyword", "hybrid"):
        kw_ids, kw_snippets = _keyword_search(
            db, cleaned, candidate_doc_ids=candidate_ids, top_k=fetch_k
        )

    if mode in ("semantic", "hybrid"):
        active_embedder = embedder or get_embedder(settings)
        active_store = vector_store or get_vector_store(settings)
        query_vec = active_embedder.embed_query(cleaned)
        doc_id_strs = [str(d) for d in candidate_ids] if candidate_ids is not None else None
        matches = active_store.query(query_vec, top_k=fetch_k * 3, document_ids=doc_id_strs)
        for match in matches:
            sim = 1.0 - match.distance
            if sim <= 0.05:
                continue
            if match.document_id not in sem_snippets:
                sem_ids.append(match.document_id)
                sem_snippets[match.document_id] = (match.text[:280], match.page_no, sim)

    scored_ids: list[tuple[str, float]]
    if mode == "keyword":
        scored_ids = [(doc_id, kw_snippets[doc_id][2]) for doc_id in kw_ids]
    elif mode == "semantic":
        scored_ids = [(doc_id, sem_snippets[doc_id][2]) for doc_id in sem_ids]
    else:
        scored_ids = reciprocal_rank_fusion(kw_ids, sem_ids, k=60)

    total = len(scored_ids)
    page_slice = scored_ids[offset : offset + limit]
    if not page_slice:
        return SearchResponse(query=q, mode=mode, total=total, items=[])

    ordered_uuids = [uuid.UUID(doc_id) for doc_id, _ in page_slice]
    rows = db.execute(
        select(Document, Extraction)
        .outerjoin(
            Extraction,
            (Extraction.document_id == Document.id) & (Extraction.is_current.is_(True)),
        )
        .where(Document.id.in_(ordered_uuids))
    ).all()
    row_map = {str(doc.id): (doc, ext) for doc, ext in rows}

    items: list[SearchHitItem] = []
    for doc_id_str, score in page_slice:
        pair = row_map.get(doc_id_str)
        if pair is None:
            continue
        doc, ext = pair
        matched_by: list[str] = []
        if doc_id_str in kw_snippets:
            matched_by.append("keyword")
        if doc_id_str in sem_snippets:
            matched_by.append("semantic")

        snippet, page_no, _ = kw_snippets.get(
            doc_id_str, sem_snippets.get(doc_id_str, ("", None, 0.0))
        )
        items.append(
            SearchHitItem(
                document_id=doc.id,
                filename=doc.filename,
                status=DocumentStatus(doc.status),
                invoice_number=ext.invoice_number if ext else None,
                invoice_date=ext.invoice_date if ext else None,
                supplier_name=ext.supplier_name if ext else None,
                total_amount=ext.total_amount if ext else None,
                currency=ext.currency if ext else None,
                score=round(score, 6),
                snippet=snippet,
                page_no=page_no,
                matched_by=matched_by,
            )
        )

    return SearchResponse(query=q, mode=mode, total=total, items=items)
