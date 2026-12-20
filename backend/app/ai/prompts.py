"""Prompt templates and JSON schema for null-first invoice extraction."""

from __future__ import annotations

from typing import Any

from app.schemas.document_text import DocumentText

_FIELD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "value": {"type": ["string", "number", "null"]},
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "evidence": {"type": ["string", "null"]},
        "page": {"type": ["integer", "null"]},
    },
    "required": ["value", "confidence", "evidence", "page"],
}

EXTRACTION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "invoice_number": _FIELD_SCHEMA,
        "invoice_date": _FIELD_SCHEMA,
        "supplier_name": _FIELD_SCHEMA,
        "customer_name": _FIELD_SCHEMA,
        "subtotal": _FIELD_SCHEMA,
        "tax": _FIELD_SCHEMA,
        "total": _FIELD_SCHEMA,
        "currency": _FIELD_SCHEMA,
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": ["string", "null"]},
                    "quantity": {"type": ["string", "number", "null"]},
                    "unit_price": {"type": ["string", "number", "null"]},
                    "amount": {"type": ["string", "number", "null"]},
                    "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "evidence": {"type": ["string", "null"]},
                    "page": {"type": ["integer", "null"]},
                },
                "required": [
                    "description",
                    "quantity",
                    "unit_price",
                    "amount",
                    "confidence",
                    "evidence",
                    "page",
                ],
            },
        },
    },
    "required": [
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
        "line_items",
    ],
}

SYSTEM_INSTRUCTIONS = """You are a strict financial document information extraction engine.
Extract invoice metadata and line items from the provided document text.

CRITICAL RULES:
1. NEVER invent, guess, infer, or calculate missing values.
   - If subtotal, tax, total, date, currency, or any field is NOT explicitly written, set:
     {"value": null, "confidence": 0.0, "evidence": null, "page": null}.
2. For every non-null field, provide:
   - "value": exact extracted value (ISO YYYY-MM-DD for dates, 3-letter ISO 4217 code
     for currency if explicit, numeric string without currency symbol for amounts).
   - "confidence": float between 0.0 and 1.0.
   - "evidence": exact verbatim substring copied from the source text supporting this value.
   - "page": 1-based page number (or 1 for spreadsheets).
3. Do NOT compute subtotal + tax = total if one is missing. Only extract explicit values.
4. Preserve all line items across all pages/sheets with verbatim evidence."""


def build_extraction_prompt(doc: DocumentText) -> str:
    """Build complete extraction prompt containing instructions and document text."""
    body = doc.combined_text()
    return (
        f"{SYSTEM_INSTRUCTIONS}\n\n"
        f"Document source_type: {doc.source_type}\n"
        f"--- BEGIN DOCUMENT TEXT ---\n{body}\n--- END DOCUMENT TEXT ---"
    )
