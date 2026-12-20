"""Typed domain exceptions for document processing, AI extraction, and API layers."""


class AppError(Exception):
    """Base error with machine-readable code and permanent vs transient flag."""

    code: str = "app_error"
    transient: bool = False

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class PermanentProcessingError(AppError):
    """Non-retryable processing failure."""

    transient = False


class TransientProcessingError(AppError):
    """Retryable processing failure (e.g. temporary network/rate-limit)."""

    transient = True


class CorruptFileError(PermanentProcessingError):
    """Uploaded file is empty, truncated, encrypted, or unreadable."""

    code = "corrupt_file"


class UnsupportedFormat(PermanentProcessingError):
    """File format is not supported by any extraction pipeline."""

    code = "unsupported_format"


class OcrFailed(PermanentProcessingError):
    """OCR engine failed to execute or produce valid output."""

    code = "ocr_failed"


class LLMError(TransientProcessingError):
    """LLM API error (timeout, rate limit, transport failure, or unrecoverable JSON)."""

    code = "llm_error"


class LLMInvalidResponseError(PermanentProcessingError):
    """LLM returned malformed output even after repair attempts."""

    code = "llm_invalid_response"


class DocumentNotFoundError(AppError):
    """Requested document does not exist."""

    code = "document_not_found"


class InvalidStateTransitionError(AppError):
    """Operation is not allowed in the document's current state."""

    code = "invalid_state_transition"
