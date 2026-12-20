"""Unit tests for AI extraction, evidence verification, and regex cross-check."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from app.ai.extractor import extract_invoice_data
from app.ai.llm_client import FakeLLMClient
from app.schemas.document_text import DocumentText, PageText


def _sample_doc() -> DocumentText:
    return DocumentText(
        source_type="pdf_mixed",
        pages=[
            PageText(
                page_no=1,
                method="text_layer",
                text=(
                    "INVOICE\n"
                    "Invoice Number: INV-2026-441\n"
                    "Invoice Date: 2026-04-02\n"
                    "Supplier: Acme Medical Supplies LLC\n"
                    "Customer: CareGuide Health Inc\n"
                    "Currency: USD\n"
                ),
            ),
            PageText(
                page_no=2,
                method="text_layer",
                text=(
                    "Line Items:\n"
                    "Surgical Gloves Box | Qty 4 | Unit Price 25.00 | Amount 100.00\n"
                    "Subtotal: 100.00\n"
                    "Tax: 10.00\n"
                    "Total: 110.00 USD\n"
                ),
            ),
        ],
    )


def test_extractor_all_fields_and_multipage_line_items() -> None:
    """Valid LLM payload extracts structured fields with Decimal values across pages."""
    payload = {
        "invoice_number": {
            "value": "INV-2026-441",
            "confidence": 0.98,
            "evidence": "Invoice Number: INV-2026-441",
            "page": 1,
        },
        "invoice_date": {
            "value": "2026-04-02",
            "confidence": 0.96,
            "evidence": "Invoice Date: 2026-04-02",
            "page": 1,
        },
        "supplier_name": {
            "value": "Acme Medical Supplies LLC",
            "confidence": 0.97,
            "evidence": "Supplier: Acme Medical Supplies LLC",
            "page": 1,
        },
        "customer_name": {
            "value": "CareGuide Health Inc",
            "confidence": 0.95,
            "evidence": "Customer: CareGuide Health Inc",
            "page": 1,
        },
        "subtotal": {
            "value": "100.00",
            "confidence": 0.95,
            "evidence": "Subtotal: 100.00",
            "page": 2,
        },
        "tax": {"value": "10.00", "confidence": 0.94, "evidence": "Tax: 10.00", "page": 2},
        "total": {
            "value": "110.00",
            "confidence": 0.99,
            "evidence": "Total: 110.00 USD",
            "page": 2,
        },
        "currency": {"value": "USD", "confidence": 0.99, "evidence": "Currency: USD", "page": 1},
        "line_items": [
            {
                "description": "Surgical Gloves Box",
                "quantity": "4",
                "unit_price": "25.00",
                "amount": "100.00",
                "confidence": 0.96,
                "evidence": "Surgical Gloves Box | Qty 4 | Unit Price 25.00 | Amount 100.00",
                "page": 2,
            }
        ],
    }
    client = FakeLLMClient(responses=[json.dumps(payload)])
    result = extract_invoice_data(_sample_doc(), llm_client=client)

    assert result.invoice_number.value == "INV-2026-441"
    assert result.invoice_date.value == date(2026, 4, 2)
    assert result.supplier_name.value == "Acme Medical Supplies LLC"
    assert result.subtotal.value == Decimal("100.00")
    assert result.tax.value == Decimal("10.00")
    assert result.total.value == Decimal("110.00")
    assert result.currency.value == "USD"
    assert len(result.line_items) == 1
    assert result.line_items[0].amount == Decimal("100.00")
    assert result.warnings == []


def test_evidence_check_nulls_hallucinated_values() -> None:
    """LLM values absent from the source text are nulled and flagged."""
    payload = {
        "invoice_number": {
            "value": "INV-FAKE-9999",
            "confidence": 0.95,
            "evidence": "INV-FAKE-9999",
            "page": 1,
        },
        "invoice_date": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "supplier_name": {
            "value": "Phantom Shell Corp",
            "confidence": 0.90,
            "evidence": "Phantom Shell Corp",
            "page": 1,
        },
        "customer_name": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "subtotal": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "tax": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "total": {"value": "9999.99", "confidence": 0.92, "evidence": "9999.99", "page": 2},
        "currency": {"value": "USD", "confidence": 0.95, "evidence": "Currency: USD", "page": 1},
        "line_items": [
            {
                "description": "Invented Item XYZ",
                "quantity": "1",
                "unit_price": "9999.99",
                "amount": "9999.99",
                "confidence": 0.9,
                "evidence": "Invented Item XYZ",
                "page": 2,
            }
        ],
    }
    doc = DocumentText(
        source_type="pdf_digital",
        pages=[PageText(page_no=1, method="text_layer", text="Receipt\nCurrency: USD\nThank you.")],
    )
    client = FakeLLMClient(responses=[json.dumps(payload)])
    result = extract_invoice_data(doc, llm_client=client)

    assert result.invoice_number.value is None
    assert result.supplier_name.value is None
    assert result.total.value is None
    assert result.currency.value == "USD"
    assert result.line_items == []
    assert any("unverified_hallucination:invoice_number" in w for w in result.warnings)
    assert any("unverified_hallucination:supplier_name" in w for w in result.warnings)
    assert any("unverified_hallucination:total" in w for w in result.warnings)


def test_missing_fields_stay_null_and_invalid_json_retries() -> None:
    """Invalid JSON first response triggers retry and succeeds on valid second response."""
    valid_minimal = {
        "invoice_number": {
            "value": "INV-2026-441",
            "confidence": 0.9,
            "evidence": "INV-2026-441",
            "page": 1,
        },
        "invoice_date": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "supplier_name": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "customer_name": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "subtotal": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "tax": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "total": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "currency": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "line_items": [],
    }
    client = FakeLLMClient(responses=["not valid json at all", json.dumps(valid_minimal)])
    doc = DocumentText(
        source_type="pdf_digital",
        pages=[PageText(page_no=1, method="text_layer", text="Invoice Number: INV-2026-441")],
    )
    result = extract_invoice_data(doc, llm_client=client)
    assert client.calls == 2
    assert result.invoice_number.value == "INV-2026-441"
    assert result.total.value is None


def test_regex_crosscheck_recovers_missing_invoice_number_and_date() -> None:
    """Regex cross-check fills invoice_number/invoice_date when LLM omits them."""
    all_null = {
        "invoice_number": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "invoice_date": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "supplier_name": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "customer_name": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "subtotal": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "tax": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "total": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "currency": {"value": None, "confidence": 0.0, "evidence": None, "page": None},
        "line_items": [],
    }
    doc = DocumentText(
        source_type="pdf_digital",
        pages=[
            PageText(
                page_no=1,
                method="text_layer",
                text="Invoice No: REG-8821\nInvoice Date: 15.05.2026\n",
            )
        ],
    )
    client = FakeLLMClient(responses=[json.dumps(all_null)])
    result = extract_invoice_data(doc, llm_client=client)
    assert result.invoice_number.value == "REG-8821"
    assert result.invoice_date.value == date(2026, 5, 15)
