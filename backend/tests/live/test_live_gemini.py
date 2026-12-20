"""Live Gemini LLM extraction tests (skipped unless GEMINI_API_KEY is configured)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from app.ai.extractor import extract_invoice_data
from app.ai.gemini_client import GeminiLLMClient
from app.config import get_settings
from app.extraction.router import extract_document


@pytest.mark.live
def test_live_gemini_extracts_sample_invoice_fixture() -> None:
    """Verify real Gemini API call extracts fields cleanly from sample_invoice.pdf."""
    settings = get_settings()
    if not settings.gemini_api_key:
        pytest.skip("no API key")

    fixture = Path(__file__).resolve().parent.parent / "fixtures" / "sample_invoice.pdf"
    doc = extract_document(fixture, settings=settings)
    client = GeminiLLMClient(api_key=settings.gemini_api_key, model=settings.gemini_model)
    result = extract_invoice_data(doc, llm_client=client)

    assert result.invoice_number.value == "INV-2026-0001"
    assert result.total.value == Decimal("550.00")
    assert result.currency.value == "USD"
