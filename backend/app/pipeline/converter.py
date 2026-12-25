"""Conversion orchestration: PDF → (extract | OCR) → layout → Unicode → DOCX."""

from __future__ import annotations

import contextlib
import json
import logging
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from app.config import Settings
from app.core.errors import NoTextFoundError, ProcessingError, TimeoutExpired
from app.core.resources import release_memory, resolve_max_pixels
from app.models.schemas import (
    ConversionOptions,
    JobSummary,
    PageKind,
    PageMethod,
    PageResult,
    PreviewPage,
    PreviewWord,
)
from app.pipeline import analyze as analyzer
from app.pipeline import preprocess, render, structure
from app.pipeline.docx_builder import DocxStats, PageGeometry, build_docx
from app.pipeline.model import Block, BlockKind, LineInfo, PageLayout, Span
from app.pipeline.ocr.base import OcrEngine, OcrPage
from app.pipeline.text_extract import RawPage, extract_page
from app.pipeline.unicode_utils import (
    clean_inline,
    dehyphenate_spans,
    script_health,
)

logger = logging.getLogger(__name__)

STAGE_WEIGHTS = {
    "analyze": 4,
    "extract": 12,
    "ocr": 52,
    "layout": 10,
    "unicode": 6,
    "docx": 16,
}
STAGE_LABELS = {
    "analyze": "Analysing PDF pages",
    "extract": "Extracting text and images",
    "ocr": "Recognising text (OCR)",
    "layout": "Rebuilding document layout",
    "unicode": "Generating Unicode text",
    "docx": "Writing the Word document",
}


@dataclass(slots=True)
class ProgressUpdate:
    stage: str
    label: str
    progress: int
    current_page: int = 0
    total_pages: int = 0
    stage_status: str = "running"


@dataclass(slots=True)
class ConversionRequest:
    job_id: str
    document_id: str
    pdf_path: Path
    output_path: Path
    preview_path: Path
    page_images_dir: Path
    options: ConversionOptions
    settings: Settings
    engine: OcrEngine
    file_name: str = "document.pdf"
    detected_languages: list[str] = field(default_factory=list)
    deadline: float | None = None


@dataclass(slots=True)
class ConversionResult:
    pages: list[PageResult]
    summary: JobSummary
    geometry: PageGeometry
    docx_stats: DocxStats
    warnings: list[str] = field(default_factory=list)
    preview: list[PreviewPage] = field(default_factory=list)


class _Progress:
    """Translates stage/page progress into a monotonically increasing percentage."""

    def __init__(self, callback: Callable[[ProgressUpdate], None]) -> None:
        self._callback = callback
        self._stage = "analyze"
        self._stage_fraction = 0.0
        self._completed = 0
        self._value = 0

    def start(self, stage: str, label: str | None = None, current_page: int = 0, total_pages: int = 0) -> None:
        self._stage = stage
        self._stage_fraction = 0.0
        self._emit(label or STAGE_LABELS.get(stage, stage), current_page, total_pages)

    def fraction(self, fraction: float, label: str | None = None, current_page: int = 0, total_pages: int = 0) -> None:
        self._stage_fraction = max(0.0, min(1.0, fraction))
        self._emit(label or STAGE_LABELS.get(self._stage, self._stage), current_page, total_pages)

    def finish(self, stage: str) -> None:
        self._completed += STAGE_WEIGHTS.get(stage, 0)
        self._stage_fraction = 0.0
        self._value = min(100, self._completed)

    def skip(self, stage: str) -> None:
        """Credit a stage that does not apply to this document (e.g. OCR on a text PDF)."""
        self._completed += STAGE_WEIGHTS.get(stage, 0)
        self._stage_fraction = 0.0

    def complete(self) -> None:
        self._completed = 100
        self._value = 100
        self._callback(
            ProgressUpdate(
                stage="done",
                label="Conversion completed",
                progress=100,
                stage_status="done",
            )
        )

    def _emit(self, label: str, current_page: int, total_pages: int) -> None:
        percent = self._completed + STAGE_WEIGHTS.get(self._stage, 0) * self._stage_fraction
        self._value = max(self._value, min(99, round(percent)))
        self._callback(
            ProgressUpdate(
                stage=self._stage,
                label=label,
                progress=self._value,
                current_page=current_page,
                total_pages=total_pages,
            )
        )


def _check_deadline(deadline: float | None) -> None:
    if deadline and time.time() > deadline:
        raise TimeoutExpired("Conversion exceeded the server time limit. Try fewer pages or lower OCR quality.")


def _unrotate_bbox(
    bbox: tuple[float, float, float, float],
    quarters: int,
    width: float,
    height: float,
) -> tuple[float, float, float, float]:
    """Inverse of ``np.rot90(image, quarters)`` for a bounding box.

    ``width``/``height`` are the dimensions of the **original** (un-rotated)
    image, so the result stays in the page coordinate system even when the OCR
    ran on a quarter-turned bitmap.
    """
    if quarters % 4 == 0:
        return bbox
    x0, y0, x1, y1 = bbox
    if quarters % 4 == 1:  # 90° counter-clockwise
        return (width - 1 - y1, x0, width - 1 - y0, x1)
    if quarters % 4 == 2:  # 180°
        return (width - 1 - x1, height - 1 - y1, width - 1 - x0, height - 1 - y0)
    return (y0, height - 1 - x1, y1, height - 1 - x0)  # 270° counter-clockwise


def _scaled_lines(
    ocr: OcrPage,
    scale: float,
    quarters: int = 0,
    image_size: tuple[int, int] = (0, 0),
) -> list[LineInfo]:
    """Map OCR pixel lines into page coordinates (undoing any quarter rotation)."""
    width, height = image_size
    lines: list[LineInfo] = []
    for ocr_line in ocr.lines:
        bbox = _unrotate_bbox(
            tuple(float(value) for value in ocr_line.bbox), quarters, width, height
        )
        bbox = tuple(value * scale for value in bbox)
        if bbox[3] - bbox[1] < 1:
            continue
        estimated_size = max(4.0, (bbox[3] - bbox[1]) * 0.62)
        words = []
        for word in ocr_line.words:
            word_box = _unrotate_bbox(tuple(float(v) for v in word.bbox), quarters, width, height)
            words.append((word.text, tuple(v * scale for v in word_box), word.confidence))
        lines.append(
            LineInfo(
                text=ocr_line.text.strip(),
                bbox=bbox,  # type: ignore[arg-type]
                spans=[Span(text=ocr_line.text.strip(), size=estimated_size)],
                size=estimated_size,
                confidence=ocr_line.confidence,
                words=words,
            )
        )
    return [line for line in lines if line.text]


def _overlaps(line: LineInfo, boxes: list[tuple[float, float, float, float]]) -> bool:
    for box in boxes:
        x_overlap = min(line.bbox[2], box[2]) - max(line.bbox[0], box[0])
        y_overlap = min(line.bbox[3], box[3]) - max(line.bbox[1], box[1])
        if x_overlap > 0 and y_overlap > 0:
            area = (line.bbox[2] - line.bbox[0]) * (line.bbox[3] - line.bbox[1])
            if area and (x_overlap * y_overlap) / area > 0.35:
                return True
    return False


def _estimate_geometry(page_rects: list[tuple[float, float]], all_pages: list[RawPage]) -> PageGeometry:
    if page_rects:
        widths = [rect[0] for rect in page_rects]
        heights = [rect[1] for rect in page_rects]
        geometry = PageGeometry(
            width_pt=statistics.median(widths),
            height_pt=statistics.median(heights),
        )
    else:  # pragma: no cover - defensive
        geometry = PageGeometry()

    lefts: list[float] = []
    rights: list[float] = []
    tops: list[float] = []
    bottoms: list[float] = []
    for page in all_pages:
        if not page.lines:
            continue
        lefts.append(min(line.bbox[0] for line in page.lines))
        rights.append(max(line.bbox[2] for line in page.lines))
        tops.append(min(line.bbox[1] for line in page.lines))
        bottoms.append(max(line.bbox[3] for line in page.lines))

    def clamp(value: float, low: float, high: float) -> float:
        return max(low, min(high, value))

    if lefts:
        geometry.margin_left_pt = clamp(statistics.median(lefts), 18.0, 0.22 * geometry.width_pt)
        geometry.margin_right_pt = clamp(
            geometry.width_pt - statistics.median(rights), 18.0, 0.22 * geometry.width_pt
        )
        geometry.margin_top_pt = clamp(min(tops), 18.0, 0.18 * geometry.height_pt)
        geometry.margin_bottom_pt = clamp(
            geometry.height_pt - max(bottoms), 18.0, 0.18 * geometry.height_pt
        )
    return geometry


def _apply_unicode(block: Block) -> float:
    """Normalise a block's text in place, returning the Bengali character count."""
    cleaned: list[Span] = []
    for span in block.spans:
        text = clean_inline(span.text)
        if not text:
            continue
        cleaned.append(
            Span(
                text=text,
                bold=span.bold,
                italic=span.italic,
                size=span.size,
                font=span.font,
                underline=span.underline,
            )
        )
    # heal hyphenated line wraps while preserving the original runs
    cleaned = dehyphenate_spans(cleaned)
    block.spans = cleaned
    if block.table:
        block.table = [[clean_inline(cell) for cell in row] for row in block.table]
    return float(sum(1 for char in block.text if "\u0980" <= char <= "\u09ff"))


def run_conversion(
    request: ConversionRequest,
    on_progress: Callable[[ProgressUpdate], None],
    is_cancelled: Callable[[], bool] = lambda: False,
) -> ConversionResult:
    started = time.time()
    options = request.options
    settings = request.settings
    progress = _Progress(on_progress)
    warnings: list[str] = []
    page_results: list[PageResult] = []
    preview_pages: list[PreviewPage] = []
    raw_pages: list[RawPage] = []

    doc = analyzer.open_pdf(request.pdf_path)
    try:
        total = doc.page_count
        selected = options.selected_pages(total)
        if not selected:
            raise ProcessingError("No pages were selected for conversion.")

        progress.start("analyze", f"Analysing {len(selected)} page(s)", 0, len(selected))
        kinds: dict[int, PageKind] = {}
        for position, page_number in enumerate(selected):
            _check_deadline(request.deadline)
            page = doc.load_page(page_number - 1)
            analysis, _ = analyzer.probe_page(page, settings)
            kinds[page_number] = analysis.kind
            # a heartbeat per page: the UI must never sit silently at 0 %
            progress.fraction(
                (position + 1) / len(selected),
                f"Analysing page {position + 1} of {len(selected)}",
                position + 1,
                len(selected),
            )
        progress.finish("analyze")
        progress.start("extract", f"Extracting text from {len(selected)} page(s)", 0, len(selected))

        # ---------- pass 1: per page extraction / OCR ---------------------
        available_languages = _engine_languages(request.engine)
        pixel_budget = resolve_max_pixels(settings.max_ocr_pixels)
        doc_median_size: float | None = None
        for index, page_number in enumerate(selected):
            if is_cancelled():
                raise ProcessingError("Conversion cancelled.")
            _check_deadline(request.deadline)
            page = doc.load_page(page_number - 1)
            kind = kinds[page_number]
            page_started = time.time()
            raw = RawPage(index=page_number, width=page.rect.width, height=page.rect.height)
            methods: list[PageMethod] = []
            page_warnings: list[str] = []
            confidence: float | None = None
            engine_name: str | None = None
            languages_used: list[str] = []
            duration_ms = 0

            if kind in {PageKind.DIGITAL, PageKind.MIXED}:
                raw = extract_page(
                    page,
                    extract_images=options.extract_images,
                    detect_tables=options.detect_tables,
                )
                methods.append(PageMethod.DIGITAL)
                if raw.lines:
                    doc_median_size = doc_median_size or structure.median_line_size(raw.lines)
                page_warnings.extend(raw.warnings)
                duration_ms += int((time.time() - page_started) * 1000)

            ocr_needed = kind is PageKind.SCANNED or kind is PageKind.MIXED
            if ocr_needed:
                progress.start(
                    "ocr",
                    f"Recognising text (OCR) — page {index + 1} of {len(selected)}",
                    page_number,
                    len(selected),
                )
                languages = _resolve_page_languages(
                    options, available_languages, request.detected_languages, kind
                )
                digital_boxes = [line.bbox for line in raw.lines]
                ocr_lines, ocr_warnings, ocr_result = _ocr_page(
                    page,
                    page_number,
                    raw,
                    options,
                    request,
                    languages,
                    digital_boxes=digital_boxes if kind is PageKind.MIXED else None,
                    pixel_budget=pixel_budget,
                )
                raw.lines.extend(ocr_lines)
                page_warnings.extend(ocr_warnings)
                if ocr_result is not None and ocr_lines:
                    methods.append(PageMethod.OCR)
                    confidence = ocr_result.confidence
                    engine_name = ocr_result.engine
                    languages_used = ocr_result.languages
                    duration_ms += ocr_result.duration_ms
                if not raw.lines and kind is PageKind.MIXED:
                    page_warnings.append(f"Page {page_number}: the image region produced no text.")

            if not raw.lines and not raw.tables and not raw.images:
                page_warnings.append(f"Page {page_number} contains no extractable content.")

            raw.warnings = page_warnings
            raw_pages.append(raw)
            method = PageMethod.EMPTY
            if PageMethod.DIGITAL in methods and PageMethod.OCR in methods:
                method = PageMethod.MIXED
            elif PageMethod.OCR in methods:
                method = PageMethod.OCR
            elif PageMethod.DIGITAL in methods:
                method = PageMethod.DIGITAL

            page_results.append(
                PageResult(
                    index=page_number,
                    kind=kind,
                    method=method,
                    confidence=round(confidence, 1) if confidence is not None else None,
                    char_count=0,
                    block_count=0,
                    tables=len(raw.tables),
                    images=len(raw.images),
                    engine=engine_name,
                    languages=languages_used,
                    duration_ms=duration_ms,
                    warnings=page_warnings,
                )
            )
            progress.fraction(
                (index + 1) / len(selected),
                f"Processed page {page_number} of {len(selected)}",
                page_number,
                len(selected),
            )
            # long scans: hand freed raster memory back instead of hoarding it
            if (index + 1) % 4 == 0:
                release_memory()

        if doc_median_size is None:
            doc_median_size = _fallback_median(raw_pages)
        if PageMethod.OCR not in {result.method for result in page_results} and not any(
            PageMethod.MIXED is result.method for result in page_results
        ):
            # nothing to OCR: credit the stage so the bar reaches 100%
            progress.skip("ocr")
        progress.finish("extract")

        # ---------- headers / footers -------------------------------------
        if options.preserve_layout and len(raw_pages) > 1:
            structure.split_header_footer(raw_pages)

        # ---------- pass 2: layout ----------------------------------------
        progress.start("layout", "Rebuilding page layout", len(selected), len(selected))
        page_layouts: list[PageLayout] = []
        for position, raw in enumerate(raw_pages):
            if is_cancelled():
                raise ProcessingError("Conversion cancelled.")
            _check_deadline(request.deadline)
            blocks = structure.build_blocks(raw, options, doc_median_size)
            result = page_results[position]
            layout = PageLayout(
                index=raw.index,
                width=raw.width,
                height=raw.height,
                blocks=blocks,
                method=result.method.value,
                confidence=result.confidence,
                warnings=result.warnings,
                tables=sum(1 for block in blocks if block.kind is BlockKind.TABLE),
                images=sum(1 for block in blocks if block.kind is BlockKind.IMAGE),
                engine=result.engine,
                languages=result.languages,
                duration_ms=result.duration_ms,
                header_text=raw.header_text,
                footer_text=raw.footer_text,
                source_lines=len(raw.lines),
            )
            page_layouts.append(layout)
            progress.fraction((position + 1) / len(raw_pages))
        progress.finish("layout")

        # ---------- pass 3: unicode ----------------------------------------
        progress.start("unicode", "Normalising Unicode text", len(selected), len(selected))
        bengali_total = latin_total = char_total = 0
        page_health = []
        for layout_index, layout in enumerate(page_layouts):
            bengali = 0.0
            for block in layout.blocks:
                bengali += _apply_unicode(block)
            text = layout.text
            health = script_health(text)
            page_health.append((layout, health))
            bengali_total += health.bengali_chars
            latin_total += health.latin_chars
            char_total += len(text)
            if health.suspicious_sequences > max(3, 0.01 * max(1, len(text))):
                layout.warnings.append(
                    f"Page {layout.index}: {health.suspicious_sequences} broken combining-mark "
                    "sequences detected — check the preview."
                )
            if health.legacy_indicators:
                layout.warnings.append(
                    f"Page {layout.index}: text looks like legacy ANSI/Bijoy encoding; "
                    "Bengali output may be unreadable."
                )
            progress.fraction((layout_index + 1) / max(1, len(page_layouts)))
        progress.finish("unicode")

        if char_total < 5 and not any(block.kind is BlockKind.IMAGE for layout in page_layouts for block in layout.blocks):
            raise NoTextFoundError(
                "No text was recognised. The scan may be blank, too low resolution, or in an unsupported language.",
                details={"pages": len(page_layouts)},
            )

        # ---------- pass 4: docx ------------------------------------------
        progress.start("docx", "Writing the Word document", len(selected), len(selected))
        geometry = _estimate_geometry(
            [
                (doc.load_page(number - 1).rect.width, doc.load_page(number - 1).rect.height)
                for number in selected[:3]
            ],
            raw_pages,
        )
        use_sizes = all(kinds[number] is not PageKind.SCANNED for number in selected)
        docx_stats = build_docx(
            page_layouts,
            options,
            geometry,
            request.output_path,
            title=Path(request.file_name).stem or "Converted document",
            use_sizes=use_sizes,
        )
        warnings.extend(docx_stats.warnings)
        progress.fraction(0.8)
        progress.finish("docx")
        progress.complete()

        # ---------- results ------------------------------------------------
        for position, (layout, health) in enumerate(page_health):
            result = page_results[position]
            result.char_count = len(layout.text)
            result.block_count = len(layout.blocks)
            result.tables = layout.tables
            result.images = layout.images
            result.warnings = layout.warnings
            if result.confidence is not None and result.confidence < settings.low_confidence_threshold:
                result.warnings.append(
                    f"Page {layout.index}: average OCR confidence is {result.confidence:.0f}% — review the preview."
                )

            preview_text = layout.text
            truncated = len(preview_text) > settings.max_preview_chars_per_page
            if truncated:
                preview_text = preview_text[: settings.max_preview_chars_per_page]
            low_words: list[PreviewWord] = []
            if result.confidence is not None:
                for raw in raw_pages:
                    if raw.index != layout.index:
                        continue
                    for line in raw.lines:
                        if line.confidence is None or line.confidence >= settings.low_confidence_threshold:
                            continue
                        for word_text, _bbox, word_conf in line.words:
                            if word_conf < settings.low_confidence_threshold and word_text.strip():
                                low_words.append(
                                    PreviewWord(text=word_text.strip(), confidence=round(word_conf, 1))
                                )
                                if len(low_words) >= 40:
                                    break
                        if len(low_words) >= 40:
                            break
            preview_pages.append(
                PreviewPage(
                    index=layout.index,
                    method=PageMethod(layout.method),
                    confidence=layout.confidence,
                    text=preview_text,
                    truncated=truncated,
                    low_confidence_words=low_words,
                    unicode={
                        "bengali_ratio": round(health.bengali_ratio, 4),
                        "latin_ratio": round(health.latin_ratio, 4),
                        "suspicious_sequences": health.suspicious_sequences,
                        "legacy_indicators": health.legacy_indicators,
                    },  # type: ignore[arg-type]
                )
            )

        docx_size = request.output_path.stat().st_size if request.output_path.exists() else 0
        confidences = [result.confidence for result in page_results if result.confidence is not None]
        elapsed_ms = int((time.time() - started) * 1000)
        summary = JobSummary(
            docx_size_bytes=docx_size,
            pages_processed=len(page_layouts),
            digital_pages=sum(1 for result in page_results if result.method is PageMethod.DIGITAL),
            ocr_pages=sum(1 for result in page_results if result.method in {PageMethod.OCR, PageMethod.MIXED}),
            characters=char_total,
            bengali_characters=bengali_total,
            latin_characters=latin_total,
            avg_confidence=round(sum(confidences) / len(confidences), 1) if confidences else None,
            low_confidence_pages=[
                result.index
                for result in page_results
                if result.confidence is not None and result.confidence < settings.low_confidence_threshold
            ],
            elapsed_ms=elapsed_ms,
            fonts={"bengali": options.bengali_font, "latin": options.latin_font},
            warnings=warnings,
        )

        try:
            request.preview_path.write_text(
                json.dumps(
                    {
                        "job_id": request.job_id,
                        "pages": [page.model_dump(mode="json") for page in preview_pages],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except OSError:  # pragma: no cover - disk full
            logger.warning("could not write preview file", exc_info=True)

        return ConversionResult(
            pages=page_results,
            summary=summary,
            geometry=geometry,
            docx_stats=docx_stats,
            warnings=warnings,
            preview=preview_pages,
        )
    finally:
        doc.close()


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _engine_languages(engine: OcrEngine) -> dict[str, bool]:
    status = engine.probe()
    return {code: bool(status.languages.get(code)) for code in ("ben", "eng")}


def _resolve_page_languages(
    options: ConversionOptions,
    available: dict[str, bool],
    detected: list[str],
    kind: PageKind,
) -> list[str]:
    from app.pipeline.ocr.registry import resolve_languages

    return resolve_languages(
        options.languages,
        available,
        detected,
        page_is_digital=kind is PageKind.DIGITAL,
    )


def _fallback_median(raw_pages: list[RawPage]) -> float:
    heights: list[float] = []
    for page in raw_pages:
        for line in page.lines:
            heights.append(line.size)
    return statistics.median(heights) if heights else 11.0


SIDEWAYS_CONFIDENCE_ACCEPT = 60.0
SIDEWAYS_CONFIDENCE_MARGIN = 10.0  # rotation must clearly beat the original pass


def _recognize_with_orientation(
    image_path: Path,
    request: ConversionRequest,
    options: ConversionOptions,
    languages: list[str],
    whole_page: bool,
) -> tuple[OcrPage, int]:
    """OCR the image, correcting a 90°/270° scan when detected.

    A sideways page is retried in the opposite quarter turn when the first attempt
    is unconvincing (that also resolves the 90 vs 270 ambiguity), so portrait
    photographs are never OCR'd twice.
    """
    import cv2

    result = request.engine.recognize(
        image_path,
        languages,
        psm=options.ocr_psm,
        timeout=request.settings.ocr_timeout_seconds,
    )
    if not whole_page or not options.deskew:
        return result, 0

    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None or not preprocess.is_sideways(gray):
        return result, 0

    best_result: OcrPage | None = None
    best_quarters = 0
    for quarters in (1, 3):
        rotated = preprocess.rotate_quarters(gray, quarters)
        rotated_path = image_path.with_name(f"{image_path.stem}-rot{quarters}.png")
        cv2.imwrite(str(rotated_path), rotated)
        try:
            candidate = request.engine.recognize(
                rotated_path,
                languages,
                psm=options.ocr_psm,
                timeout=request.settings.ocr_timeout_seconds,
            )
        finally:
            with contextlib.suppress(OSError):
                rotated_path.unlink(missing_ok=True)
        if best_result is None or candidate.confidence > best_result.confidence:
            best_result, best_quarters = candidate, quarters
        if best_result.confidence >= SIDEWAYS_CONFIDENCE_ACCEPT:
            break
    if best_result is None or best_result.confidence < result.confidence + SIDEWAYS_CONFIDENCE_MARGIN:
        return result, 0
    return best_result, best_quarters


def _ocr_page(
    page: pymupdf.Page,
    page_number: int,
    raw: RawPage,
    options: ConversionOptions,
    request: ConversionRequest,
    languages: list[str],
    digital_boxes: list[tuple[float, float, float, float]] | None = None,
    pixel_budget: int | None = None,
) -> tuple[list[LineInfo], list[str], OcrPage | None]:
    """Render → preprocess → OCR one page (or its raster regions) in page space."""
    warnings: list[str] = []
    dpi = options.dpi
    MIN_REGION_CONFIDENCE = 55.0

    if digital_boxes is not None:
        # mixed page: OCR only the raster regions that are big enough to hold text
        page_area = max(1.0, page.rect.width * page.rect.height)
        regions: list[tuple[float, float, float, float] | None] = [
            image.bbox
            for image in raw.images
            if (image.bbox[2] - image.bbox[0]) * (image.bbox[3] - image.bbox[1]) >= 0.06 * page_area
        ]
        if not regions:
            if raw.images:
                warnings.append(
                    f"Page {page_number}: no image region was large enough to OCR."
                )
            return [], warnings, None
    else:
        regions = [None]

    collected: list[LineInfo] = []
    kept_confidences: list[float] = []
    engine_name: str | None = None
    languages_used: list[str] = list(languages)
    total_ms = 0

    for region_index, region in enumerate(regions):
        image_path = request.page_images_dir / f"page-{page_number:04d}-{region_index}.png"
        rendered = render.render_page(
            page.parent,
            page_number,
            dpi,
            image_path,
            clip=pymupdf.Rect(*region) if region else None,
            max_pixels=pixel_budget,
        )
        preprocess.preprocess_image(
            image_path,
            image_path,
            deskew=options.deskew,
            denoise=options.denoise,
            quality=options.ocr_quality.value,
        )

        ocr_result, quarters = _recognize_with_orientation(
            image_path, request, options, languages, region is None
        )
        total_ms += ocr_result.duration_ms
        engine_name = ocr_result.engine or engine_name
        languages_used = list(ocr_result.languages) or languages_used
        if quarters:
            turn = 90 if quarters in (1, 3) else 180
            warnings.append(
                f"Page {page_number}: the scan was sideways — it was rotated "
                f"{turn}° to read correctly before OCR."
            )
        image_size = (rendered.width_px, rendered.height_px)
        with contextlib.suppress(OSError):  # pragma: no cover - bitmap cleanup
            image_path.unlink(missing_ok=True)

        pixel_scale = 1.0 / max(0.1, rendered.dpi / 72.0)
        offset_x = region[0] if region else 0.0
        offset_y = region[1] if region else 0.0
        lines = _scaled_lines(ocr_result, pixel_scale, quarters, image_size)
        for line in lines:
            line.bbox = (
                line.bbox[0] + offset_x,
                line.bbox[1] + offset_y,
                line.bbox[2] + offset_x,
                line.bbox[3] + offset_y,
            )

        # A photograph or logo yields low-confidence gibberish: keep only regions
        # that actually read like text, and tell the user when we skip one.
        if region is not None and (
            ocr_result.confidence < MIN_REGION_CONFIDENCE or not ocr_result.lines
        ):
            warnings.append(
                f"Page {page_number}: an embedded image was not OCR'd "
                f"(confidence {ocr_result.confidence:.0f}% below {MIN_REGION_CONFIDENCE:.0f}%)."
            )
            continue

        if digital_boxes:
            lines = [line for line in lines if not _overlaps(line, digital_boxes)]
        if not lines:
            continue
        collected.extend(lines)
        kept_confidences.append(ocr_result.confidence)

    if not collected:
        if not warnings:
            warnings.append(f"Page {page_number}: OCR returned no text.")
        return [], warnings, None

    combined = OcrPage(
        lines=[],
        confidence=sum(kept_confidences) / len(kept_confidences) if kept_confidences else 0.0,
        engine=engine_name or "ocr",
        languages=languages_used,
        duration_ms=total_ms,
    )
    return collected, warnings, combined
