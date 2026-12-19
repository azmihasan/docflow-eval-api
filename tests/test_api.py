"""Focused pytest suite covering health, extraction, PII masking, fallback, and errors."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.privacy import EMAIL_TOKEN, IBAN_TOKEN, PHONE_TOKEN
from app.schemas import ErrorResponse, ExtractResponse

client = TestClient(app)


def test_health_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /health returns readiness status and reports mock mode by default."""
    monkeypatch.delenv("USE_MOCK_LLM", raising=False)
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "docflow-eval-api"
    assert body["mock_mode"] is True


def test_extract_valid_invoice() -> None:
    """POST /extract returns validated structured fields for a German invoice."""
    payload = {
        "filename": "rechnung_demo.txt",
        "text": (
            "Absender: MusterCloud GmbH\n"
            "Rechnungsnummer: RE-2026-0041\n"
            "Rechnungsdatum: 01.03.2026\n"
            "Zahlbar bis: 15.03.2026\n"
            "Gesamtbetrag: 1.450,00 EUR\n"
        ),
        "redact_pii": True,
    }
    response = client.post("/extract", json=payload)
    assert response.status_code == 200

    parsed = ExtractResponse.model_validate(response.json())
    assert parsed.mode == "mock"
    assert parsed.used_mock_fallback is False
    assert parsed.data.document_type == "invoice"
    assert parsed.data.language == "de"
    assert parsed.data.reference_id == "RE-2026-0041"
    assert parsed.data.sender == "MusterCloud GmbH"
    assert parsed.data.issue_date == "2026-03-01"
    assert parsed.data.due_date == "2026-03-15"
    assert parsed.data.total_amount == 1450.0
    assert parsed.data.currency == "EUR"


def test_extract_masks_pii_before_extraction() -> None:
    """Email, phone, and IBAN are redacted before extraction and never leak."""
    raw_email = "finance@example-corp.example"
    raw_phone = "+49 30 0000 9876"
    raw_iban = "DE89 3704 0044 0532 0130 00"

    response = client.post(
        "/extract",
        json={
            "text": (
                "From: Example Corp\n"
                "Invoice No.: INV-2026-7777\n"
                f"Email: {raw_email}\n"
                f"Phone: {raw_phone}\n"
                f"IBAN: {raw_iban}\n"
                "Total Due: EUR 500.00\n"
            ),
            "redact_pii": True,
        },
    )
    assert response.status_code == 200
    body_text = response.text
    assert raw_email not in body_text
    assert raw_phone not in body_text
    assert raw_iban not in body_text

    parsed = ExtractResponse.model_validate(response.json())
    assert EMAIL_TOKEN in parsed.redacted_text
    assert PHONE_TOKEN in parsed.redacted_text
    assert IBAN_TOKEN in parsed.redacted_text
    assert parsed.redaction.applied is True
    assert parsed.redaction.redaction_count == 3
    assert parsed.redaction.email_count == 1
    assert parsed.redaction.phone_count == 1
    assert parsed.redaction.iban_count == 1


def test_mock_fallback_when_llm_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabling USE_MOCK_LLM without credentials falls back cleanly to mock mode."""
    monkeypatch.setenv("USE_MOCK_LLM", "false")
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    response = client.post(
        "/extract",
        json={
            "text": (
                "From: Harbor Data Systems\n"
                "Scheduled Maintenance Notice\n"
                "Reference: NTF-2026-019\n"
                "Date: 2026-06-01\n"
            )
        },
    )
    assert response.status_code == 200

    parsed = ExtractResponse.model_validate(response.json())
    assert parsed.mode == "mock"
    assert parsed.used_mock_fallback is True
    assert parsed.data.document_type == "notice"


def test_validation_error_returns_friendly_response() -> None:
    """Invalid input produces a clear, non-technical 422 ErrorResponse payload."""
    response = client.post("/extract", json={"text": "short"})
    assert response.status_code == 422

    error_body = ErrorResponse.model_validate(response.json())
    assert error_body.error == "Invalid document request"
    assert "check" in error_body.message.lower()
    assert len(error_body.details) == 1
    assert "text" in error_body.details[0]
