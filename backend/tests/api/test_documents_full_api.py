"""Phase 6 API tests for result, list/filter, correction versioning, reprocess, and concurrency."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Correction,
    Document,
    Extraction,
    LineItem,
    ProcessingJob,
    ValidationIssueRecord,
)
from app.schemas.api import DocumentStatus
from app.schemas.extraction import ExtractedField, ExtractionResult, LineItemExtracted


def _seed_processed_doc(
    db: Session,
    tmp_path: Path,
    *,
    filename: str = "inv.pdf",
    sha256: str = "seedhash",
    status: str = DocumentStatus.NEEDS_REVIEW.value,
    invoice_number: str = "INV-100",
    invoice_date: date = date(2026, 4, 1),
    supplier: str = "Acme Supplies",
    subtotal: Decimal = Decimal("100.00"),
    tax: Decimal = Decimal("10.00"),
    total: Decimal = Decimal("999.00"),  # intentional mismatch -> needs_review
) -> uuid.UUID:
    file_path = tmp_path / f"{uuid.uuid4()}_{filename}"
    file_path.write_bytes(b"%PDF-1.4\n%%EOF\n")

    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        filename=filename,
        mime_type="application/pdf",
        file_type="pdf",
        sha256=sha256,
        storage_path=str(file_path),
        status=status,
    )
    db.add(doc)
    db.add(ProcessingJob(document_id=doc_id, attempts=1, finished_at=datetime.now(UTC)))

    ext_res = ExtractionResult(
        invoice_number=ExtractedField[str](value=invoice_number, confidence=0.95),
        invoice_date=ExtractedField[date](value=invoice_date, confidence=0.95),
        supplier_name=ExtractedField[str](value=supplier, confidence=0.95),
        customer_name=ExtractedField[str](value="CareGuide", confidence=0.95),
        subtotal=ExtractedField[Decimal](value=subtotal, confidence=0.95),
        tax=ExtractedField[Decimal](value=tax, confidence=0.95),
        total=ExtractedField[Decimal](value=total, confidence=0.95),
        currency=ExtractedField[str](value="USD", confidence=0.98),
        line_items=[
            LineItemExtracted(
                description="Gloves",
                quantity=Decimal("2"),
                unit_price=Decimal("50.00"),
                amount=Decimal("100.00"),
                confidence=0.95,
            )
        ],
    )
    ext = Extraction(
        document_id=doc_id,
        version=1,
        is_current=True,
        result=ext_res.model_dump(mode="json"),
        model="gemini-3.5-flash-lite",
        overall_confidence=0.95,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        supplier_name=supplier,
        total_amount=total,
        currency="USD",
    )
    db.add(ext)
    db.flush()
    db.add(
        LineItem(
            extraction_id=ext.id,
            description="Gloves",
            quantity=Decimal("2"),
            unit_price=Decimal("50.00"),
            amount=Decimal("100.00"),
        )
    )
    if subtotal + tax != total:
        db.add(
            ValidationIssueRecord(
                extraction_id=ext.id,
                code="TOTAL_MISMATCH",
                field="total",
                severity="error",
                message="Mismatch",
            )
        )
    db.commit()
    return doc_id


def test_get_result_and_download_file(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    """GET /documents/{id}/result and /file return extraction, issues, and original bytes."""
    doc_id = _seed_processed_doc(db_session, tmp_path)

    resp = client.get(f"/documents/{doc_id}/result")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(doc_id)
    assert data["status"] == "needs_review"
    assert data["extraction"]["version"] == 1
    assert data["extraction"]["result"]["invoice_number"]["value"] == "INV-100"
    assert len(data["issues"]) == 1
    assert data["issues"][0]["code"] == "TOTAL_MISMATCH"

    file_resp = client.get(f"/documents/{doc_id}/file")
    assert file_resp.status_code == 200
    assert file_resp.content.startswith(b"%PDF-1.4")

    missing = uuid.uuid4()
    assert client.get(f"/documents/{missing}/result").status_code == 404
    assert client.get("/documents/not-a-uuid/result").status_code == 422


def test_list_documents_filters_and_pagination(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    """GET /documents filters by status, supplier, date range, amount, and pagination."""
    _seed_processed_doc(
        db_session,
        tmp_path,
        filename="a.pdf",
        sha256="h1",
        status="completed",
        invoice_number="INV-1",
        invoice_date=date(2026, 1, 10),
        supplier="Alpha Medical",
        total=Decimal("110.00"),
    )
    _seed_processed_doc(
        db_session,
        tmp_path,
        filename="b.pdf",
        sha256="h2",
        status="needs_review",
        invoice_number="INV-2",
        invoice_date=date(2026, 3, 20),
        supplier="Beta Logistics",
        total=Decimal("550.00"),
    )

    all_resp = client.get("/documents?limit=1&offset=0")
    assert all_resp.status_code == 200
    assert all_resp.json()["total"] == 2
    assert len(all_resp.json()["items"]) == 1

    filtered = client.get(
        "/documents?status=completed&supplier=alpha&date_from=2026-01-01&date_to=2026-02-01"
        "&min_amount=100&max_amount=200"
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["invoice_number"] == "INV-1"


def test_patch_result_creates_new_version_logs_corrections_and_revalidates(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    """PATCH /documents/{id}/result creates v2, logs corrections, and resolves needs_review."""
    doc_id = _seed_processed_doc(db_session, tmp_path, total=Decimal("999.00"))

    patch_resp = client.patch(
        f"/documents/{doc_id}/result",
        json={"total": "110.00", "corrected_by": "alice"},
    )
    assert patch_resp.status_code == 200
    body = patch_resp.json()
    assert body["status"] == "completed"
    assert body["extraction"]["version"] == 2
    assert Decimal(str(body["extraction"]["result"]["total"]["value"])) == Decimal("110.00")
    assert body["issues"] == []
    assert len(body["corrections"]) == 1
    assert body["corrections"][0]["field"] == "total"
    assert body["corrections"][0]["corrected_by"] == "alice"

    versions = db_session.scalars(
        select(Extraction).where(Extraction.document_id == doc_id).order_by(Extraction.version)
    ).all()
    assert len(versions) == 2
    assert versions[0].is_current is False
    assert versions[1].is_current is True
    corrs = db_session.scalars(select(Correction)).all()
    assert len(corrs) == 1

    assert (
        client.patch(f"/documents/{uuid.uuid4()}/result", json={"total": "10"}).status_code == 404
    )


def test_reprocess_only_allowed_for_failed_documents(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    """POST /documents/{id}/reprocess succeeds for failed docs and returns 409 otherwise."""
    ok_id = _seed_processed_doc(db_session, tmp_path, status="completed", total=Decimal("110.00"))
    conflict = client.post(f"/documents/{ok_id}/reprocess")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "invalid_state_transition"

    failed_id = uuid.uuid4()
    db_session.add(
        Document(
            id=failed_id,
            filename="fail.pdf",
            mime_type="application/pdf",
            file_type="pdf",
            sha256="failhash",
            storage_path=str(tmp_path / "fail.pdf"),
            status="failed",
        )
    )
    db_session.add(ProcessingJob(document_id=failed_id, attempts=1, last_error="corrupt_file"))
    db_session.commit()

    reproc = client.post(f"/documents/{failed_id}/reprocess")
    assert reproc.status_code == 202
    assert reproc.json()["status"] == "queued"

    assert client.post(f"/documents/{uuid.uuid4()}/reprocess").status_code == 404


def test_concurrent_uploads_succeed(client: TestClient) -> None:
    """Concurrent POST /documents requests store all files without DB conflicts."""

    def _upload(i: int) -> int:
        resp = client.post(
            "/documents",
            files=[
                ("files", (f"c{i}.csv", f"invoice,total\nINV-{i},10.00\n".encode(), "text/csv"))
            ],
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(_upload, range(6)))

    assert codes == [201] * 6
