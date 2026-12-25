"""Job lifecycle: enqueue → progress → artefacts → retention."""

from __future__ import annotations

import contextlib
import logging
import time
from datetime import timedelta
from pathlib import Path

from app.config import Settings
from app.core.errors import AppError, ConflictError, ExpiredError, NotFoundError
from app.core.resources import peak_rss_mb, release_memory
from app.core.storage import Storage
from app.core.store import Store
from app.models.schemas import (
    ConversionOptions,
    DocumentAnalysis,
    JobCreateResponse,
    JobError,
    JobPreview,
    JobRecord,
    JobStatus,
    PageResult,
    StageState,
    StageStatus,
    utcnow,
)
from app.pipeline.converter import ConversionRequest, ProgressUpdate, run_conversion
from app.pipeline.ocr.registry import OcrRegistry

logger = logging.getLogger(__name__)

STAGE_DEFINITIONS = [
    ("analyze", "Pages analysed"),
    ("extract", "Text extraction completed"),
    ("ocr", "OCR processing"),
    ("layout", "Layout reconstructed"),
    ("unicode", "Unicode text generated"),
    ("docx", "DOCX generated"),
]
TERMINAL_STATUSES = {
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
    JobStatus.EXPIRED,
}


class JobRunner:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        storage: Storage,
        registry: OcrRegistry,
        queue,
    ) -> None:
        self.settings = settings
        self.store = store
        self.storage = storage
        self.registry = registry
        self.queue = queue

    # ---- creation ------------------------------------------------------
    def create(self, document: DocumentAnalysis, options: ConversionOptions) -> JobCreateResponse:
        job_id = self.storage.new_id()
        expires = utcnow() + timedelta(minutes=self.settings.job_ttl_minutes)
        job = JobRecord(
            job_id=job_id,
            document_id=document.document_id,
            status=JobStatus.QUEUED,
            progress=0,
            stage="queued",
            stage_label="Queued",
            total_pages=len(options.selected_pages(document.page_count)),
            stages=[StageState(key=key, label=label) for key, label in STAGE_DEFINITIONS],
            options=options,
            expires_at=expires,
        )
        self.store.save_job(job, self.settings.job_ttl_minutes * 60)
        self.queue.submit(job_id, lambda: self.run(job_id))
        logger.info("job %s queued for document %s", job_id, document.document_id)
        return JobCreateResponse(
            job_id=job_id,
            status=job.status,
            created_at=job.created_at,
        )

    # ---- execution -----------------------------------------------------
    def run(self, job_id: str) -> None:
        """Blocking worker body (also used by the Celery task)."""
        job = self.store.get_job(job_id)
        if job is None:
            logger.warning("job %s vanished before execution", job_id)
            return
        if job.status in TERMINAL_STATUSES:
            return

        started = time.time()
        deadline = started + self.settings.job_timeout_seconds
        job.status = JobStatus.RUNNING
        job.started_at = utcnow()
        job.stage = "analyze"
        job.stage_label = "Analysing PDF pages"
        self._save(job)

        document = self.store.get_document(job.document_id)
        if document is None:
            self._fail(job, "expired", "The uploaded PDF has expired. Please upload it again.")
            return

        pdf_path = self.storage.document_pdf_path(job.document_id)
        if not pdf_path.exists():
            self._fail(job, "expired", "The uploaded PDF is no longer on disk. Please upload it again.")
            return

        try:
            engine = self.registry.select()
        except AppError as exc:
            self._fail(job, exc.code, exc.message, exc.details)
            return

        job_dir = self.storage.job_dir(job_id)
        request = ConversionRequest(
            job_id=job_id,
            document_id=job.document_id,
            pdf_path=pdf_path,
            output_path=self.storage.job_output_path(job_id),
            preview_path=self.storage.job_preview_path(job_id),
            page_images_dir=job_dir / "pages",
            options=job.options,
            settings=self.settings,
            engine=engine,
            file_name=document.file_name,
            detected_languages=document.detected_languages,
            deadline=deadline,
        )

        last_save = 0.0

        def on_progress(update: ProgressUpdate) -> None:
            nonlocal last_save
            now = time.time()
            self._apply_progress(job, update)
            # throttle SQLite writes: every stage change, every 1% and every 300 ms
            if now - last_save > 0.3:
                last_save = now
                self._save(job)

        try:
            result = run_conversion(request, on_progress, lambda: self.queue.is_cancelled(job_id))
        except AppError as exc:
            logger.info("job %s failed: %s (%s)", job_id, exc.message, exc.code)
            self._fail(job, exc.code, exc.message, exc.details)
            self._cleanup_pages(job_dir)
            release_memory()
            return
        except Exception:  # pragma: no cover - unexpected
            logger.exception("job %s crashed", job_id)
            self._fail(job, "internal_error", "The conversion failed unexpectedly. Please try again.")
            self._cleanup_pages(job_dir)
            logger.warning("job %s peak rss %s MB", job_id, peak_rss_mb())
            release_memory()
            return

        if self.queue.is_cancelled(job_id):
            job.status = JobStatus.CANCELLED
            job.finished_at = utcnow()
            job.stage = "cancelled"
            job.stage_label = "Cancelled"
            self._save(job)
            self.storage.remove_job(job_id)
            return

        job.pages = [
            PageResult(
                index=page.index,
                kind=page.kind,
                method=page.method,
                confidence=page.confidence,
                char_count=page.char_count,
                block_count=page.block_count,
                tables=page.tables,
                images=page.images,
                engine=page.engine,
                languages=page.languages,
                duration_ms=page.duration_ms,
                warnings=page.warnings,
            )
            for page in result.pages
        ]
        job.summary = result.summary
        job.status = JobStatus.COMPLETED
        job.progress = 100
        job.stage = "done"
        job.stage_label = "Conversion completed"
        job.current_page = job.total_pages
        job.finished_at = utcnow()
        for stage in job.stages:
            stage.status = StageStatus.DONE
            if stage.duration_ms is None:
                stage.duration_ms = 0
        self._save(job)
        self._cleanup_pages(job_dir)
        logger.info(
            "job %s completed in %.2fs (%s bytes docx, peak rss %s MB)",
            job_id,
            time.time() - started,
            result.summary.docx_size_bytes,
            peak_rss_mb(),
        )
        release_memory()

    def _apply_progress(self, job: JobRecord, update: ProgressUpdate) -> None:
        job.progress = max(job.progress, update.progress)
        job.stage = update.stage
        job.stage_label = update.label
        if update.current_page:
            job.current_page = update.current_page
        if update.total_pages:
            job.total_pages = update.total_pages
        seen_current = False
        for stage in job.stages:
            if stage.key == update.stage:
                if stage.status is StageStatus.PENDING:
                    stage.status = StageStatus.RUNNING
                elif stage.status is StageStatus.RUNNING and update.progress >= 99:
                    stage.status = StageStatus.DONE
                seen_current = True
                continue
            if not seen_current and stage.status in {StageStatus.RUNNING}:
                stage.status = StageStatus.DONE
                stage.duration_ms = stage.duration_ms or 0
        if update.stage == "analyze" and job.stages:
            job.stages[0].status = StageStatus.DONE if update.progress > 5 else job.stages[0].status

    def _fail(self, job: JobRecord, code: str, message: str, details: dict | None = None) -> None:
        job.status = JobStatus.FAILED
        job.error = JobError(code=code, message=message, details=details or {})
        job.stage = "failed"
        job.stage_label = message
        job.finished_at = utcnow()
        for stage in job.stages:
            if stage.status is StageStatus.RUNNING:
                stage.status = StageStatus.FAILED
        self._save(job)

    # ---- recovery ------------------------------------------------------
    def recover_interrupted(self) -> int:
        """Fail jobs that were mid-flight when the process died.

        Without this a container restart (OOM, redeploy, free-tier sleep) leaves
        rows stuck in ``running`` forever, and the browser polls a job that will
        never finish.  Only meaningful for the in-process queue: with Celery the
        jobs belong to workers we cannot see from here.
        """
        if getattr(self.queue, "backend", "in-process") != "in-process":
            return 0
        recovered = 0
        for job in self.store.list_unfinished_jobs():
            job.status = JobStatus.FAILED
            job.error = JobError(
                code="server_restarted",
                message=(
                    "The conversion was interrupted because the server restarted "
                    "(usually a memory limit or a redeploy). Please convert again."
                ),
                details={"job_id": job.job_id, "stage": job.stage},
            )
            job.stage = "failed"
            job.stage_label = "Interrupted by a server restart"
            job.finished_at = utcnow()
            for stage in job.stages:
                if stage.status is StageStatus.RUNNING:
                    stage.status = StageStatus.FAILED
            self._save(job)
            self._cleanup_pages(self.storage.job_dir(job.job_id))
            recovered += 1
        if recovered:
            logger.warning("recovered %s interrupted job(s) after restart", recovered)
        return recovered

    # ---- access --------------------------------------------------------
    def get(self, job_id: str) -> JobRecord:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError("Conversion job not found.", details={"job_id": job_id})
        return job

    def preview(self, job_id: str) -> JobPreview:
        job = self.get(job_id)
        if job.status is not JobStatus.COMPLETED:
            raise ConflictError(
                "The preview is available once the conversion has finished.",
                details={"status": job.status.value},
            )
        path = self.storage.job_preview_path(job_id)
        if not path.exists():
            return JobPreview(job_id=job_id, pages=[])
        try:
            return JobPreview.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):  # pragma: no cover - corrupted preview
            logger.warning("preview file for %s is unreadable", job_id)
            return JobPreview(job_id=job_id, pages=[])

    def download_path(self, job_id: str) -> Path:
        job = self.get(job_id)
        if job.status is JobStatus.EXPIRED:
            raise ExpiredError("This conversion has expired. Please convert the PDF again.")
        if job.status is not JobStatus.COMPLETED:
            raise ConflictError(
                "The document is not ready for download yet.",
                details={"status": job.status.value},
            )
        path = self.storage.job_output_path(job_id)
        if not path.exists():
            self.store.mark_expired(job_id)
            raise ExpiredError("The generated document has expired. Please convert the PDF again.")
        return path

    def cancel(self, job_id: str) -> JobRecord:
        job = self.get(job_id)
        if job.status in TERMINAL_STATUSES:
            return job
        self.queue.cancel(job_id)
        job.stage_label = "Cancelling…"
        self._save(job)
        return job

    def delete(self, job_id: str) -> None:
        job = self.store.get_job(job_id)
        self.queue.cancel(job_id)
        self.storage.remove_job(job_id)
        if job is not None:
            job.status = JobStatus.EXPIRED
            job.stage = "expired"
            job.stage_label = "Artefacts deleted"
            self._save(job)

    # ---- maintenance ---------------------------------------------------
    def _save(self, job: JobRecord) -> None:
        self.store.save_job(job, self.settings.job_ttl_minutes * 60)

    def _cleanup_pages(self, job_dir: Path) -> None:
        pages_dir = job_dir / "pages"
        if not pages_dir.exists():
            return
        for child in pages_dir.glob("*"):
            with contextlib.suppress(OSError):
                child.unlink()

    def sweep(self) -> dict[str, int]:
        removed_jobs = self.storage.sweep()
        for job_id in removed_jobs:
            if self.storage.is_valid_id(job_id):
                self.store.mark_expired(job_id)
        documents, jobs = self.store.prune()
        return {"directories": len(removed_jobs), "documents": documents, "jobs": jobs}


def build_runner(settings: Settings | None = None, registry: OcrRegistry | None = None, queue=None) -> JobRunner:
    """Factory used by the API and by the Celery worker entrypoint."""
    from app.config import get_settings
    from app.jobs.queue import create_queue

    settings = settings or get_settings()
    store = Store(settings.db_path)
    storage = Storage(settings)
    registry = registry or OcrRegistry(settings)
    queue = queue or create_queue(settings)
    return JobRunner(settings, store, storage, registry, queue)
