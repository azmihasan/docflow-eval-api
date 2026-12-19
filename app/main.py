"""FastAPI application exposing health check and document extraction endpoints."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import __version__
from app.extractor import ExtractionService
from app.schemas import ErrorResponse, ExtractRequest, ExtractResponse, HealthResponse

logger = logging.getLogger(__name__)

app = FastAPI(
    title="DocFlow Eval API",
    description=(
        "Minimal document-to-JSON extraction API with pre-extraction, "
        "DSGVO-friendly PII redaction and mock-first LLM design."
    ),
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
)

extraction_service = ExtractionService()


def _format_validation_detail(error: dict[str, object]) -> str:
    """Convert a Pydantic error entry into a plain-language hint."""
    raw_loc = error.get("loc", ())
    loc_parts = (
        [str(part) for part in raw_loc if part != "body"] if isinstance(raw_loc, tuple) else []
    )
    field_name = ".".join(loc_parts) if loc_parts else "request"
    error_type = str(error.get("type", ""))

    if error_type == "missing":
        return f"The field '{field_name}' is required."
    if error_type == "string_too_short":
        return f"The field '{field_name}' is too short. Please provide more document text."
    if error_type == "string_too_long":
        return f"The field '{field_name}' exceeds the maximum allowed length."
    if error_type == "extra_forbidden":
        return f"The field '{field_name}' is not supported."
    if error_type == "bool_parsing":
        return f"The field '{field_name}' must be true or false."
    return f"Please review the value provided for '{field_name}'."


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Return a clear, non-technical 422 error response for invalid inputs."""
    details = [_format_validation_detail(dict(err)) for err in exc.errors()]
    payload = ErrorResponse(
        error="Invalid document request",
        message="Please check the submitted document details and try again.",
        details=details,
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=payload.model_dump(),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    _request: Request,
    exc: Exception,
) -> JSONResponse:
    """Prevent internal stack traces or raw document data from leaking to clients."""
    logger.exception("Unhandled error while processing request: %s", type(exc).__name__)
    payload = ErrorResponse(
        error="Document processing failed",
        message="We could not process this document right now. Please try again shortly.",
        details=[],
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=payload.model_dump(),
    )


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["system"],
    summary="Service health check",
)
def health_check() -> HealthResponse:
    """Report service readiness and active extraction mode."""
    return HealthResponse(
        status="ok",
        service="docflow-eval-api",
        version=__version__,
        mock_mode=extraction_service.mock_mode,
    )


@app.post(
    "/extract",
    response_model=ExtractResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_ENTITY: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
    tags=["extraction"],
    summary="Redact PII and extract structured JSON from document text",
)
def extract_document(payload: ExtractRequest) -> ExtractResponse:
    """Apply PII redaction before extracting structured fields from text."""
    return extraction_service.extract_document(payload)
