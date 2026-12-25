"""Shared pytest fixtures: isolated settings, real PDF fixtures, API client."""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings  # noqa: E402
from app.core.storage import Storage  # noqa: E402
from app.core.store import Store  # noqa: E402
from app.jobs.queue import InProcessQueue  # noqa: E402
from app.jobs.runner import JobRunner  # noqa: E402
from app.pipeline.ocr.registry import OcrRegistry  # noqa: E402

from tests.fixtures import pdf_factory  # noqa: E402


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    settings = Settings(
        data_dir=tmp_path / "data",
        ocr_worker_dir=BACKEND_ROOT / "ocr_worker",
        job_ttl_minutes=30,
        sweeper_interval_seconds=3600,
        serve_frontend=False,
        max_upload_mb=5,
        max_pages=20,
    )
    settings.ensure_dirs()
    return settings


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings.db_path)


@pytest.fixture
def registry(settings: Settings) -> OcrRegistry:
    registry = OcrRegistry(settings)
    yield registry
    registry.close()


@pytest.fixture
def runner(settings: Settings, store: Store, registry: OcrRegistry) -> JobRunner:
    storage = Storage(settings)
    queue = InProcessQueue(workers=2, max_depth=4)
    runner = JobRunner(settings, store, storage, registry, queue)
    yield runner
    queue.shutdown()


@pytest.fixture
def client(settings: Settings):
    from app.main import create_app
    from fastapi.testclient import TestClient

    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


# --------------------------------------------------------------------------- #
# PDF fixtures (session scoped: building them is the slow part)
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def fonts_available() -> bool:
    return pdf_factory.font_available()


requires_bengali_font = pytest.mark.skipif(
    not pdf_factory.font_available(),
    reason="Bengali test font missing (backend/tests/fixtures/fonts/NotoSansBengali-Regular.ttf)",
)


@pytest.fixture(scope="session")
def digital_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("fixtures") / "digital.pdf"
    return pdf_factory.make_digital_pdf(target)


@pytest.fixture(scope="session")
def text_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("fixtures") / "text.pdf"
    return pdf_factory.make_text_pdf(target, ["Quarterly report", "Revenue grew by 12% year over year."])


@pytest.fixture(scope="session")
def scanned_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("fixtures")
    return pdf_factory.make_scanned_pdf(base / "scanned.pdf", base / "scan.png")


@pytest.fixture(scope="session")
def rotated_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("fixtures")
    return pdf_factory.make_scanned_pdf(base / "rotated.pdf", base / "rotated.png", rotation=3.5)


@pytest.fixture(scope="session")
def sideways_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("fixtures")
    return pdf_factory.make_sideways_pdf(base / "sideways.pdf", base / "sideways.png", quarters=1)


@pytest.fixture(scope="session")
def sideways_cw_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("fixtures")
    return pdf_factory.make_sideways_pdf(base / "sideways-cw.pdf", base / "sideways-cw.png", quarters=3)


@pytest.fixture(scope="session")
def mixed_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("fixtures")
    return pdf_factory.make_mixed_pdf(base / "mixed.pdf", base / "inset.png")


@lru_cache(maxsize=1)
def ocr_engine_available() -> bool:
    """True when a real OCR engine (native binary or WASM sidecar) can be used."""
    settings = Settings(ocr_worker_dir=BACKEND_ROOT / "ocr_worker")
    registry = OcrRegistry(settings)
    try:
        return registry.health().available
    finally:
        registry.close()


@pytest.fixture(scope="session")
def ocr_available() -> bool:
    return ocr_engine_available()


requires_ocr = pytest.mark.skipif(
    not ocr_engine_available(),
    reason="no OCR engine available (install tesseract, or run npm ci in backend/ocr_worker)",
)
