"""Document extraction service with mock mode and a clean LLM interface."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Protocol

from app.privacy import redact_pii
from app.schemas import (
    DocumentLanguage,
    DocumentType,
    ExtractedDocument,
    ExtractionMode,
    ExtractRequest,
    ExtractResponse,
    RedactionMetadata,
)

logger = logging.getLogger(__name__)

_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})

_DE_KEYWORDS = (
    "rechnung",
    "rechnungsnummer",
    "gesamtbetrag",
    "zahlbar",
    "fällig",
    "bescheid",
    "aktenzeichen",
    "antrag",
    "anfrage",
    "absender",
    "sehr geehrte",
    "mit freundlichen",
    "datum",
    "frist",
)
_EN_KEYWORDS = (
    "invoice",
    "amount due",
    "total",
    "due date",
    "notice",
    "reference",
    "request",
    "ticket",
    "sender",
    "from:",
    "dear",
    "regards",
    "date",
    "deadline",
)

_TYPE_KEYWORDS: dict[DocumentType, tuple[str, ...]] = {
    "invoice": (
        "rechnungsnummer",
        "rechnung",
        "invoice",
        "amount due",
        "zahlbar bis",
        "gesamtbetrag",
    ),
    "notice": (
        "bescheid",
        "mitteilung",
        "notice",
        "notification",
        "bekanntmachung",
        "maintenance",
        "wartung",
    ),
    "request": (
        "antrag",
        "anfrage",
        "request",
        "inquiry",
        "support ticket",
        "ticket id",
        "antragsnummer",
    ),
}

_REFERENCE_PATTERNS = (
    re.compile(
        r"(?:rechnungsnummer|rechnung\s*nr\.?|invoice\s*(?:no\.?|number|#)|"
        r"aktenzeichen|antragsnummer|reference(?:\s*(?:id|no\.?|number))?|"
        r"ref\.?|ticket(?:\s*(?:id|no\.?|#))?)\s*[:#]?\s*"
        r"([A-Z]{2,6}[-/]\d{4}[-/]\d{2,6}|(?=[A-Z0-9-/]*\d)[A-Z0-9][A-Z0-9-/]{4,24})",
        re.IGNORECASE,
    ),
)

_SENDER_PATTERN = re.compile(
    r"^(?:von|absender|aussteller|from|sender|issuer)\s*:\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)

_ISO_DATE_RE = r"(\d{4}-\d{2}-\d{2})"
_DE_DATE_RE = r"(\d{2})\.(\d{2})\.(\d{4})"
_DATE_TOKEN_RE = rf"(?:{_ISO_DATE_RE}|{_DE_DATE_RE})"

_ISSUE_DATE_PATTERN = re.compile(
    r"(?:rechnungsdatum|ausstellungsdatum|issue\s*date|invoice\s*date|\bdatum\b|(?<!due\s)\bdate\b)"
    rf"\s*[:#]?\s*{_DATE_TOKEN_RE}",
    re.IGNORECASE,
)
_DUE_DATE_PATTERN = re.compile(
    r"(?:zahlbar\s*bis|fällig(?:keitsdatum)?(?:\s*am)?|frist(?:\s*bis)?|"
    r"due\s*date|payment\s*due|deadline|respond\s*by)"
    rf"\s*[:#]?\s*{_DATE_TOKEN_RE}",
    re.IGNORECASE,
)

_CURRENCY_MAP: dict[str, str] = {
    "€": "EUR",
    "EUR": "EUR",
    "$": "USD",
    "USD": "USD",
    "£": "GBP",
    "GBP": "GBP",
    "CHF": "CHF",
}

_AMOUNT_PATTERNS = (
    re.compile(
        r"(?:gesamtbetrag|rechnungsbetrag|total\s*(?:amount|due)?|amount\s*due|"
        r"summe|fee|gebühr|betrag)\s*[:=]?\s*"
        r"(?:(EUR|USD|GBP|CHF|€|\$|£)\s*)?"
        r"(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|\d+(?:[.,]\d{2})?)"
        r"(?:\s*(EUR|USD|GBP|CHF|€|\$|£))?",
        re.IGNORECASE,
    ),
)


class DocumentExtractor(Protocol):
    """Interface for interchangeable document extraction backends."""

    mode: ExtractionMode

    def extract(self, redacted_text: str, filename: str | None = None) -> ExtractedDocument:
        """Extract structured fields from already-redacted document text."""


class UnconfiguredLLMExtractor:
    """Placeholder backend illustrating where a real LLM provider plugs in."""

    mode: ExtractionMode = "llm"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key or os.getenv("LLM_API_KEY")
        self.model = model or os.getenv("LLM_MODEL", "gpt-4o-mini")

    def extract(self, redacted_text: str, filename: str | None = None) -> ExtractedDocument:
        """Raise until a live LLM client is wired in with credentials."""
        _ = (redacted_text, filename)
        if not self.api_key:
            msg = "LLM_API_KEY is not configured; live LLM extraction is unavailable."
            raise RuntimeError(msg)
        msg = (
            f"Live LLM client for model '{self.model}' is not implemented in this "
            "minimal portfolio build. Implement API call here using redacted_text only."
        )
        raise NotImplementedError(msg)


class MockRuleBasedExtractor:
    """Deterministic local extractor requiring no API key or network access."""

    mode: ExtractionMode = "mock"

    def extract(self, redacted_text: str, filename: str | None = None) -> ExtractedDocument:
        """Parse redacted German/English text into an ExtractedDocument."""
        language = _detect_language(redacted_text)
        document_type = _detect_document_type(redacted_text)
        reference_id = _extract_reference_id(redacted_text)
        sender = _extract_sender(redacted_text)
        issue_date = _extract_date(_ISSUE_DATE_PATTERN, redacted_text)
        due_date = _extract_date(_DUE_DATE_PATTERN, redacted_text)
        total_amount, currency = _extract_amount_and_currency(redacted_text)
        summary = _build_summary(
            document_type=document_type,
            sender=sender,
            reference_id=reference_id,
            total_amount=total_amount,
            currency=currency,
            filename=filename,
        )

        return ExtractedDocument(
            document_type=document_type,
            language=language,
            reference_id=reference_id,
            sender=sender,
            issue_date=issue_date,
            due_date=due_date,
            total_amount=total_amount,
            currency=currency,
            summary=summary,
        )


def is_mock_mode_enabled() -> bool:
    """Read USE_MOCK_LLM from environment; defaults to True."""
    raw = os.getenv("USE_MOCK_LLM", "true").strip().lower()
    return raw in _TRUTHY_VALUES


class ExtractionService:
    """Coordinates pre-extraction PII redaction and structured extraction."""

    def __init__(
        self,
        extractor: DocumentExtractor | None = None,
        use_mock_llm: bool | None = None,
        allow_mock_fallback: bool = True,
    ) -> None:
        self._explicit_extractor = extractor
        self._use_mock_llm = use_mock_llm
        self._allow_mock_fallback = allow_mock_fallback
        self._mock_extractor = MockRuleBasedExtractor()

    @property
    def mock_mode(self) -> bool:
        """Return True when the service is configured to run in mock mode."""
        if self._explicit_extractor is not None:
            return self._explicit_extractor.mode == "mock"
        if self._use_mock_llm is not None:
            return self._use_mock_llm
        return is_mock_mode_enabled()

    def extract_document(self, request: ExtractRequest) -> ExtractResponse:
        """Redact PII first, then extract structured JSON from the masked text."""
        start = time.perf_counter()

        if request.redact_pii:
            redaction_result = redact_pii(request.text)
            redacted_text = redaction_result.redacted_text
            redaction_meta = RedactionMetadata(
                applied=True,
                redaction_count=redaction_result.redaction_count,
                email_count=redaction_result.counts_by_type["email"],
                phone_count=redaction_result.counts_by_type["phone"],
                iban_count=redaction_result.counts_by_type["iban"],
            )
        else:
            redacted_text = request.text
            redaction_meta = RedactionMetadata(
                applied=False,
                redaction_count=0,
                email_count=0,
                phone_count=0,
                iban_count=0,
            )

        extracted, mode, used_fallback = self._run_extractor(
            redacted_text=redacted_text,
            filename=request.filename,
        )

        latency_ms = round((time.perf_counter() - start) * 1000, 3)
        return ExtractResponse(
            data=extracted,
            redacted_text=redacted_text,
            redaction=redaction_meta,
            mode=mode,
            used_mock_fallback=used_fallback,
            latency_ms=latency_ms,
        )

    def _run_extractor(
        self,
        redacted_text: str,
        filename: str | None,
    ) -> tuple[ExtractedDocument, ExtractionMode, bool]:
        if self._explicit_extractor is not None:
            try:
                result = self._explicit_extractor.extract(redacted_text, filename)
                return result, self._explicit_extractor.mode, False
            except (RuntimeError, NotImplementedError) as exc:
                if not self._allow_mock_fallback:
                    raise
                logger.warning("Extractor failed (%s); falling back to mock mode.", exc)
                return self._mock_extractor.extract(redacted_text, filename), "mock", True

        if self.mock_mode:
            return self._mock_extractor.extract(redacted_text, filename), "mock", False

        llm_extractor = UnconfiguredLLMExtractor()
        try:
            return llm_extractor.extract(redacted_text, filename), llm_extractor.mode, False
        except (RuntimeError, NotImplementedError) as exc:
            if not self._allow_mock_fallback:
                raise
            logger.warning("Live LLM unavailable (%s); falling back to mock mode.", exc)
            return self._mock_extractor.extract(redacted_text, filename), "mock", True


def _detect_language(text: str) -> DocumentLanguage:
    lowered = text.lower()
    de_score = sum(1 for kw in _DE_KEYWORDS if kw in lowered)
    en_score = sum(1 for kw in _EN_KEYWORDS if kw in lowered)
    if de_score == 0 and en_score == 0:
        return "unknown"
    return "de" if de_score >= en_score else "en"


def _detect_document_type(text: str) -> DocumentType:
    lowered = text.lower()
    best_type: DocumentType = "other"
    best_score = 0
    for doc_type, keywords in _TYPE_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in lowered)
        if score > best_score:
            best_score = score
            best_type = doc_type
    return best_type


def _extract_reference_id(text: str) -> str | None:
    for pattern in _REFERENCE_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1).strip().rstrip(".,;")
    return None


def _extract_sender(text: str) -> str | None:
    match = _SENDER_PATTERN.search(text)
    if match:
        return match.group(1).strip()
    for line in text.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned[:100]
    return None


def _extract_date(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    iso_date, day, month, year = match.groups()
    if iso_date:
        return iso_date
    return f"{year}-{month}-{day}"


def _parse_localized_amount(raw_amount: str) -> float | None:
    cleaned = raw_amount.strip()
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            normalized = cleaned.replace(".", "").replace(",", ".")
        else:
            normalized = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        normalized = cleaned.replace(",", ".") if len(parts[-1]) == 2 else cleaned.replace(",", "")
    else:
        normalized = cleaned
    try:
        return round(float(normalized), 2)
    except ValueError:
        return None


def _extract_amount_and_currency(text: str) -> tuple[float | None, str | None]:
    for pattern in _AMOUNT_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        prefix_currency, raw_amount, suffix_currency = match.groups()
        currency_token = prefix_currency or suffix_currency
        if not currency_token:
            continue
        amount = _parse_localized_amount(raw_amount)
        currency = _CURRENCY_MAP.get(currency_token.upper())
        if amount is not None and currency is not None:
            return amount, currency
    return None, None


def _build_summary(
    document_type: DocumentType,
    sender: str | None,
    reference_id: str | None,
    total_amount: float | None,
    currency: str | None,
    filename: str | None,
) -> str:
    label = document_type.capitalize()
    parts = [label]
    if sender:
        parts.append(f"from {sender}")
    if reference_id:
        parts.append(f"(ref {reference_id})")
    if total_amount is not None and currency:
        parts.append(f"for {total_amount:.2f} {currency}")
    elif filename:
        parts.append(f"[{filename}]")
    summary = " ".join(parts) + "."
    return summary[:300]
