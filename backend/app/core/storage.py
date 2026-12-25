"""Temporary artefact storage: unique directories, safe paths, TTL sweeping."""

from __future__ import annotations

import logging
import shutil
import threading
import time
import uuid
from pathlib import Path

from app.config import Settings
from app.core.security import ensure_within

logger = logging.getLogger(__name__)


class Storage:
    """Owns every byte written to disk.

    Nothing outside this class builds filesystem paths, which keeps the path
    traversal surface at zero: callers only ever pass validated hex identifiers.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        settings.ensure_dirs()

    # ---- identifiers ---------------------------------------------------
    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    @staticmethod
    def is_valid_id(value: str) -> bool:
        if not value or len(value) > 64:
            return False
        try:
            uuid.UUID(value)
        except (ValueError, AttributeError):
            return False
        return True

    # ---- documents -----------------------------------------------------
    def document_dir(self, document_id: str) -> Path:
        if not self.is_valid_id(document_id):
            raise ValueError("invalid document id")
        path = ensure_within(self._settings.documents_dir / document_id, self._settings.data_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def document_pdf_path(self, document_id: str) -> Path:
        return self.document_dir(document_id) / "source.pdf"

    def document_meta_path(self, document_id: str) -> Path:
        return self.document_dir(document_id) / "analysis.json"

    def thumbnail_path(self, document_id: str, page: int, width: int = 480) -> Path:
        return self.document_dir(document_id) / f"thumb-{page}-{width}.png"

    def temp_upload_path(self) -> Path:
        """Unique temp file used while streaming an upload (never the client's name)."""
        with self._lock:
            name = f"upload-{uuid.uuid4().hex}.part"
        path = self._settings.data_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    # ---- jobs ----------------------------------------------------------
    def job_dir(self, job_id: str) -> Path:
        if not self.is_valid_id(job_id):
            raise ValueError("invalid job id")
        path = ensure_within(self._settings.jobs_dir / job_id, self._settings.data_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def job_pages_dir(self, job_id: str) -> Path:
        path = self.job_dir(job_id) / "pages"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def job_page_image(self, job_id: str, page: int, suffix: str = "png") -> Path:
        return self.job_pages_dir(job_id) / f"page-{page:04d}.{suffix}"

    def job_output_path(self, job_id: str, name: str = "converted.docx") -> Path:
        return self.job_dir(job_id) / name

    def job_preview_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "preview.json"

    # ---- cleanup -------------------------------------------------------
    def remove_job(self, job_id: str) -> None:
        try:
            directory = self.job_dir(job_id)
        except ValueError:
            return
        shutil.rmtree(directory, ignore_errors=True)

    def remove_document(self, document_id: str) -> None:
        try:
            directory = self.document_dir(document_id)
        except ValueError:
            return
        shutil.rmtree(directory, ignore_errors=True)

    def sweep(self) -> list[str]:
        """Delete artefact directories older than the TTL. Returns removed job ids."""
        ttl_seconds = self._settings.job_ttl_minutes * 60
        cutoff = time.time() - ttl_seconds
        removed: list[str] = []
        for root in (self._settings.jobs_dir, self._settings.documents_dir):
            if not root.exists():
                continue
            for child in root.iterdir():
                if not child.is_dir():
                    continue
                try:
                    newest = max(
                        (p.stat().st_mtime for p in child.rglob("*") if p.is_file()),
                        default=child.stat().st_mtime,
                    )
                except OSError:  # pragma: no cover - racing deletion
                    continue
                if newest < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
                    removed.append(child.name)
        if removed:
            logger.info("storage sweep removed %d expired artefact directories", len(removed))
        return removed

    def usage_bytes(self) -> int:
        total = 0
        for root in (self._settings.jobs_dir, self._settings.documents_dir):
            if not root.exists():
                continue
            for path in root.rglob("*"):
                try:
                    if path.is_file():
                        total += path.stat().st_size
                except OSError:  # pragma: no cover
                    continue
        return total
