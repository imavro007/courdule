"""Shared application state and FastAPI dependency helpers."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.config import Settings
from app.core.storage import Storage
from app.core.store import Store
from app.jobs.queue import JobQueue
from app.jobs.runner import JobRunner
from app.pipeline.ocr.registry import OcrRegistry


@dataclass(slots=True)
class AppState:
    settings: Settings
    store: Store
    storage: Storage
    registry: OcrRegistry
    queue: JobQueue
    runner: JobRunner


def get_state(request: Request) -> AppState:
    return request.app.state.courdule  # type: ignore[attr-defined]
