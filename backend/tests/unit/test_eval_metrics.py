"""Unit tests for evaluation scoring and metric functions."""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.schemas.extraction import ExtractedField, ExtractionResult

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "eval"))

from metrics import line_item_prf, percentile, scalar_field_matches, score_extraction  # noqa: E402


def test_scalar_field_matches_and_tolerances() -> None:
    """Amounts respect +-0.01 tolerance; dates, strings, and nulls match accurately."""
    assert scalar_field_matches("total", Decimal("100.01"), "100.00") is True
    assert scalar_field_matches("total", Decimal("100.02"), "100.00") is False
    assert scalar_field_matches("invoice_date", date(2026, 4, 1), "2026-04-01") is True
    assert scalar_field_matches("supplier_name", "  Acme   Corp ", "acme corp") is True
    assert scalar_field_matches("tax", None, None) is True
    assert scalar_field_matches("tax", "10.00", None) is False


def test_line_item_prf_and_percentile() -> None:
    """Line-item precision/recall/F1 and percentile interpolation calculate accurately."""
    pred = [
        {"description": "Surgical Gloves Box", "amount": "250.00"},
        {"description": "Extra Unknown", "amount": "10.00"},
    ]
    truth = [{"description": "Surgical Gloves Box", "amount": "250.00"}]
    p, r, f1 = line_item_prf(pred, truth)
    assert p == 0.5
    assert r == 1.0
    assert abs(f1 - (2 / 3)) < 1e-6
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5


def test_score_extraction_counts_hallucination_when_truth_is_null() -> None:
    """Non-null prediction absent from source where truth is null increments hallucinated_count."""
    ext = ExtractionResult(
        invoice_number=ExtractedField[str](value="INV-1", confidence=0.9),
        tax=ExtractedField[Decimal](value=Decimal("99.99"), confidence=0.9),
    )
    score = score_extraction(
        doc_id="d1",
        split="synthetic",
        file_type="pdf_digital",
        scenario="missing_tax",
        status="needs_review",
        elapsed_sec=0.5,
        extraction=ext,
        truth={"invoice_number": "INV-1", "tax": None},
        source_text="Invoice Number: INV-1 Total: 100.00",
    )
    assert score.hallucinated_count == 1
