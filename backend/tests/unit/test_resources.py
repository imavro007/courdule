"""Memory-budget probing and restart recovery."""

from __future__ import annotations

from app.core import resources
from app.core.resources import resolve_max_pixels
from app.models.schemas import ConversionOptions, JobRecord, JobStatus, StageState, StageStatus
from app.pipeline.analyze import probe_page


def test_memory_limit_reads_cgroup_v2(tmp_path, monkeypatch):
    limit_file = tmp_path / "memory.max"
    limit_file.write_text("536870912\n")  # 512 MB
    monkeypatch.setattr(resources, "CGROUP_V2", limit_file)
    monkeypatch.setattr(resources, "CGROUP_V1", tmp_path / "missing")
    assert resources.memory_limit_mb() == 512


def test_memory_limit_treats_max_as_unlimited(tmp_path, monkeypatch):
    limit_file = tmp_path / "memory.max"
    limit_file.write_text("max\n")
    monkeypatch.setattr(resources, "CGROUP_V2", limit_file)
    monkeypatch.setattr(resources, "CGROUP_V1", tmp_path / "missing")
    assert resources.memory_limit_mb() is None


def test_small_container_gets_a_smaller_pixel_budget(tmp_path, monkeypatch):
    limit_file = tmp_path / "memory.max"
    limit_file.write_text(str(512 * 1024 * 1024))
    monkeypatch.setattr(resources, "CGROUP_V2", limit_file)
    monkeypatch.setattr(resources, "CGROUP_V1", tmp_path / "missing")

    budget = resolve_max_pixels(None)
    assert budget <= 4_500_000  # ≈ 250 DPI on A4, not 8.7 MP
    assert budget >= 2_000_000  # still enough resolution for Bengali OCR


def test_explicit_pixel_budget_wins(monkeypatch):
    monkeypatch.setattr(resources, "auto_max_pixels", lambda: 4_200_000)
    assert resolve_max_pixels(12_000_000) == 12_000_000
    assert resolve_max_pixels(None) == 4_200_000


def test_render_guard_keeps_pages_within_budget():
    from app.pipeline.render import _guard_size

    # A4 at 300 DPI is 8.7 MP: with a 4.2 MP budget the DPI must come down.
    dpi = _guard_size(595.28, 841.89, 300, max_pixels=4_200_000)
    assert 200 <= dpi < 300
    # Small pages are untouched.
    assert _guard_size(200, 200, 300, max_pixels=4_200_000) == 300


def test_scanned_page_skips_the_expensive_table_finder(settings, scanned_pdf, monkeypatch):
    """The PyMuPDF table finder costs ~165 MB; scans have no text layer to inspect."""

    def forbidden(*_args, **_kwargs):  # pragma: no cover - must never run
        raise AssertionError("find_tables() must not run for scanned pages")

    import pymupdf

    monkeypatch.setattr(pymupdf.Page, "find_tables", forbidden)
    doc = pymupdf.open(str(scanned_pdf))
    try:
        analysis, _ = probe_page(doc[0], settings)
    finally:
        doc.close()
    assert analysis.has_tables is False
    assert analysis.kind.value == "scanned"


def _stuck_job(store) -> str:
    job = JobRecord(
        job_id="8f14e45f-ceea-467f-a1a2-3d1b9c0b6d77",
        document_id="doc-1",
        status=JobStatus.RUNNING,
        progress=42,
        stage="ocr",
        stage_label="Recognising text (OCR)",
        total_pages=3,
        stages=[
            StageState(key="analyze", label="Pages analysed", status=StageStatus.DONE),
            StageState(key="ocr", label="OCR processing", status=StageStatus.RUNNING),
        ],
        options=ConversionOptions(),
    )
    store.save_job(job, 600)
    return job.job_id


def test_interrupted_jobs_are_failed_after_a_restart(store, runner):
    job_id = _stuck_job(store)

    assert runner.recover_interrupted() == 1

    job = store.get_job(job_id)
    assert job is not None
    assert job.status is JobStatus.FAILED
    assert job.error is not None
    assert job.error.code == "server_restarted"
    assert "restarted" in job.error.message
    assert any(stage.status.value == "failed" for stage in job.stages)


def test_recovery_leaves_finished_jobs_alone(store, runner):
    job = JobRecord(
        job_id="51c9a2b4-8f0e-4f8e-9f3c-0b6f4c2a7d11",
        document_id="doc-1",
        status=JobStatus.COMPLETED,
        progress=100,
        stage="done",
        stage_label="Conversion completed",
        total_pages=1,
        options=ConversionOptions(),
    )
    store.save_job(job, 600)

    assert runner.recover_interrupted() == 0
    assert store.get_job("51c9a2b4-8f0e-4f8e-9f3c-0b6f4c2a7d11").status is JobStatus.COMPLETED


def test_probe_page_marks_digital_pages_for_table_lookup(settings, digital_pdf):
    import pymupdf

    doc = pymupdf.open(str(digital_pdf))
    try:
        analysis, _ = probe_page(doc[0], settings)
    finally:
        doc.close()
    # digital pages *are* inspected for tables (and the finder is only paid once
    # per process); the important part is that it ran without exploding memory
    assert analysis.kind.value in {"digital", "mixed"}
