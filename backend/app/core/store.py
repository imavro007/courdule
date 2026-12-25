"""SQLite-backed persistence for document analyses and job records.

Only metadata is persisted; the PDF and the produced DOCX stay in the TTL-managed
temp directories (see docs/ARCHITECTURE.md §3).
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.models.schemas import DocumentAnalysis, JobRecord, JobStatus, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id           TEXT PRIMARY KEY,
    file_name    TEXT NOT NULL,
    page_count   INTEGER NOT NULL,
    size_bytes   INTEGER NOT NULL,
    payload      TEXT NOT NULL,
    created_at   REAL NOT NULL,
    expires_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,
    document_id  TEXT NOT NULL,
    status       TEXT NOT NULL,
    stage        TEXT,
    progress     INTEGER NOT NULL DEFAULT 0,
    payload      TEXT NOT NULL,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL,
    expires_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_expires ON jobs(expires_at);
CREATE INDEX IF NOT EXISTS idx_jobs_document ON jobs(document_id);
"""


class Store:
    """Thread-safe store with a single connection per thread."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._local = threading.local()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, timeout=15, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        try:
            yield conn
        except sqlite3.Error:
            self._local.conn = None
            raise

    # ---- documents -----------------------------------------------------
    def save_document(self, analysis: DocumentAnalysis, ttl_seconds: int) -> None:
        now = time.time()
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                INSERT INTO documents (id, file_name, page_count, size_bytes, payload, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, expires_at=excluded.expires_at
                """,
                (
                    analysis.document_id,
                    analysis.file_name,
                    analysis.page_count,
                    analysis.size_bytes,
                    analysis.model_dump_json(),
                    now,
                    now + ttl_seconds,
                ),
            )

    def get_document(self, document_id: str) -> DocumentAnalysis | None:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT payload, expires_at FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
        if row is None:
            return None
        if row["expires_at"] < time.time():
            return None
        return DocumentAnalysis.model_validate_json(row["payload"])

    # ---- jobs ----------------------------------------------------------
    def save_job(self, job: JobRecord, ttl_seconds: int) -> None:
        now = time.time()
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, document_id, status, stage, progress, payload, created_at, updated_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    stage=excluded.stage,
                    progress=excluded.progress,
                    payload=excluded.payload,
                    updated_at=excluded.updated_at
                """,
                (
                    job.job_id,
                    job.document_id,
                    job.status.value,
                    job.stage,
                    job.progress,
                    job.model_dump_json(),
                    now,
                    now,
                    now + ttl_seconds,
                ),
            )

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._connection() as conn:
            row = conn.execute("SELECT payload FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return JobRecord.model_validate_json(row["payload"])

    def list_jobs(self, limit: int = 20) -> list[JobRecord]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT payload FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [JobRecord.model_validate_json(row["payload"]) for row in rows]

    def list_unfinished_jobs(self) -> list[JobRecord]:
        """Jobs still marked queued/running — used to recover after a restart."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT payload FROM jobs WHERE status IN (?, ?)",
                (JobStatus.QUEUED.value, JobStatus.RUNNING.value),
            ).fetchall()
        return [JobRecord.model_validate_json(row["payload"]) for row in rows]

    def mark_expired(self, job_id: str) -> None:
        job = self.get_job(job_id)
        if job is None or job.status is JobStatus.EXPIRED:
            return
        job.status = JobStatus.EXPIRED
        job.finished_at = job.finished_at or utcnow()
        with self._lock, self._connection() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, payload = ?, updated_at = ? WHERE id = ?",
                (job.status.value, job.model_dump_json(), time.time(), job_id),
            )

    def prune(self) -> tuple[int, int]:
        """Delete expired rows. Returns (documents_removed, jobs_removed)."""
        now = time.time()
        with self._lock, self._connection() as conn:
            documents = conn.execute("DELETE FROM documents WHERE expires_at < ?", (now,)).rowcount
            jobs = conn.execute(
                "DELETE FROM jobs WHERE expires_at < ? AND status IN (?, ?, ?)",
                (now, JobStatus.COMPLETED.value, JobStatus.FAILED.value, JobStatus.CANCELLED.value),
            ).rowcount
        return documents, jobs

    def stats(self) -> dict[str, int]:
        with self._connection() as conn:
            jobs = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
            documents = conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
        return {"jobs": jobs, "documents": documents}

    def dump_json(self, path: Path) -> None:  # pragma: no cover - debug helper
        path.write_text(
            json.dumps(
                {
                    "jobs": [job.model_dump(mode="json") for job in self.list_jobs(500)],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
