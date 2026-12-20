"""ExtractionResult contract produced by AI extraction and post-processing."""

from datetime import date
from decimal import Decimal
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class ExtractedField(BaseModel, Generic[T]):
    """Single extracted invoice attribute with confidence and source evidence."""

    value: T | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence: str | None = None
    page: int | None = Field(default=None, ge=1)


class LineItemExtracted(BaseModel):
    """Single extracted invoice line item."""

    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence: str | None = None
    page: int | None = Field(default=None, ge=1)


class ExtractionResult(BaseModel):
    """Structured invoice extraction output conforming to AGENTS.md Section 5."""

    invoice_number: ExtractedField[str] = Field(default_factory=lambda: ExtractedField[str]())
    invoice_date: ExtractedField[date] = Field(default_factory=lambda: ExtractedField[date]())
    supplier_name: ExtractedField[str] = Field(default_factory=lambda: ExtractedField[str]())
    customer_name: ExtractedField[str] = Field(default_factory=lambda: ExtractedField[str]())
    subtotal: ExtractedField[Decimal] = Field(default_factory=lambda: ExtractedField[Decimal]())
    tax: ExtractedField[Decimal] = Field(default_factory=lambda: ExtractedField[Decimal]())
    total: ExtractedField[Decimal] = Field(default_factory=lambda: ExtractedField[Decimal]())
    currency: ExtractedField[str] = Field(default_factory=lambda: ExtractedField[str]())
    line_items: list[LineItemExtracted] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
