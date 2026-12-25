"""Pydantic models shared by the API, job runner and pipeline."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


# --------------------------------------------------------------------------- #
# Enumerations
# --------------------------------------------------------------------------- #
class PageKind(str, Enum):
    DIGITAL = "digital"
    SCANNED = "scanned"
    MIXED = "mixed"
    EMPTY = "empty"


class PageMethod(str, Enum):
    DIGITAL = "digital"
    OCR = "ocr"
    MIXED = "mixed"
    EMPTY = "empty"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class LanguageMode(str, Enum):
    AUTO = "auto"
    BENGALI = "ben"
    ENGLISH = "eng"
    BENGALI_ENGLISH = "ben+eng"


class OcrQuality(str, Enum):
    FAST = "fast"
    BALANCED = "balanced"
    ACCURATE = "accurate"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"


DPI_FOR_QUALITY: dict[OcrQuality, int] = {
    OcrQuality.FAST: 200,
    OcrQuality.BALANCED: 300,
    OcrQuality.ACCURATE: 400,
}

PAGE_RANGE_PATTERN = re.compile(r"^\s*(all|\d+(\s*-\s*\d+)?(\s*,\s*\d+(\s*-\s*\d+)?)*)\s*$", re.IGNORECASE)


def utcnow() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- #
# Conversion options
# --------------------------------------------------------------------------- #
class ConversionOptions(BaseModel):
    """Everything the user can configure before a conversion."""

    languages: LanguageMode = LanguageMode.AUTO
    preserve_layout: bool = True
    extract_images: bool = True
    page_range: str = "all"
    bengali_font: str = "Nirmala UI"
    latin_font: str = "Calibri"
    ocr_quality: OcrQuality = OcrQuality.BALANCED
    deskew: bool = True
    denoise: Literal["auto", "off"] = "auto"
    detect_tables: bool = True
    include_headers_footers: bool = False
    ocr_psm: int = Field(default=3, ge=1, le=13)

    @field_validator("page_range")
    @classmethod
    def _validate_page_range(cls, value: str) -> str:
        if not PAGE_RANGE_PATTERN.match(value or ""):
            raise ValueError("page_range must be 'all' or a list like '1-5,8,11-13'")
        return value.strip()

    @field_validator("bengali_font", "latin_font")
    @classmethod
    def _validate_font(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 80 or any(ch in cleaned for ch in "\r\n<>{}"):
            raise ValueError("invalid font name")
        return cleaned

    @property
    def dpi(self) -> int:
        return DPI_FOR_QUALITY[self.ocr_quality]

    def selected_pages(self, total: int) -> list[int]:
        """Return the 1-based page numbers to process, clamped to the document."""
        if self.page_range.strip().lower() == "all":
            return list(range(1, total + 1))
        pages: set[int] = set()
        for chunk in self.page_range.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            if "-" in chunk:
                start_s, end_s = (part.strip() for part in chunk.split("-", 1))
                start, end = int(start_s), int(end_s)
                if start > end:
                    start, end = end, start
                pages.update(range(max(1, start), min(total, end) + 1))
            else:
                page = int(chunk)
                if 1 <= page <= total:
                    pages.add(page)
        return sorted(pages) or list(range(1, total + 1))


# --------------------------------------------------------------------------- #
# Document analysis
# --------------------------------------------------------------------------- #
class PageAnalysis(BaseModel):
    index: int = Field(description="1-based page number")
    kind: PageKind
    text_chars: int = 0
    image_coverage: float = 0.0
    rotation: int = 0
    width_pt: float = 0.0
    height_pt: float = 0.0
    has_tables: bool = False
    legacy_fonts: list[str] = Field(default_factory=list)


class DocumentSummary(BaseModel):
    digital_pages: int = 0
    scanned_pages: int = 0
    mixed_pages: int = 0
    empty_pages: int = 0


class DocumentAnalysis(BaseModel):
    document_id: str
    file_name: str
    size_bytes: int
    page_count: int
    page_size: dict[str, Any] = Field(default_factory=dict)
    detected_languages: list[str] = Field(default_factory=list)
    pages: list[PageAnalysis] = Field(default_factory=list)
    summary: DocumentSummary = Field(default_factory=DocumentSummary)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)


# --------------------------------------------------------------------------- #
# Jobs
# --------------------------------------------------------------------------- #
class StageState(BaseModel):
    key: str
    label: str
    status: StageStatus = StageStatus.PENDING
    duration_ms: int | None = None
    detail: str | None = None


class PageResult(BaseModel):
    index: int
    kind: PageKind
    method: PageMethod
    confidence: float | None = None
    char_count: int = 0
    block_count: int = 0
    tables: int = 0
    images: int = 0
    engine: str | None = None
    languages: list[str] = Field(default_factory=list)
    duration_ms: int = 0
    warnings: list[str] = Field(default_factory=list)


class JobSummary(BaseModel):
    docx_size_bytes: int
    pages_processed: int
    digital_pages: int
    ocr_pages: int
    characters: int
    bengali_characters: int
    latin_characters: int
    avg_confidence: float | None = None
    low_confidence_pages: list[int] = Field(default_factory=list)
    elapsed_ms: int
    fonts: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class JobError(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class JobRecord(BaseModel):
    job_id: str
    document_id: str
    status: JobStatus = JobStatus.QUEUED
    progress: int = 0
    stage: str = "queued"
    stage_label: str = "Queued"
    current_page: int = 0
    total_pages: int = 0
    stages: list[StageState] = Field(default_factory=list)
    options: ConversionOptions = Field(default_factory=ConversionOptions)
    pages: list[PageResult] = Field(default_factory=list)
    summary: JobSummary | None = None
    error: JobError | None = None
    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    expires_at: datetime | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in {
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
            JobStatus.EXPIRED,
        }


class JobCreateRequest(BaseModel):
    document_id: str = Field(min_length=8, max_length=64)
    options: ConversionOptions = Field(default_factory=ConversionOptions)

    @field_validator("document_id")
    @classmethod
    def _hex_id(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-fA-F]{8,64}", value):
            raise ValueError("document_id must be a hexadecimal identifier")
        return value.lower()


class JobCreateResponse(BaseModel):
    job_id: str
    status: JobStatus
    created_at: datetime
    poll_after_ms: int = 500


class PreviewWord(BaseModel):
    text: str
    confidence: float


class UnicodeHealth(BaseModel):
    bengali_ratio: float = 0.0
    latin_ratio: float = 0.0
    suspicious_sequences: int = 0
    legacy_indicators: list[str] = Field(default_factory=list)


class PreviewPage(BaseModel):
    index: int
    method: PageMethod
    confidence: float | None = None
    text: str = ""
    truncated: bool = False
    low_confidence_words: list[PreviewWord] = Field(default_factory=list)
    unicode: UnicodeHealth = Field(default_factory=UnicodeHealth)


class JobPreview(BaseModel):
    job_id: str
    pages: list[PreviewPage] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Fonts / health
# --------------------------------------------------------------------------- #
class FontOption(BaseModel):
    name: str
    kind: Literal["bengali", "latin"]
    note: str


class FontCatalog(BaseModel):
    default: str
    latin_default: str
    fonts: list[FontOption]
    note: str


class LanguagesSupport(BaseModel):
    ben: bool = False
    eng: bool = False


class OcrHealth(BaseModel):
    engine: str | None = None
    available: bool = False
    version: str | None = None
    languages: LanguagesSupport = Field(default_factory=LanguagesSupport)
    detail: str | None = None
    engines_checked: list[dict[str, Any]] = Field(default_factory=list)


class QueueHealth(BaseModel):
    backend: str
    workers: int
    depth: int


class LimitsHealth(BaseModel):
    max_upload_mb: int
    max_pages: int
    page_dpi: dict[str, int]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    ocr: OcrHealth
    limits: LimitsHealth
    queue: QueueHealth


class ApiErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ApiErrorResponse(BaseModel):
    error: ApiErrorBody


class CancelResponse(BaseModel):
    job_id: str
    status: JobStatus
