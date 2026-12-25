"""Conversion jobs: create, poll, preview, download, cancel, delete."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import FileResponse

from app.api.deps import AppState, get_state
from app.core.errors import NotFoundError
from app.core.security import content_disposition, safe_download_name
from app.models.schemas import (
    CancelResponse,
    JobCreateRequest,
    JobCreateResponse,
    JobPreview,
    JobRecord,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["jobs"])

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@router.post("/jobs", response_model=JobCreateResponse, status_code=status.HTTP_202_ACCEPTED)
def create_job(payload: JobCreateRequest, state: AppState = Depends(get_state)) -> JobCreateResponse:
    document = state.store.get_document(payload.document_id)
    if document is None:
        raise NotFoundError(
            "Document not found or expired. Please upload the PDF again.",
            details={"document_id": payload.document_id},
        )
    if not state.storage.document_pdf_path(payload.document_id).exists():
        raise NotFoundError("Document artefact expired. Please upload the PDF again.")
    return state.runner.create(document, payload.options)


@router.get("/jobs", response_model=list[JobRecord])
def list_jobs(limit: int = Query(10, ge=1, le=50), state: AppState = Depends(get_state)) -> list[JobRecord]:
    return state.store.list_jobs(limit)


@router.get("/jobs/{job_id}", response_model=JobRecord)
def get_job(job_id: str, state: AppState = Depends(get_state)) -> JobRecord:
    return state.runner.get(job_id)


@router.get("/jobs/{job_id}/preview", response_model=JobPreview)
def get_preview(job_id: str, state: AppState = Depends(get_state)) -> JobPreview:
    return state.runner.preview(job_id)


@router.get("/jobs/{job_id}/download", response_class=FileResponse)
def download(job_id: str, state: AppState = Depends(get_state)) -> FileResponse:
    path = state.runner.download_path(job_id)
    job = state.runner.get(job_id)
    document = state.store.get_document(job.document_id)
    original = document.file_name if document else "document.pdf"
    filename = safe_download_name(original, "courdule.docx")
    return FileResponse(
        path,
        media_type=DOCX_MEDIA_TYPE,
        headers={
            "Content-Disposition": content_disposition(filename),
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/jobs/{job_id}/cancel", response_model=CancelResponse, status_code=status.HTTP_202_ACCEPTED)
def cancel_job(job_id: str, state: AppState = Depends(get_state)) -> CancelResponse:
    job = state.runner.cancel(job_id)
    return CancelResponse(job_id=job.job_id, status=job.status)


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job_id: str, state: AppState = Depends(get_state)) -> Response:
    state.runner.delete(job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
