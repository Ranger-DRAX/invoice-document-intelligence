"""Deterministic evaluation metric computations for invoice extraction."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz

from app.ai.postprocess import parse_decimal, parse_iso_date
from app.schemas.extraction import ExtractionResult

SCALAR_FIELDS: tuple[str, ...] = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
)
AMOUNT_FIELDS: frozenset[str] = frozenset({"subtotal", "tax", "total"})


def normalize_text(val: Any) -> str | None:
    """Normalize string values for exact comparison."""
    if val is None:
        return None
    s = re.sub(r"\s+", " ", str(val).strip().lower())
    return s or None


def scalar_field_matches(field_name: str, predicted: Any, truth: Any) -> bool:
    """Evaluate a single scalar field against ground truth."""
    if truth is None and predicted is None:
        return True
    if truth is None or predicted is None:
        return False

    if field_name in AMOUNT_FIELDS:
        p_dec = parse_decimal(predicted)
        t_dec = parse_decimal(truth)
        if p_dec is None or t_dec is None:
            return False
        return abs(p_dec - t_dec) <= Decimal("0.01")

    if field_name == "invoice_date":
        return parse_iso_date(predicted) == parse_iso_date(truth)

    if field_name == "currency":
        return str(predicted).strip().upper() == str(truth).strip().upper()

    return normalize_text(predicted) == normalize_text(truth)


def line_item_prf(
    predicted_items: list[dict[str, Any]],
    truth_items: list[dict[str, Any]],
) -> tuple[float, float, float]:
    """Compute line-item precision, recall, F1 via greedy description+amount matching."""
    if not predicted_items and not truth_items:
        return 1.0, 1.0, 1.0
    if not predicted_items or not truth_items:
        return 0.0, 0.0, 0.0

    matched_truth: set[int] = set()
    tp = 0
    for pred in predicted_items:
        p_desc = normalize_text(pred.get("description")) or ""
        p_amt = parse_decimal(pred.get("amount"))
        for idx, tr in enumerate(truth_items):
            if idx in matched_truth:
                continue
            t_desc = normalize_text(tr.get("description")) or ""
            t_amt = parse_decimal(tr.get("amount"))
            amt_ok = p_amt is not None and t_amt is not None and abs(p_amt - t_amt) <= Decimal("0.01")
            desc_ok = bool(p_desc and t_desc and fuzz.token_sort_ratio(p_desc, t_desc) >= 75.0)
            if amt_ok and desc_ok:
                matched_truth.add(idx)
                tp += 1
                break

    precision = tp / len(predicted_items)
    recall = tp / len(truth_items)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return precision, recall, f1


def percentile(values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0..100)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    k = (len(ordered) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return ordered[int(k)]
    return ordered[f] * (c - k) + ordered[c] * (k - f)


@dataclass
class DocEvalScore:
    """Per-document evaluation measurements."""

    doc_id: str
    split: str
    file_type: str
    scenario: str
    succeeded: bool
    status: str
    elapsed_sec: float
    field_correct: int
    field_total: int
    non_null_predicted: int
    hallucinated_count: int
    line_precision: float
    line_recall: float
    line_f1: float
    error_message: str | None = None
    field_details: dict[str, bool] | None = None


def score_extraction(
    *,
    doc_id: str,
    split: str,
    file_type: str,
    scenario: str,
    status: str,
    elapsed_sec: float,
    extraction: ExtractionResult | None,
    truth: dict[str, Any],
    source_text: str,
    error_message: str | None = None,
) -> DocEvalScore:
    """Score one processed document against its ground-truth JSON."""
    if extraction is None:
        return DocEvalScore(
            doc_id=doc_id,
            split=split,
            file_type=file_type,
            scenario=scenario,
            succeeded=False,
            status=status,
            elapsed_sec=elapsed_sec,
            field_correct=0,
            field_total=len(SCALAR_FIELDS),
            non_null_predicted=0,
            hallucinated_count=0,
            line_precision=0.0,
            line_recall=0.0,
            line_f1=0.0,
            error_message=error_message,
            field_details={f: False for f in SCALAR_FIELDS},
        )

    source_lower = re.sub(r"\s+", " ", source_text.lower())
    correct = 0
    non_null_pred = 0
    hallucinated = 0
    details: dict[str, bool] = {}

    for field_name in SCALAR_FIELDS:
        pred_val = getattr(extraction, field_name).value
        truth_val = truth.get(field_name)
        ok = scalar_field_matches(field_name, pred_val, truth_val)
        details[field_name] = ok
        if ok:
            correct += 1
        if pred_val is not None:
            non_null_pred += 1
            if not ok and truth_val is None:
                # Predicted a value where ground truth has null; check if absent from source too
                norm_pred = normalize_text(pred_val) or ""
                if norm_pred not in source_lower:
                    hallucinated += 1
            elif not ok and truth_val is not None:
                norm_pred = normalize_text(pred_val) or ""
                if norm_pred and norm_pred not in source_lower and field_name not in AMOUNT_FIELDS:
                    hallucinated += 1

    pred_lines = [li.model_dump() for li in extraction.line_items]
    truth_lines = list(truth.get("line_items") or [])
    p, r, f1 = line_item_prf(pred_lines, truth_lines)

    return DocEvalScore(
        doc_id=doc_id,
        split=split,
        file_type=file_type,
        scenario=scenario,
        succeeded=True,
        status=status,
        elapsed_sec=elapsed_sec,
        field_correct=correct,
        field_total=len(SCALAR_FIELDS),
        non_null_predicted=non_null_pred,
        hallucinated_count=hallucinated,
        line_precision=p,
        line_recall=r,
        line_f1=f1,
        error_message=error_message,
        field_details=details,
    )
