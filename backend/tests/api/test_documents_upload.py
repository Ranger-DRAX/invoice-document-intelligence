"""Phase 1 API tests for multi-file upload and document status."""

from __future__ import annotations

import hashlib
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, ProcessingEvent, ProcessingJob


def test_upload_multiple_documents_creates_db_rows_and_returns_status(
    client: TestClient, db_session: Session
) -> None:
    """Uploading PDF and PNG files stores bytes, sha256, sniffed type, and queued status."""
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"

    response = client.post(
        "/documents",
        files=[
            ("files", ("invoice1.pdf", pdf_bytes, "application/pdf")),
            ("files", ("scan1.png", png_bytes, "image/png")),
        ],
    )
    assert response.status_code == 201
    payload = response.json()
    assert len(payload["documents"]) == 2

    first, second = payload["documents"]
    assert first["filename"] == "invoice1.pdf"
    assert first["file_type"] == "pdf"
    assert first["mime_type"] == "application/pdf"
    assert first["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()
    assert first["status"] == "queued"

    assert second["filename"] == "scan1.png"
    assert second["file_type"] == "image"
    assert second["mime_type"] == "image/png"
    assert second["sha256"] == hashlib.sha256(png_bytes).hexdigest()

    # Verify DB rows were persisted
    docs = db_session.scalars(select(Document)).all()
    jobs = db_session.scalars(select(ProcessingJob)).all()
    events = db_session.scalars(select(ProcessingEvent)).all()
    assert len(docs) == 2
    assert len(jobs) == 2
    assert len(events) == 2

    # Check status endpoint
    status_resp = client.get(f"/documents/{first['id']}/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["id"] == first["id"]
    assert status_data["status"] == "queued"
    assert status_data["attempts"] == 0
    assert len(status_data["events"]) == 1
    assert status_data["events"][0]["stage"] == "queued"


def test_upload_requires_at_least_one_file(client: TestClient) -> None:
    """POST /documents without files returns 422."""
    response = client.post("/documents")
    assert response.status_code == 422


def test_get_status_not_found_returns_404(client: TestClient) -> None:
    """GET /documents/{unknown}/status returns structured 404."""
    missing_id = uuid.uuid4()
    response = client.get(f"/documents/{missing_id}/status")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "document_not_found"
