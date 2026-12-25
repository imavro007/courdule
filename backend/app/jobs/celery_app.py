"""Optional Celery worker (``QUEUE_BACKEND=celery`` + Redis broker).

The task calls exactly the same ``JobRunner.run`` used by the in-process queue, so
behaviour cannot drift between the two backends.
"""

from __future__ import annotations

import logging
import os

from celery import Celery

logger = logging.getLogger(__name__)

celery_app = Celery(
    "courdule",
    broker=os.getenv("CELERY_BROKER_URL", os.getenv("REDIS_URL", "redis://localhost:6379/0")),
    backend=os.getenv("CELERY_RESULT_BACKEND", os.getenv("REDIS_URL", "redis://localhost:6379/1")),
)
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=int(os.getenv("JOB_TIMEOUT_SECONDS", "900")) + 60,
    task_soft_time_limit=int(os.getenv("JOB_TIMEOUT_SECONDS", "900")),
    task_track_started=True,
)


@celery_app.task(name="courdule.convert_job", bind=True)
def convert_job(self, job_id: str) -> dict:
    """Execute one conversion job inside a worker process."""
    from app.jobs.runner import build_runner

    runner = build_runner()
    try:
        runner.run(job_id)
    finally:
        runner.registry.close()
    job = runner.store.get_job(job_id)
    return {"job_id": job_id, "status": job.status.value if job else "missing"}


def queue_length() -> int:
    """Approximate queued jobs (used for back-pressure)."""
    try:
        with celery_app.connection_or_acquire() as connection:
            return int(connection.default_channel.client.llen("celery") or 0)
    except Exception:  # pragma: no cover - broker unreachable
        return 0
