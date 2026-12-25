"""Upload → validate → analyse → preview thumbnails."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pymupdf
from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.api.deps import AppState, get_state
from app.core.errors import (
    AppError,
    InvalidPdfError,
    NotFoundError,
    UploadTooLargeError,
)
from app.core.security import sniff_pdf, validate_extension, validate_size
from app.models.schemas import DocumentAnalysis
from app.pipeline import render
from app.pipeline.analyze import analyze_document, open_pdf

logger = logging.getLogger(__name__)
router = APIRouter(tags=["documents"])

CHUNK_SIZE = 512 * 1024


@router.post("/documents", response_model=DocumentAnalysis, status_code=201)
async def upload_document(
    file: UploadFile = File(..., description="PDF file to convert"),
    state: AppState = Depends(get_state),
) -> DocumentAnalysis:
    settings = state.settings
    filename = (file.filename or "document.pdf").strip() or "document.pdf"
    validate_extension(filename)

    temp_path = state.storage.temp_upload_path()
    size = 0
    head = b""
    try:
        with temp_path.open("wb") as handle:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                if size < 1024:
                    head += chunk[: 1024 - size]
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise UploadTooLargeError(
                        f"File is larger than the {settings.max_upload_mb} MB limit.",
                        details={"max_bytes": settings.max_upload_bytes},
                    )
                handle.write(chunk)
        await file.close()

        validate_size(size, settings.max_upload_bytes)
        if not sniff_pdf(head):
            raise InvalidPdfError(
                "The uploaded file is not a valid PDF.",
                details={"reason": "missing %PDF header"},
            )

        document_id = state.storage.new_id()
        analysis = await run_in_threadpool(
            analyze_document, temp_path, document_id, filename, size, settings
        )
        destination = state.storage.document_pdf_path(document_id)
        os.replace(temp_path, destination)
        state.store.save_document(analysis, settings.job_ttl_minutes * 60)
        logger.info(
            "document %s stored (%s, %.1f kB, %d pages)",
            document_id,
            filename,
            size / 1024,
            analysis.page_count,
        )
        return analysis
    except AppError:
        temp_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        temp_path.unlink(missing_ok=True)
        logger.exception("upload failed")
        raise InvalidPdfError("The PDF could not be read.") from exc


@router.get("/documents/{document_id}", response_model=DocumentAnalysis)
def get_document(document_id: str, state: AppState = Depends(get_state)) -> DocumentAnalysis:
    analysis = state.store.get_document(document_id)
    if analysis is None:
        raise NotFoundError("Document not found or expired.", details={"document_id": document_id})
    return analysis


@router.get(
    "/documents/{document_id}/thumbnail",
    responses={200: {"content": {"image/png": {}}}},
    response_class=FileResponse,
)
def document_thumbnail(
    document_id: str,
    page: int = Query(1, ge=1),
    width: int = Query(480, ge=120, le=1400),
    state: AppState = Depends(get_state),
) -> FileResponse:
    analysis = state.store.get_document(document_id)
    if analysis is None:
        raise NotFoundError("Document not found or expired.", details={"document_id": document_id})
    if page > analysis.page_count:
        raise NotFoundError("Page does not exist in this document.")

    cache_path = state.storage.thumbnail_path(document_id, page, width)
    if not cache_path.exists():
        pdf_path = state.storage.document_pdf_path(document_id)
        if not pdf_path.exists():
            raise NotFoundError("Document artefact expired. Please upload it again.")
        doc = open_pdf(pdf_path)
        try:
            render.render_thumbnail(doc, page, width, cache_path)
        finally:
            doc.close()
    return FileResponse(cache_path, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: str, state: AppState = Depends(get_state)) -> None:
    state.storage.remove_document(document_id)
    return None


def _pdf_page_size(path: Path) -> tuple[float, float]:  # pragma: no cover - helper
    with pymupdf.open(str(path)) as doc:
        rect = doc[0].rect
        return rect.width, rect.height
