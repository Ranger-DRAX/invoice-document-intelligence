"""ValidationIssue contract produced by the validation engine."""

from typing import Literal

from pydantic import BaseModel


class ValidationIssue(BaseModel):
    """Single validation rule violation or warning."""

    code: str
    field: str
    severity: Literal["error", "warning"]
    message: str
