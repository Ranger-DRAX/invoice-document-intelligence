"""Integration tests for full extraction -> AI -> validation -> DB pipeline."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_client import FakeLLMClient
from app.config import Settings
from app.db.models import (
    Document,
    DocumentPage,
    Extraction,
    LineItem,
    ProcessingEvent,
    ProcessingJob,
    ValidationIssueRecord,
)
from app.schemas.api import DocumentStatus
from app.services.pipeline import run_document_pipeline


def _create_pdf_file(path: Path, lines: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    y = 740
    for line in lines:
        c.drawString(72, y, line)
        y -= 20
    c.save()


def test_full_pipeline_completed_and_duplicate_needs_review(
    db_session: Session, tmp_path: Path
) -> None:
    """Pipeline processes PDF -> DB extraction -> completed, then flags duplicate."""
    pdf_path = tmp_path / "inv_ok.pdf"
    _create_pdf_file(
        pdf_path,
        [
            "Invoice Number: INV-INT-100",
            "Invoice Date: 2026-04-10",
            "Supplier: Acme Medical LLC",
            "Customer: CareGuide Health",
            "Gloves | Qty 2 | Unit Price 50.00 | Amount 100.00",
            "Subtotal: 100.00",
            "Tax: 10.00",
            "Total: 110.00 USD",
        ],
    )

    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        filename="inv_ok.pdf",
        mime_type="application/pdf",
        file_type="pdf",
        sha256="hash-unique-1",
        storage_path=str(pdf_path),
        status=DocumentStatus.QUEUED.value,
    )
    db_session.add(doc)
    db_session.add(ProcessingJob(document_id=doc_id, attempts=0))
    db_session.add(ProcessingEvent(document_id=doc_id, stage="queued", message="Queued"))
    db_session.commit()

    valid_json = json.dumps(
        {
            "invoice_number": {
                "value": "INV-INT-100",
                "confidence": 0.98,
                "evidence": "INV-INT-100",
                "page": 1,
            },
            "invoice_date": {
                "value": "2026-04-10",
                "confidence": 0.97,
                "evidence": "2026-04-10",
                "page": 1,
            },
            "supplier_name": {
                "value": "Acme Medical LLC",
                "confidence": 0.96,
                "evidence": "Acme Medical LLC",
                "page": 1,
            },
            "customer_name": {
                "value": "CareGuide Health",
                "confidence": 0.95,
                "evidence": "CareGuide Health",
                "page": 1,
            },
            "subtotal": {"value": "100.00", "confidence": 0.96, "evidence": "100.00", "page": 1},
            "tax": {"value": "10.00", "confidence": 0.95, "evidence": "10.00", "page": 1},
            "total": {"value": "110.00", "confidence": 0.99, "evidence": "110.00", "page": 1},
            "currency": {"value": "USD", "confidence": 0.99, "evidence": "USD", "page": 1},
            "line_items": [
                {
                    "description": "Gloves",
                    "quantity": "2",
                    "unit_price": "50.00",
                    "amount": "100.00",
                    "confidence": 0.96,
                    "evidence": "Gloves | Qty 2 | Unit Price 50.00 | Amount 100.00",
                    "page": 1,
                }
            ],
        }
    )

    settings = Settings(
        storage_dir=tmp_path,
        chroma_persist_dir=tmp_path / "chroma",
        embedder_provider="hash",
    )
    run_document_pipeline(
        db=db_session,
        document_id=doc_id,
        settings=settings,
        llm_client=FakeLLMClient(responses=[valid_json]),
    )

    refreshed = db_session.get(Document, doc_id)
    assert refreshed is not None
    assert refreshed.status == DocumentStatus.COMPLETED.value

    pages = db_session.scalars(select(DocumentPage).where(DocumentPage.document_id == doc_id)).all()
    assert len(pages) == 1
    assert pages[0].method == "text_layer"

    ext = db_session.scalar(select(Extraction).where(Extraction.document_id == doc_id))
    assert ext is not None
    assert ext.is_current is True
    assert ext.invoice_number == "INV-INT-100"

    items = db_session.scalars(select(LineItem).where(LineItem.extraction_id == ext.id)).all()
    assert len(items) == 1

    events = db_session.scalars(
        select(ProcessingEvent)
        .where(ProcessingEvent.document_id == doc_id)
        .order_by(ProcessingEvent.created_at)
    ).all()
    stages = [e.stage for e in events]
    assert "extracting" in stages
    assert "ai_extraction" in stages
    assert "validating" in stages
    assert "completed" in stages

    # Second upload with identical sha256 -> needs_review due to DUPLICATE_FILE_HASH
    doc2_id = uuid.uuid4()
    db_session.add(
        Document(
            id=doc2_id,
            filename="inv_dup.pdf",
            mime_type="application/pdf",
            file_type="pdf",
            sha256="hash-unique-1",
            storage_path=str(pdf_path),
            status=DocumentStatus.QUEUED.value,
        )
    )
    db_session.add(ProcessingJob(document_id=doc2_id, attempts=0))
    db_session.commit()

    run_document_pipeline(
        db=db_session,
        document_id=doc2_id,
        settings=settings,
        llm_client=FakeLLMClient(responses=[valid_json]),
    )
    doc2 = db_session.get(Document, doc2_id)
    assert doc2 is not None
    assert doc2.status == DocumentStatus.NEEDS_REVIEW.value
    ext2 = db_session.scalar(select(Extraction).where(Extraction.document_id == doc2_id))
    assert ext2 is not None
    issues = db_session.scalars(
        select(ValidationIssueRecord).where(ValidationIssueRecord.extraction_id == ext2.id)
    ).all()
    assert any(i.code == "DUPLICATE_FILE_HASH" for i in issues)


def test_upload_dispatches_background_task(client: TestClient, monkeypatch: object) -> None:
    """POST /documents enqueues the uploaded document ID via task dispatcher."""
    dispatched: list[str] = []

    def _fake_enqueue(doc_id: str) -> None:
        dispatched.append(doc_id)

    monkeypatch.setattr("app.services.document_service.enqueue_document_task", _fake_enqueue)  # type: ignore[attr-defined]
    resp = client.post(
        "/documents",
        files=[("files", ("a.csv", b"invoice_number,total\nINV-1,10.00\n", "text/csv"))],
    )
    assert resp.status_code == 201
    doc_id = resp.json()["documents"][0]["id"]
    assert dispatched == [doc_id]
