"""Google Gemini implementation of LLMClient using google-genai."""

from __future__ import annotations

import json
from typing import Any

from google import genai
from google.genai import types

from app.ai.llm_client import LLMClient
from app.exceptions import LLMError


class GeminiLLMClient(LLMClient):
    """Concrete LLMClient backed by Google Gemini API."""

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite") -> None:
        if not api_key:
            raise LLMError("GEMINI_API_KEY is not configured.")
        self._model = model
        self._client = genai.Client(api_key=api_key)

    @property
    def model_name(self) -> str:
        return self._model

    def extract_json(self, prompt: str, json_schema: dict[str, Any]) -> str:
        full_prompt = (
            f"{prompt}\n\nTarget JSON Schema:\n{json.dumps(json_schema, indent=2)}\n"
            "Return ONLY a valid JSON object matching this schema."
        )
        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=full_prompt,
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                ),
            )
        except Exception as exc:
            raise LLMError(f"Gemini API request failed: {exc}") from exc

        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise LLMError("Gemini API returned an empty response.")
        return text
