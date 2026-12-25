"""Application error hierarchy mapped to HTTP problem responses."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for expected, user-facing failures."""

    status_code: int = 400
    code: str = "invalid_request"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}
        if code:
            self.code = code

    def to_body(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class InvalidPdfError(AppError):
    status_code = 415
    code = "invalid_pdf"


class UploadTooLargeError(AppError):
    status_code = 413
    code = "upload_too_large"


class TooManyPagesError(AppError):
    status_code = 400
    code = "too_many_pages"


class EncryptedPdfError(AppError):
    status_code = 400
    code = "encrypted_pdf"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ExpiredError(AppError):
    status_code = 404
    code = "expired"


class QueueFullError(AppError):
    status_code = 429
    code = "queue_full"


class OcrUnavailableError(AppError):
    status_code = 503
    code = "ocr_unavailable"


class ProcessingError(AppError):
    status_code = 500
    code = "processing_failed"


class ConflictError(AppError):
    """The request is valid but the resource is not in a usable state yet."""

    status_code = 409
    code = "conflict"


class TimeoutExpired(AppError):
    status_code = 504
    code = "timeout"


class NoTextFoundError(AppError):
    status_code = 422
    code = "no_text_found"
