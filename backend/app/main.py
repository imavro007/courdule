"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import routes_documents, routes_fonts, routes_health, routes_jobs
from app.api.deps import AppState
from app.api.spa import mount_frontend
from app.config import Settings, get_settings
from app.core.errors import AppError, NotFoundError
from app.core.storage import Storage
from app.core.store import Store
from app.jobs import runner as runner_module
from app.jobs.queue import create_queue
from app.pipeline.ocr.registry import OcrRegistry

logger = logging.getLogger(__name__)


def _configure_logging(settings: Settings) -> None:
    logging.basicConfig(
        level=logging.DEBUG if settings.debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    logging.getLogger("pymupdf").setLevel(logging.WARNING)


async def _sweeper(state: AppState) -> None:
    """Background retention loop: delete expired artefacts and job rows."""
    interval = max(30, state.settings.sweeper_interval_seconds)
    while True:
        try:
            await asyncio.sleep(interval)
            await asyncio.to_thread(state.runner.sweep)
        except asyncio.CancelledError:  # pragma: no cover - shutdown
            return
        except Exception:  # pragma: no cover - never kill the loop
            logger.exception("sweeper iteration failed")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    _configure_logging(settings)
    settings.ensure_dirs()

    store = Store(settings.db_path)
    storage = Storage(settings)
    registry = OcrRegistry(settings)
    queue = create_queue(settings)
    runner = runner_module.JobRunner(settings, store, storage, registry, queue)
    state = AppState(
        settings=settings,
        store=store,
        storage=storage,
        registry=registry,
        queue=queue,
        runner=runner,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # A previous process may have died mid-job (OOM, redeploy, free-tier sleep):
        # fail those rows so the browser gets a clear answer instead of polling forever.
        with contextlib.suppress(Exception):  # never block startup on recovery
            await asyncio.to_thread(runner.recover_interrupted)
        sweeper_task = asyncio.create_task(_sweeper(app.state.courdule))
        logger.info(
            "%s %s ready · data=%s · queue=%s",
            settings.app_name,
            settings.version,
            settings.data_dir,
            queue.backend,
        )
        try:
            yield
        finally:
            sweeper_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweeper_task
            queue.shutdown()
            registry.close()

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.version,
        description=(
            "PDF → editable Unicode Word (.docx) conversion with Bengali + English OCR. "
            "See docs/API.md for the full specification."
        ),
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.courdule = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    api_routers = (routes_health.router, routes_documents.router, routes_jobs.router, routes_fonts.router)
    for router in api_routers:
        app.include_router(router, prefix="/api")

    @app.exception_handler(AppError)
    async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_body())

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            error = NotFoundError("Resource not found.")
            return JSONResponse(status_code=404, content=error.to_body())
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": "http_error", "message": str(exc.detail), "details": {}}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        # keep only JSON-safe fields: pydantic errors may carry ValueError objects
        errors = [
            {
                "field": ".".join(str(part) for part in error.get("loc", ()) if part != "body"),
                "message": error.get("msg", "invalid value"),
                "type": error.get("type", "value_error"),
            }
            for error in exc.errors()[:5]
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "Some options are invalid.",
                    "details": {"errors": errors},
                }
            },
        )

    if settings.serve_frontend:
        mount_frontend(app, settings.frontend_dist_dir)

    return app


app = create_app()
