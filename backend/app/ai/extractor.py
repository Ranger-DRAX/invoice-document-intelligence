"""Main AI invoice extraction orchestrator."""

from __future__ import annotations

from app.ai.evidence import verify_evidence
from app.ai.llm_client import LLMClient
from app.ai.postprocess import (
    build_extraction_result,
    cross_check_with_regex,
    repair_and_parse_json,
)
from app.ai.prompts import EXTRACTION_JSON_SCHEMA, build_extraction_prompt
from app.exceptions import LLMInvalidResponseError
from app.schemas.document_text import DocumentText
from app.schemas.extraction import ExtractionResult


def extract_invoice_data(
    doc: DocumentText,
    *,
    llm_client: LLMClient,
    max_json_retries: int = 2,
) -> ExtractionResult:
    """Run LLM extraction with JSON repair retries, regex cross-check, and evidence verification."""
    prompt = build_extraction_prompt(doc)

    parsed: dict[str, object] | None = None
    last_exc: LLMInvalidResponseError | None = None

    for _attempt in range(max_json_retries + 1):
        raw_response = llm_client.extract_json(prompt, EXTRACTION_JSON_SCHEMA)
        try:
            parsed = repair_and_parse_json(raw_response)
            break
        except LLMInvalidResponseError as exc:
            last_exc = exc

    if parsed is None:
        assert last_exc is not None
        raise last_exc

    result = build_extraction_result(parsed)
    result = cross_check_with_regex(doc, result)
    result = verify_evidence(doc, result)
    return result
