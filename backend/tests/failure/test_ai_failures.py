"""Failure tests for LLM timeout/API error and exhausted invalid JSON retries."""

from __future__ import annotations

import pytest

from app.ai.extractor import extract_invoice_data
from app.ai.llm_client import FakeLLMClient
from app.exceptions import LLMError, LLMInvalidResponseError
from app.schemas.document_text import DocumentText, PageText


def test_llm_timeout_raises_transient_llm_error() -> None:
    """Timeout or provider failure raises LLMError without swallowing."""
    doc = DocumentText(
        source_type="pdf_digital",
        pages=[PageText(page_no=1, method="text_layer", text="Invoice #1")],
    )
    client = FakeLLMClient(error=LLMError("Request timed out after 30s"))
    with pytest.raises(LLMError, match="timed out"):
        extract_invoice_data(doc, llm_client=client)


def test_llm_invalid_json_exhausts_retries() -> None:
    """Persistent malformed JSON raises LLMInvalidResponseError after retries."""
    doc = DocumentText(
        source_type="pdf_digital",
        pages=[PageText(page_no=1, method="text_layer", text="Invoice #1")],
    )
    client = FakeLLMClient(responses=["{bad json", "still bad", "nope"])
    with pytest.raises(LLMInvalidResponseError):
        extract_invoice_data(doc, llm_client=client, max_json_retries=2)
    assert client.calls == 3
