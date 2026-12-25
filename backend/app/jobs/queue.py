"""Background execution backends.

``in-process`` (default) runs conversions in a bounded thread pool inside the API
process. ``celery`` hands the very same callable to a Celery worker so the API can
scale horizontally — see backend/app/jobs/celery_app.py.
"""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from app.core.errors import QueueFullError

logger = logging.getLogger(__name__)


class JobQueue(ABC):
    backend: str = "abstract"

    @abstractmethod
    def submit(self, job_id: str, func: Callable[[], None]) -> None: ...

    @abstractmethod
    def depth(self) -> int: ...

    def cancel(self, job_id: str) -> None:
        """Cooperative cancellation: the runner polls ``is_cancelled``."""

    def is_cancelled(self, job_id: str) -> bool:
        return False

    def shutdown(self) -> None:
        """Release resources."""


class InProcessQueue(JobQueue):
    backend = "in-process"

    def __init__(self, workers: int = 2, max_depth: int = 8) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="courdule-job")
        self._max_depth = max(1, max_depth)
        self._lock = threading.Lock()
        self._pending: set[str] = set()
        self._cancelled: set[str] = set()

    def submit(self, job_id: str, func: Callable[[], None]) -> None:
        with self._lock:
            if len(self._pending) >= self._max_depth:
                raise QueueFullError(
                    "The conversion queue is full. Please retry in a moment.",
                    details={"queue_depth": len(self._pending), "max": self._max_depth},
                )
            self._pending.add(job_id)
            self._cancelled.discard(job_id)
        self._executor.submit(self._run, job_id, func)

    def _run(self, job_id: str, func: Callable[[], None]) -> None:
        try:
            func()
        except Exception:  # pragma: no cover - the runner handles its own errors
            logger.exception("job %s crashed", job_id)
        finally:
            with self._lock:
                self._pending.discard(job_id)
                self._cancelled.discard(job_id)

    def depth(self) -> int:
        with self._lock:
            return len(self._pending)

    def cancel(self, job_id: str) -> None:
        with self._lock:
            self._cancelled.add(job_id)

    def is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._cancelled

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


class CeleryQueue(JobQueue):
    """Submits to ``app.jobs.celery_app.convert_job`` (Redis broker)."""

    backend = "celery"

    def __init__(self, max_depth: int = 64) -> None:
        from app.jobs.celery_app import celery_app, convert_job, queue_length

        self._task = convert_job
        self._app = celery_app
        self._queue_length = queue_length
        self._max_depth = max_depth

    def submit(self, job_id: str, func: Callable[[], None]) -> None:
        depth = self.depth()
        if depth >= self._max_depth:
            raise QueueFullError(
                "The conversion queue is full. Please retry in a moment.",
                details={"queue_depth": depth, "max": self._max_depth},
            )
        # the task rebuilds the pipeline from the persisted job record
        self._task.apply_async(args=[job_id])

    def depth(self) -> int:
        try:
            return int(self._queue_length())
        except Exception:  # pragma: no cover - broker unreachable
            return 0

    def shutdown(self) -> None:  # pragma: no cover - worker owns its pool
        return None


def create_queue(settings) -> JobQueue:
    backend = settings.queue_backend
    if backend == "celery":
        try:
            return CeleryQueue()
        except Exception:  # pragma: no cover - fall back rather than fail startup
            logger.exception("celery backend unavailable, falling back to in-process queue")
    return InProcessQueue(workers=settings.workers, max_depth=settings.max_queue_depth)
