"""Pydantic v2 schemas for document extraction requests, responses, and errors."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DocumentType = Literal["invoice", "notice", "request", "other"]
DocumentLanguage = Literal["de", "en", "unknown"]
ExtractionMode = Literal["mock", "llm"]


class ExtractRequest(BaseModel):
    """Input payload for document redaction and structured extraction."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    text: str = Field(
        ...,
        min_length=10,
        max_length=20000,
        description="Raw plain-text document content to redact and extract.",
    )
    filename: str | None = Field(
        default=None,
        max_length=255,
        description="Optional source filename for metadata context.",
    )
    redact_pii: bool = Field(
        default=True,
        description="Apply DSGVO-friendly PII redaction before extraction.",
    )

    @field_validator("text")
    @classmethod
    def validate_non_blank_text(cls, value: str) -> str:
        """Ensure input text contains meaningful characters."""
        if not value or len(value.strip()) < 10:
            msg = "Document text must contain at least 10 non-whitespace characters."
            raise ValueError(msg)
        return value


class ExtractedDocument(BaseModel):
    """Structured fields extracted from a redacted document."""

    model_config = ConfigDict(extra="forbid")

    document_type: DocumentType = Field(
        ...,
        description="Detected document category.",
    )
    language: DocumentLanguage = Field(
        ...,
        description="Detected primary document language (ISO 639-1).",
    )
    reference_id: str | None = Field(
        default=None,
        description="Invoice, notice, ticket, or request reference number.",
    )
    sender: str | None = Field(
        default=None,
        description="Issuing organization or sender name.",
    )
    issue_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Issue date normalized to YYYY-MM-DD when available.",
    )
    due_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Due or deadline date normalized to YYYY-MM-DD when available.",
    )
    total_amount: float | None = Field(
        default=None,
        ge=0,
        description="Total monetary amount when present in the document.",
    )
    currency: str | None = Field(
        default=None,
        pattern=r"^[A-Z]{3}$",
        description="ISO 4217 currency code (e.g., EUR, USD, GBP).",
    )
    summary: str = Field(
        ...,
        min_length=1,
        max_length=300,
        description="Concise one-sentence summary generated from redacted text.",
    )


class RedactionMetadata(BaseModel):
    """Summary of PII redaction performed prior to extraction."""

    model_config = ConfigDict(extra="forbid")

    applied: bool = Field(..., description="Whether PII redaction ran on the input.")
    redaction_count: int = Field(
        ...,
        ge=0,
        description="Total number of sensitive items replaced.",
    )
    email_count: int = Field(default=0, ge=0)
    phone_count: int = Field(default=0, ge=0)
    iban_count: int = Field(default=0, ge=0)


class ExtractResponse(BaseModel):
    """Response returned by POST /extract."""

    model_config = ConfigDict(extra="forbid")

    data: ExtractedDocument
    redacted_text: str = Field(
        ...,
        description="Document text after PII redaction (passed to the extractor).",
    )
    redaction: RedactionMetadata
    mode: ExtractionMode = Field(
        ...,
        description="Extraction engine used ('mock' or 'llm').",
    )
    used_mock_fallback: bool = Field(
        default=False,
        description="True when live LLM mode fell back to the local mock extractor.",
    )
    latency_ms: float = Field(
        ...,
        ge=0,
        description="End-to-end processing time in milliseconds.",
    )


class HealthResponse(BaseModel):
    """Response returned by GET /health."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    service: str = "docflow-eval-api"
    version: str
    mock_mode: bool


class ErrorResponse(BaseModel):
    """User-friendly, non-technical error payload."""

    model_config = ConfigDict(extra="forbid")

    error: str = Field(..., description="Short error heading.")
    message: str = Field(..., description="Plain-language explanation of the issue.")
    details: list[str] = Field(
        default_factory=list,
        description="Helpful hints describing what to check or correct.",
    )
