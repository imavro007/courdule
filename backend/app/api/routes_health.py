"""Health & capability probe (the UI uses this to warn about missing OCR data)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import AppState, get_state
from app.models.schemas import (
    HealthResponse,
    LanguagesSupport,
    LimitsHealth,
    OcrHealth,
    QueueHealth,
)

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(state: AppState = Depends(get_state)) -> HealthResponse:
    ocr = state.registry.health()
    return HealthResponse(
        status="ok" if ocr.available else "degraded",
        version=state.settings.version,
        ocr=OcrHealth(
            engine=ocr.engine,
            available=ocr.available,
            version=ocr.version,
            languages=LanguagesSupport(ben=ocr.languages.ben, eng=ocr.languages.eng),
            detail=ocr.detail,
            engines_checked=ocr.engines_checked,
        ),
        limits=LimitsHealth(
            max_upload_mb=state.settings.max_upload_mb,
            max_pages=state.settings.max_pages,
            page_dpi={"fast": 200, "balanced": 300, "accurate": 400},
        ),
        queue=QueueHealth(
            backend=state.queue.backend,
            workers=state.settings.workers,
            depth=state.queue.depth(),
        ),
    )


@router.get("/health/ocr", response_model=OcrHealth)
def ocr_health(refresh: bool = False, state: AppState = Depends(get_state)) -> OcrHealth:
    """Re-probe the OCR engines (``?refresh=true`` after installing models)."""
    if refresh:
        state.registry.reset()
    report = state.registry.health()
    return OcrHealth(
        engine=report.engine,
        available=report.available,
        version=report.version,
        languages=LanguagesSupport(ben=report.languages.ben, eng=report.languages.eng),
        detail=report.detail,
        engines_checked=report.engines_checked,
    )
