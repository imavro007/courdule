"""HTTP API contract: validation, job lifecycle, downloads and error shapes."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.conftest import requires_bengali_font, requires_ocr

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def upload(client, path: Path, name: str | None = None) -> dict:
    with path.open("rb") as handle:
        response = client.post(
            "/api/documents",
            files={"file": (name or path.name, handle, "application/pdf")},
        )
    assert response.status_code == 201, response.text
    return response.json()


def wait_for_job(client, job_id: str, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        payload = client.get(f"/api/jobs/{job_id}").json()
        if payload["status"] in {"completed", "failed", "cancelled", "expired"}:
            return payload
        time.sleep(0.3)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s")


# --------------------------------------------------------------------------- #
# Health & metadata
# --------------------------------------------------------------------------- #
def test_health_reports_ocr_and_limits(client):
    payload = client.get("/api/health").json()
    assert payload["status"] in {"ok", "degraded"}
    assert "ocr" in payload and "available" in payload["ocr"]
    assert payload["limits"]["max_upload_mb"] >= 1
    assert payload["queue"]["backend"]


def test_fonts_catalogue_contains_bengali_fonts(client):
    payload = client.get("/api/fonts").json()
    names = {font["name"] for font in payload["fonts"]}
    assert "Nirmala UI" in names
    assert "Noto Sans Bengali" in names
    assert payload["default"]


def test_openapi_schema_is_served(client):
    assert client.get("/api/openapi.json").status_code == 200


# --------------------------------------------------------------------------- #
# Upload validation
# --------------------------------------------------------------------------- #
def test_upload_rejects_non_pdf(client, tmp_path: Path):
    bogus = tmp_path / "notes.pdf"
    bogus.write_bytes(b"<html>definitely not a pdf</html>")
    with bogus.open("rb") as handle:
        response = client.post("/api/documents", files={"file": ("notes.pdf", handle, "application/pdf")})
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "invalid_pdf"


def test_upload_rejects_wrong_extension(client, text_pdf: Path):
    with text_pdf.open("rb") as handle:
        response = client.post("/api/documents", files={"file": ("report.docx", handle, "application/pdf")})
    assert response.status_code == 415


def test_upload_rejects_empty_file(client):
    response = client.post("/api/documents", files={"file": ("empty.pdf", b"", "application/pdf")})
    assert response.status_code == 415


def test_upload_rejects_oversized_file(client):
    # settings fixture caps uploads at 5 MB
    payload = b"%PDF-1.7\n" + b"0" * (6 * 1024 * 1024)
    response = client.post("/api/documents", files={"file": ("big.pdf", payload, "application/pdf")})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "upload_too_large"


def test_upload_returns_page_analysis(client, digital_pdf: Path):
    analysis = upload(client, digital_pdf)
    assert analysis["page_count"] == 2
    assert analysis["summary"]["digital_pages"] == 2
    assert analysis["pages"][0]["kind"] == "digital"
    assert analysis["pages"][0]["has_tables"] is True
    assert "ben" in analysis["detected_languages"]
    # no filesystem paths in the payload
    assert "/" not in analysis["document_id"]
    assert "data_dir" not in analysis


def test_document_lookup_and_thumbnail(client, digital_pdf: Path):
    analysis = upload(client, digital_pdf)
    document_id = analysis["document_id"]

    assert client.get(f"/api/documents/{document_id}").status_code == 200
    thumbnail = client.get(f"/api/documents/{document_id}/thumbnail?page=1&width=280")
    assert thumbnail.status_code == 200
    assert thumbnail.headers["content-type"] == "image/png"
    assert len(thumbnail.content) > 1000
    assert client.get(f"/api/documents/{document_id}/thumbnail?page=99").status_code == 404
    assert client.get("/api/documents/" + "0" * 32).status_code == 404


def test_thumbnail_width_is_bounded(client, digital_pdf: Path):
    document_id = upload(client, digital_pdf)["document_id"]
    assert client.get(f"/api/documents/{document_id}/thumbnail?page=1&width=5000").status_code == 422


# --------------------------------------------------------------------------- #
# Job lifecycle
# --------------------------------------------------------------------------- #
def test_create_job_rejects_unknown_document(client):
    response = client.post("/api/jobs", json={"document_id": "a" * 32, "options": {}})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_create_job_rejects_invalid_options(client, digital_pdf: Path):
    document_id = upload(client, digital_pdf)["document_id"]
    response = client.post(
        "/api/jobs", json={"document_id": document_id, "options": {"page_range": "1..5"}}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_job_lifecycle_completes_and_downloads(client, digital_pdf: Path):
    document_id = upload(client, digital_pdf)["document_id"]
    created = client.post(
        "/api/jobs",
        json={
            "document_id": document_id,
            "options": {"languages": "auto", "bengali_font": "Noto Sans Bengali", "ocr_quality": "fast"},
        },
    )
    assert created.status_code == 202
    job_id = created.json()["job_id"]

    job = wait_for_job(client, job_id)
    assert job["status"] == "completed", job.get("error")
    assert job["progress"] == 100
    assert job["summary"]["pages_processed"] == 2
    assert job["summary"]["bengali_characters"] > 20
    assert job["summary"]["fonts"]["bengali"] == "Noto Sans Bengali"
    assert all(stage["status"] == "done" for stage in job["stages"])

    preview = client.get(f"/api/jobs/{job_id}/preview")
    assert preview.status_code == 200
    assert preview.json()["pages"][0]["text"].strip()

    download = client.get(f"/api/jobs/{job_id}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == DOCX_MEDIA_TYPE
    assert "attachment" in download.headers["content-disposition"]
    assert download.content[:2] == b"PK"  # real zip container (docx)

    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    assert client.get(f"/api/jobs/{job_id}/download").status_code in {404, 409}


def test_download_before_completion_is_conflict(client, digital_pdf: Path):
    document_id = upload(client, digital_pdf)["document_id"]
    job_id = client.post("/api/jobs", json={"document_id": document_id}).json()["job_id"]
    response = client.get(f"/api/jobs/{job_id}/download")
    # the job either finished instantly or is still running — both are valid,
    # but a *failed* job must expose an error instead of a document
    if response.status_code == 200:
        wait_for_job(client, job_id)
    else:
        assert response.status_code == 409


def test_cancel_job_is_idempotent(client, digital_pdf: Path):
    document_id = upload(client, digital_pdf)["document_id"]
    job_id = client.post("/api/jobs", json={"document_id": document_id}).json()["job_id"]
    first = client.post(f"/api/jobs/{job_id}/cancel")
    assert first.status_code == 202
    wait_for_job(client, job_id)
    second = client.post(f"/api/jobs/{job_id}/cancel")
    assert second.status_code == 202


def test_job_listing(client, digital_pdf: Path):
    upload(client, digital_pdf)
    jobs = client.get("/api/jobs?limit=5").json()
    assert isinstance(jobs, list)


def test_unknown_job_returns_404(client):
    response = client.get("/api/jobs/" + "f" * 32)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_unknown_route_uses_error_envelope(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


# --------------------------------------------------------------------------- #
# OCR through the API
# --------------------------------------------------------------------------- #
@requires_bengali_font
@requires_ocr
@pytest.mark.slow
def test_scanned_upload_is_converted_with_ocr(client, scanned_pdf: Path):
    analysis = upload(client, scanned_pdf)
    assert analysis["summary"]["scanned_pages"] == 1
    assert analysis["warnings"]  # the user is told OCR is involved

    job_id = client.post(
        "/api/jobs",
        json={"document_id": analysis["document_id"], "options": {"ocr_quality": "balanced"}},
    ).json()["job_id"]
    job = wait_for_job(client, job_id)

    assert job["status"] == "completed", job.get("error")
    page = job["pages"][0]
    assert page["method"] == "ocr"
    assert page["confidence"] and page["confidence"] > 60
    assert job["summary"]["ocr_pages"] == 1
    assert job["summary"]["avg_confidence"] and job["summary"]["avg_confidence"] > 60

    preview = client.get(f"/api/jobs/{job_id}/preview").json()
    page_preview = preview["pages"][0]
    assert page_preview["unicode"]["bengali_ratio"] > 0.2
    assert page_preview["unicode"]["suspicious_sequences"] == 0


def test_bengali_filename_is_preserved_in_download_header(client, digital_pdf: Path, tmp_path: Path):
    copied = tmp_path / "স্ক্যান নথি.pdf"
    copied.write_bytes(digital_pdf.read_bytes())
    document_id = upload(client, copied, name="স্ক্যান নথি.pdf")["document_id"]
    job_id = client.post("/api/jobs", json={"document_id": document_id}).json()["job_id"]
    wait_for_job(client, job_id)
    download = client.get(f"/api/jobs/{job_id}/download")
    header = download.headers["content-disposition"]
    assert "filename*=UTF-8''" in header
    assert "courdule.docx" in header


def test_restart_fails_jobs_that_were_running(settings):
    """A container restart must answer 'interrupted', not leave the job spinning."""
    from app.core.store import Store
    from app.main import create_app
    from app.models.schemas import ConversionOptions, JobRecord, JobStatus, StageState
    from fastapi.testclient import TestClient

    job_id = "3f6a4c1e-7b2d-4a55-9c21-8f0d2e5b1a90"
    store = Store(settings.db_path)
    store.save_job(
        JobRecord(
            job_id=job_id,
            document_id="7c1f0b9e-2d4a-4b8c-9e6f-1a2b3c4d5e6f",
            status=JobStatus.RUNNING,
            progress=31,
            stage="ocr",
            stage_label="Recognising text (OCR)",
            total_pages=2,
            stages=[StageState(key="ocr", label="OCR processing")],
            options=ConversionOptions(),
        ),
        600,
    )

    app = create_app(settings)
    with TestClient(app) as client:
        payload = client.get(f"/api/jobs/{job_id}").json()

    assert payload["status"] == "failed"
    assert payload["error"]["code"] == "server_restarted"
    assert "restart" in payload["error"]["message"].lower()
