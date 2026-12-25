"""Application settings (env-driven, 12-factor)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    """Runtime configuration.

    Every field can be overridden with an environment variable of the same
    (upper-case) name, or with a ``.env`` file next to the backend package.
    """

    model_config = SettingsConfigDict(
        env_file=(BACKEND_ROOT / ".env", REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Courdule"
    version: str = "1.0.0"
    debug: bool = False

    # ---- storage -------------------------------------------------------
    data_dir: Path = BACKEND_ROOT / "data"
    frontend_dist_dir: Path = REPO_ROOT / "frontend" / "dist"
    job_ttl_minutes: int = 90
    sweeper_interval_seconds: int = 300

    # ---- limits --------------------------------------------------------
    max_upload_mb: int = 50
    max_pages: int = 200
    max_queue_depth: int = 8
    workers: int = 2
    job_timeout_seconds: int = 900
    max_preview_chars_per_page: int = 20_000

    # ---- pipeline ------------------------------------------------------
    min_digital_chars: int = 24
    min_image_coverage_for_ocr: float = 0.35
    low_confidence_threshold: float = 70.0
    default_bengali_font: str = "Nirmala UI"
    default_latin_font: str = "Calibri"

    # ---- OCR -----------------------------------------------------------
    ocr_engine: str = "auto"  # auto | tesseract-cli | tesseract-wasm
    # Raster pixel budget for OCR.  Unset = derive it from the container memory
    # limit (see app.core.resources), which keeps 512 MB hosts alive; set it
    # explicitly to trade accuracy for memory.
    max_ocr_pixels: int | None = None
    ocr_worker_dir: Path = BACKEND_ROOT / "ocr_worker"
    node_binary: str = "node"
    ocr_timeout_seconds: int = 180
    ocr_sidecar_idle_seconds: int = 300

    # ---- web -----------------------------------------------------------
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])
    serve_frontend: bool = True

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_origins(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("data_dir", "ocr_worker_dir", "frontend_dist_dir", mode="before")
    @classmethod
    def _expand(cls, value: object) -> object:
        return Path(os.path.expandvars(str(value))).expanduser()

    # ---- derived paths -------------------------------------------------
    @property
    def documents_dir(self) -> Path:
        return self.data_dir / "documents"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "courdule.db"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def queue_backend(self) -> str:
        return os.getenv("QUEUE_BACKEND", "in-process")

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.documents_dir, self.jobs_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
