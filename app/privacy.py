"""DSGVO-friendly regex-based PII redaction applied before document extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass

EMAIL_TOKEN = "[REDACTED_EMAIL]"
PHONE_TOKEN = "[REDACTED_PHONE]"
IBAN_TOKEN = "[REDACTED_IBAN]"

# Match potential IBANs first so digits inside IBANs are not caught by the phone regex.
_IBAN_PATTERN = re.compile(
    r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,4})?\b"
)
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9+])"
    r"(?:(?:\+|00)\d{1,3}[\s./-]?)?"
    r"(?:\(\d{1,5}\)|\d{1,5})"
    r"(?:[\s./-]?(?:\(\d{1,4}\)|\d{2,6})){1,4}"
    r"(?![A-Za-z0-9])"
)
_DATE_SHAPE_PATTERN = re.compile(
    r"^(?:\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{2,4})$"
)
_NON_DIGIT_PATTERN = re.compile(r"\D")
_SEPARATOR_PATTERN = re.compile(r"[\s/()-]")


@dataclass(frozen=True)
class RedactionResult:
    """Result of running PII redaction on raw document text."""

    redacted_text: str
    redaction_count: int
    counts_by_type: dict[str, int]


def _is_valid_iban_candidate(candidate: str) -> bool:
    """Validate structural IBAN properties to avoid redacting arbitrary IDs."""
    compact = re.sub(r"[ -]", "", candidate)
    if not (15 <= len(compact) <= 34):
        return False
    digit_count = sum(char.isdigit() for char in compact)
    return digit_count >= 10


def _is_valid_phone_candidate(candidate: str) -> bool:
    """Filter out dates, short postal codes, and bare decimals from phone matches."""
    stripped = candidate.strip()
    if _DATE_SHAPE_PATTERN.match(stripped):
        return False
    if "," in stripped:
        return False

    digits = _NON_DIGIT_PATTERN.sub("", stripped)
    if not (7 <= len(digits) <= 15):
        return False

    has_intl_prefix = stripped.startswith("+") or stripped.startswith("00")
    has_separator = bool(_SEPARATOR_PATTERN.search(stripped))
    if has_intl_prefix:
        return len(digits) >= 8
    if stripped.startswith("0"):
        return has_separator or len(digits) >= 9
    # Require explicit grouping separators for domestic numbers without leading 0/+
    return has_separator and len(digits) >= 9 and "." not in stripped


def redact_pii(text: str) -> RedactionResult:
    """Mask IBANs, email addresses, and phone numbers in text.

    Args:
        text: Raw input document text.

    Returns:
        RedactionResult containing the masked text, total redaction count,
        and per-category counts.
    """
    counts: dict[str, int] = {"iban": 0, "email": 0, "phone": 0}

    def _replace_iban(match: re.Match[str]) -> str:
        raw = match.group(0)
        if not _is_valid_iban_candidate(raw):
            return raw
        counts["iban"] += 1
        return IBAN_TOKEN

    def _replace_email(_match: re.Match[str]) -> str:
        counts["email"] += 1
        return EMAIL_TOKEN

    def _replace_phone(match: re.Match[str]) -> str:
        raw = match.group(0)
        if not _is_valid_phone_candidate(raw):
            return raw
        counts["phone"] += 1
        return PHONE_TOKEN

    redacted = _IBAN_PATTERN.sub(_replace_iban, text)
    redacted = _EMAIL_PATTERN.sub(_replace_email, redacted)
    redacted = _PHONE_PATTERN.sub(_replace_phone, redacted)

    total = counts["iban"] + counts["email"] + counts["phone"]
    return RedactionResult(
        redacted_text=redacted,
        redaction_count=total,
        counts_by_type=counts,
    )
