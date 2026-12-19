# docflow-eval-api

Minimal document-to-JSON extraction API built with **FastAPI**, **Pydantic v2**, DSGVO-oriented **PII redaction**, and a lightweight automated **evaluation script**—designed to run cleanly offline in mock mode with zero API costs.

## Architecture

```mermaid
flowchart LR
    A[Synthetic Document<br/>DE / EN] --> B[PII Redaction Guard<br/>Email / Phone / IBAN]
    B --> C[Extractor Service<br/>Mock Mode or LLM Interface]
    C --> D[Pydantic v2 Validation]
    D --> E[Structured JSON Response<br/>& Evaluation Metrics]
```

## Why This Repo Exists
Demonstrates a clean, privacy-aware backend pattern inspired by real workflow automation pipelines (`n8n` -> `FastAPI` -> structured JSON), keeping inputs strictly synthetic and decoupled from external paid APIs by default (`USE_MOCK_LLM=true`).

* **Schema enforcement:** Strict Pydantic v2 validation with readable error responses.
* **Privacy by design (DSGVO-oriented):** Applies *Datenminimierung* by masking sensitive patterns (`email`, `phone`, `IBAN`) *before* text enters the extraction stage.
* **Eval-driven workflow:** Repeatable benchmark script (`eval/run_eval.py`) tracking schema validity, field accuracy, PII redaction, and latency.
* **Low-code ready:** Includes an importable `n8n/workflow.json` example calling `POST /extract`.

## Automated Evaluation Results (Mock-Mode Baseline)

> **Benchmark note:** Results below come from running `python eval/run_eval.py` in **deterministic in-process mock mode** (`USE_MOCK_LLM=true`) against 10 synthetic German and English documents. This verifies pipeline correctness, schema validation, and PII masking logic—**not** live LLM accuracy or external network latency.

| Metric | Result | Detail |
| --- | ---: | --- |
| Documents evaluated | 10 | Synthetic DE/EN corpus |
| Schema pass rate | 100.0% | 10/10 valid |
| Field accuracy | 100.0% | 80/80 exact matches |
| PII redaction rate | 100.0% | 16/16 masked (0 false positives) |
| Avg latency | 0.096 ms | In-process mock mode |

<details>
<summary>Per-Document Breakdown (10 synthetic samples)</summary>

| ID | Type | Lang | Schema | Fields | PII Redacted | Latency (ms) |
| --- | --- | --- | --- | ---: | ---: | ---: |
| doc-01 | invoice | de | PASS | 8/8 | 3/3 | 0.231 |
| doc-02 | invoice | en | PASS | 8/8 | 3/3 | 0.092 |
| doc-03 | notice | de | PASS | 8/8 | 2/2 | 0.093 |
| doc-04 | notice | en | PASS | 8/8 | 0/0 (fp:0) | 0.073 |
| doc-05 | request | de | PASS | 8/8 | 2/2 | 0.080 |
| doc-06 | request | en | PASS | 8/8 | 1/1 | 0.069 |
| doc-07 | invoice | de | PASS | 8/8 | 2/2 | 0.094 |
| doc-08 | invoice | en | PASS | 8/8 | 0/0 (fp:0) | 0.074 |
| doc-09 | notice | de | PASS | 8/8 | 0/0 (fp:0) | 0.074 |
| doc-10 | request | en | PASS | 8/8 | 3/3 | 0.077 |

</details>

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run API (default: USE_MOCK_LLM=true, no API key required)
uvicorn app.main:app --reload
# Interactive Swagger UI: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

# Verify lint, tests, and evaluation
ruff check .
pytest -v
python eval/run_eval.py
```

Or run via Docker:

```bash
docker build -t docflow-eval-api .
docker run -p 8000:8000 -e USE_MOCK_LLM=true docflow-eval-api
```

## Privacy & DSGVO Design Note
* All fixtures in `data/sample_docs.json` are **100% synthetic**; no real customer, employee, or financial data is stored or committed.
* Redaction runs **before** extraction to reduce exposure of personal identifiers (*Datenminimierung*).
* Production deployments processing real personal data would additionally require an approved EU/self-hosted model provider, a signed AVV (*Auftragsverarbeitungsvertrag*), authentication, access controls, and strict log retention rules.

## Preview
* `docs/swagger-ui.png` *(placeholder: screenshot of `POST /extract` in `/docs`)*
* `docs/pytest-output.png` *(placeholder: screenshot of passing `pytest -v` output)*

## Known Limitations
* Regex-based redaction covers structured patterns (email, phone, IBAN) and does not detect unstructured PII such as person names or postal addresses (NER/Presidio would be needed for production).
* Default mock mode validates architecture and contracts deterministically; plugging in a real LLM requires additional prompt testing, retry handling, token/cost caps, and non-deterministic accuracy benchmarks.
* Evaluation set is intentionally compact (10 synthetic DE/EN documents) to serve as a fast CI/regression baseline.
* No authentication, rate limiting, or database persistence is included in this minimal demo.

## License
MIT