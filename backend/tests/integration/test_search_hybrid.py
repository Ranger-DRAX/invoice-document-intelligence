"""Integration and API tests for PostgreSQL tsvector + ChromaDB hybrid search."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Document, Extraction
from app.schemas.document_text import DocumentText, PageText
from app.schemas.extraction import ExtractedField, ExtractionResult
from app.search.embeddings import ChromaVectorStore, DeterministicHashEmbedder
from app.search.hybrid import index_document_chunks, search_documents


def _seed_searchable_doc(
    db: Session,
    *,
    embedder: DeterministicHashEmbedder,
    vector_store: ChromaVectorStore,
    filename: str,
    supplier: str,
    invoice_no: str,
    inv_date: date,
    total: Decimal,
    status: str,
    text: str,
) -> uuid.UUID:
    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        filename=filename,
        mime_type="application/pdf",
        file_type="pdf",
        sha256=f"sha-{doc_id}",
        storage_path=f"/tmp/{filename}",
        status=status,
    )
    db.add(doc)
    ext_res = ExtractionResult(
        invoice_number=ExtractedField[str](value=invoice_no, confidence=0.95),
        invoice_date=ExtractedField[date](value=inv_date, confidence=0.95),
        supplier_name=ExtractedField[str](value=supplier, confidence=0.95),
        total=ExtractedField[Decimal](value=total, confidence=0.95),
        currency=ExtractedField[str](value="USD", confidence=0.95),
    )
    db.add(
        Extraction(
            document_id=doc_id,
            version=1,
            is_current=True,
            result=ext_res.model_dump(mode="json"),
            model="test",
            overall_confidence=0.95,
            invoice_number=invoice_no,
            invoice_date=inv_date,
            supplier_name=supplier,
            total_amount=total,
            currency="USD",
        )
    )
    db.commit()

    doc_text = DocumentText(
        source_type="pdf_digital",
        pages=[PageText(page_no=1, method="text_layer", text=text)],
    )
    index_document_chunks(
        db=db,
        document_id=doc_id,
        doc_text=doc_text,
        embedder=embedder,
        vector_store=vector_store,
    )
    return doc_id


def test_keyword_semantic_and_hybrid_search_rank_relevant_first(
    db_session: Session, tmp_path: Path
) -> None:
    """Keyword, semantic, and hybrid RRF modes rank matching invoices first."""
    embedder = DeterministicHashEmbedder(dim=384)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma", collection_name="test_chunks")

    med_id = _seed_searchable_doc(
        db_session,
        embedder=embedder,
        vector_store=store,
        filename="medical_gloves.pdf",
        supplier="Acme Medical Supplies",
        invoice_no="INV-MED-1",
        inv_date=date(2026, 2, 10),
        total=Decimal("250.00"),
        status="completed",
        text="Surgical nitrile examination gloves and sterile diagnostic thermometer",
    )
    _seed_searchable_doc(
        db_session,
        embedder=embedder,
        vector_store=store,
        filename="cloud_hosting.pdf",
        supplier="CloudScale Corp",
        invoice_no="INV-CLD-2",
        inv_date=date(2026, 4, 15),
        total=Decimal("1200.00"),
        status="needs_review",
        text="Monthly Kubernetes cluster compute nodes and object storage bandwidth",
    )

    for mode in ("keyword", "semantic", "hybrid"):
        res = search_documents(
            db_session,
            q="surgical gloves thermometer",
            mode=mode,  # type: ignore[arg-type]
            embedder=embedder,
            vector_store=store,
        )
        assert res.total >= 1
        assert res.items[0].document_id == med_id

    # Structured filter excludes medical invoice when filtering status=needs_review
    filtered = search_documents(
        db_session,
        q="gloves",
        mode="hybrid",
        status="needs_review",
        embedder=embedder,
        vector_store=store,
    )
    assert filtered.total == 0
    assert filtered.items == []


def test_search_endpoint_handles_empty_and_special_characters(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch: object
) -> None:
    """GET /search handles empty queries, special characters, and mode validation."""
    embedder = DeterministicHashEmbedder(dim=384)
    store = ChromaVectorStore(persist_dir=tmp_path / "chroma_api", collection_name="api_chunks")
    monkeypatch.setattr("app.api.search.get_embedder", lambda _s: embedder)  # type: ignore[attr-defined]
    monkeypatch.setattr("app.api.search.get_vector_store", lambda _s: store)  # type: ignore[attr-defined]

    _seed_searchable_doc(
        db_session,
        embedder=embedder,
        vector_store=store,
        filename="obrien.pdf",
        supplier="O'Brien & Sons",
        invoice_no="INV-99",
        inv_date=date(2026, 5, 1),
        total=Decimal("400.00"),
        status="completed",
        text="O'Brien & Sons electrical cabling maintenance $400.00",
    )

    empty_resp = client.get("/search?q=&mode=hybrid")
    assert empty_resp.status_code == 200
    assert empty_resp.json()["items"] == []

    special_resp = client.get(
        "/search", params={"q": "O'Brien & (maintenance) $400!", "mode": "hybrid"}
    )
    assert special_resp.status_code == 200
    assert special_resp.json()["total"] >= 1

    bad_mode = client.get("/search?q=test&mode=invalid")
    assert bad_mode.status_code == 422
