"""Provider-agnostic LLMClient interface and deterministic FakeLLMClient for tests."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class LLMClient(ABC):
    """Abstract interface for structured invoice extraction LLM providers."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Identifier of the backing model."""

    @abstractmethod
    def extract_json(self, prompt: str, json_schema: dict[str, Any]) -> str:
        """Send extraction prompt and return raw JSON text response."""


class FakeLLMClient(LLMClient):
    """Deterministic fake LLM client for unit, integration, and failure tests."""

    def __init__(
        self,
        responses: list[str] | None = None,
        *,
        error: Exception | None = None,
        model: str = "fake-llm-v1",
    ) -> None:
        self._responses = list(responses or [])
        self._error = error
        self._model = model
        self.calls = 0
        self.prompts: list[str] = []

    @property
    def model_name(self) -> str:
        return self._model

    def extract_json(self, prompt: str, json_schema: dict[str, Any]) -> str:
        self.calls += 1
        self.prompts.append(prompt)
        if self._error is not None:
            raise self._error
        if not self._responses:
            return "{}"
        idx = min(self.calls - 1, len(self._responses) - 1)
        return self._responses[idx]
