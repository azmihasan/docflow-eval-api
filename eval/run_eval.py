"""Lightweight automated evaluation script for docflow-eval-api."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pydantic import ValidationError  # noqa: E402

from app.extractor import ExtractionService  # noqa: E402
from app.schemas import ExtractRequest, ExtractResponse  # noqa: E402

SAMPLE_DOCS_PATH = PROJECT_ROOT / "data" / "sample_docs.json"


@dataclass(frozen=True)
class DocumentEvalResult:
    """Evaluation outcome for a single synthetic document."""

    doc_id: str
    document_type: str
    language: str
    schema_passed: bool
    matched_fields: int
    total_fields: int
    expected_pii_total: int
    redacted_pii_matched: int
    false_positive_pii: int
    latency_ms: float


def _values_match(expected: Any, actual: Any) -> bool:
    if isinstance(expected, float) and isinstance(actual, int | float):
        return abs(expected - float(actual)) < 1e-6
    return bool(expected == actual)


def evaluate_dataset(dataset_path: Path = SAMPLE_DOCS_PATH) -> tuple[list[DocumentEvalResult], int]:
    """Run ExtractionService across all sample documents and collect metrics."""
    samples: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    service = ExtractionService()
    results: list[DocumentEvalResult] = []
    schema_failures = 0

    for sample in samples:
        doc_id = str(sample["id"])
        expected: dict[str, Any] = sample["expected"]
        expected_pii: dict[str, int] = sample["expected_pii"]

        request = ExtractRequest(
            text=str(sample["text"]),
            filename=str(sample.get("filename", f"{doc_id}.txt")),
            redact_pii=True,
        )
        raw_response = service.extract_document(request)

        try:
            response = ExtractResponse.model_validate(raw_response.model_dump())
            schema_passed = True
        except ValidationError:
            schema_failures += 1
            results.append(
                DocumentEvalResult(
                    doc_id=doc_id,
                    document_type="invalid",
                    language="unknown",
                    schema_passed=False,
                    matched_fields=0,
                    total_fields=len(expected),
                    expected_pii_total=sum(expected_pii.values()),
                    redacted_pii_matched=0,
                    false_positive_pii=0,
                    latency_ms=0.0,
                )
            )
            continue

        extracted_dict = response.data.model_dump()
        matched_fields = sum(
            1
            for field, exp_val in expected.items()
            if _values_match(exp_val, extracted_dict.get(field))
        )

        actual_pii = {
            "email": response.redaction.email_count,
            "phone": response.redaction.phone_count,
            "iban": response.redaction.iban_count,
        }
        expected_pii_total = sum(expected_pii.values())
        redacted_matched = sum(min(expected_pii[k], actual_pii[k]) for k in expected_pii)
        false_positives = sum(max(0, actual_pii[k] - expected_pii[k]) for k in expected_pii)

        results.append(
            DocumentEvalResult(
                doc_id=doc_id,
                document_type=response.data.document_type,
                language=response.data.language,
                schema_passed=schema_passed,
                matched_fields=matched_fields,
                total_fields=len(expected),
                expected_pii_total=expected_pii_total,
                redacted_pii_matched=redacted_matched,
                false_positive_pii=false_positives,
                latency_ms=response.latency_ms,
            )
        )

    return results, schema_failures


def format_markdown_report(results: list[DocumentEvalResult]) -> str:
    """Render evaluation metrics and per-document results as Markdown tables."""
    total_docs = len(results)
    schema_passed = sum(1 for item in results if item.schema_passed)
    matched_fields = sum(item.matched_fields for item in results)
    total_fields = sum(item.total_fields for item in results)
    redacted_matched = sum(item.redacted_pii_matched for item in results)
    expected_pii_total = sum(item.expected_pii_total for item in results)
    false_positives = sum(item.false_positive_pii for item in results)
    avg_latency = sum(item.latency_ms for item in results) / total_docs if total_docs else 0.0

    schema_rate = (schema_passed / total_docs * 100) if total_docs else 0.0
    field_accuracy = (matched_fields / total_fields * 100) if total_fields else 0.0
    pii_rate = (redacted_matched / expected_pii_total * 100) if expected_pii_total else 100.0

    lines = [
        "### Evaluation Summary",
        "",
        "| Metric | Result | Detail |",
        "| :--- | ---: | :--- |",
        f"| Documents evaluated | {total_docs} | Synthetic DE/EN corpus |",
        f"| Schema pass rate | {schema_rate:.1f}% | {schema_passed}/{total_docs} valid |",
        (
            f"| Field accuracy | {field_accuracy:.1f}% | "
            f"{matched_fields}/{total_fields} exact matches |"
        ),
        (
            f"| PII redaction rate | {pii_rate:.1f}% | "
            f"{redacted_matched}/{expected_pii_total} masked ({false_positives} false positives) |"
        ),
        f"| Avg latency | {avg_latency:.3f} ms | In-process mock mode |",
        "",
        "### Per-Document Breakdown",
        "",
        "| ID | Type | Lang | Schema | Fields | PII Redacted | Latency (ms) |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | ---: |",
    ]

    for item in results:
        schema_label = "PASS" if item.schema_passed else "FAIL"
        pii_label = (
            f"{item.redacted_pii_matched}/{item.expected_pii_total}"
            if item.expected_pii_total > 0
            else f"0/0 (fp:{item.false_positive_pii})"
        )
        lines.append(
            f"| {item.doc_id} | {item.document_type} | {item.language} | {schema_label} | "
            f"{item.matched_fields}/{item.total_fields} | {pii_label} | {item.latency_ms:.3f} |"
        )

    return "\n".join(lines)


def main() -> int:
    """CLI entrypoint for running evaluation."""
    results, schema_failures = evaluate_dataset()
    print(format_markdown_report(results))
    return 1 if schema_failures > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
