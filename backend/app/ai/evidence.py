"""Evidence verification to eliminate unverifiable/hallucinated extracted fields."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz

from app.schemas.document_text import DocumentText
from app.schemas.extraction import ExtractedField, ExtractionResult, LineItemExtracted

_SPACE_RE = re.compile(r"\s+")
_NUM_CHARS_RE = re.compile(r"[^0-9.,-]")


def _norm(text: str) -> str:
    return _SPACE_RE.sub(" ", text).strip().lower()


def _source_corpus(doc: DocumentText) -> str:
    parts = [p.text for p in doc.pages if p.text] + [s.text for s in doc.sheets if s.text]
    return "\n".join(parts)


def _string_in_source(candidate: str, source_norm: str) -> bool:
    cand_norm = _norm(candidate)
    if not cand_norm:
        return False
    if cand_norm in source_norm:
        return True
    return bool(len(cand_norm) >= 4 and fuzz.partial_ratio(cand_norm, source_norm) >= 85.0)


def _decimal_in_source(val: Decimal, source: str) -> bool:
    # Accept US/EU formatting variants (e.g. 1234.50, 1,234.50, 1.234,50, 1234.5, 1234)
    normalized_val = val.normalize()
    forms: set[str] = {
        f"{val:.2f}",
        f"{val:,.2f}",
        f"{val:.2f}".replace(".", ","),
        f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
        str(val),
        str(normalized_val),
    }
    if val == val.to_integral_value():
        forms.add(str(int(val)))
        forms.add(f"{int(val):,}")

    source_compact = _SPACE_RE.sub("", source)
    return any(form in source or form in source_compact for form in forms)


def _date_in_source(val: date, source: str) -> bool:
    candidates = {
        val.strftime("%Y-%m-%d"),
        val.strftime("%Y/%m/%d"),
        val.strftime("%d.%m.%Y"),
        val.strftime("%d/%m/%Y"),
        val.strftime("%m/%d/%Y"),
        val.strftime("%d-%m-%Y"),
        val.strftime("%b %d, %Y"),
        val.strftime("%B %d, %Y"),
        val.strftime("%d %b %Y"),
        val.strftime("%d %B %Y"),
        # Without leading zeros on day/month
        f"{val.day}.{val.month}.{val.year}",
        f"{val.day}/{val.month}/{val.year}",
        f"{val.month}/{val.day}/{val.year}",
    }
    source_lower = _norm(source)
    return any(c.lower() in source_lower for c in candidates)


def _verify_scalar(
    field_name: str,
    field_obj: ExtractedField[Any],
    source_raw: str,
    source_norm: str,
    warnings: list[str],
) -> ExtractedField[Any]:
    val = field_obj.value
    if val is None:
        return field_obj

    verified = False
    if isinstance(val, Decimal):
        verified = _decimal_in_source(val, source_raw)
    elif isinstance(val, date):
        verified = _date_in_source(val, source_raw)
    else:
        verified = _string_in_source(str(val), source_norm)

    if not verified and field_obj.evidence and not isinstance(val, (Decimal, date)):
        verified = _string_in_source(field_obj.evidence, source_norm)

    if not verified:
        warnings.append(f"unverified_hallucination:{field_name}")
        return ExtractedField(value=None, confidence=0.0, evidence=None, page=None)

    return field_obj


def verify_evidence(doc: DocumentText, result: ExtractionResult) -> ExtractionResult:
    """Null any extracted scalar or line item that cannot be traced to source text."""
    source_raw = _source_corpus(doc)
    source_norm = _norm(source_raw)
    warnings = list(result.warnings)

    result.invoice_number = _verify_scalar(
        "invoice_number", result.invoice_number, source_raw, source_norm, warnings
    )
    result.invoice_date = _verify_scalar(
        "invoice_date", result.invoice_date, source_raw, source_norm, warnings
    )
    result.supplier_name = _verify_scalar(
        "supplier_name", result.supplier_name, source_raw, source_norm, warnings
    )
    result.customer_name = _verify_scalar(
        "customer_name", result.customer_name, source_raw, source_norm, warnings
    )
    result.subtotal = _verify_scalar("subtotal", result.subtotal, source_raw, source_norm, warnings)
    result.tax = _verify_scalar("tax", result.tax, source_raw, source_norm, warnings)
    result.total = _verify_scalar("total", result.total, source_raw, source_norm, warnings)

    # Currency: verify code or symbol appears in source
    if result.currency.value is not None:
        code = result.currency.value
        symbol_match = (
            (code == "EUR" and "€" in source_raw)
            or (code == "GBP" and "£" in source_raw)
            or (code == "USD" and "$" in source_raw)
        )
        if not (_string_in_source(code, source_norm) or symbol_match):
            warnings.append("unverified_hallucination:currency")
            result.currency = ExtractedField[str](
                value=None, confidence=0.0, evidence=None, page=None
            )

    verified_items: list[LineItemExtracted] = []
    for item in result.line_items:
        desc_ok = bool(item.description and _string_in_source(item.description, source_norm))
        amt_ok = item.amount is not None and _decimal_in_source(item.amount, source_raw)
        if not desc_ok and not amt_ok:
            warnings.append("unverified_hallucination:line_item")
            continue
        if item.description and not desc_ok:
            item.description = None
        if item.amount is not None and not amt_ok:
            item.amount = None
        verified_items.append(item)

    result.line_items = verified_items
    result.warnings = warnings
    return result
