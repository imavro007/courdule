"""Per-page PDF analysis: is the page digital, scanned, mixed or empty?"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pymupdf

from app.config import Settings
from app.core.errors import EncryptedPdfError, InvalidPdfError, TooManyPagesError
from app.models.schemas import (
    DocumentAnalysis,
    DocumentSummary,
    PageAnalysis,
    PageKind,
)
from app.pipeline.unicode_utils import detect_legacy_ansi_fonts

logger = logging.getLogger(__name__)

STANDARD_PAGE_SIZES = {
    "A4": (595.28, 841.89),
    "A5": (419.53, 595.28),
    "Letter": (612.0, 792.0),
    "Legal": (612.0, 1008.0),
    "A3": (841.89, 1190.55),
}


@dataclass(slots=True)
class OpenPdf:
    doc: pymupdf.Document
    page_count: int


def open_pdf(path, password: str | None = None) -> pymupdf.Document:
    try:
        doc = pymupdf.open(str(path), filetype="pdf")
    except Exception as exc:  # pragma: no cover - corrupt file
        raise InvalidPdfError("The PDF could not be opened — it may be corrupt.") from exc
    if doc.needs_pass:
        doc.close()
        raise EncryptedPdfError(
            "This PDF is password protected. Remove the protection and try again."
        )
    if doc.page_count == 0:
        doc.close()
        raise InvalidPdfError("The PDF has no pages.")
    return doc


def _image_coverage(page: pymupdf.Page) -> float:
    page_area = abs(page.rect.width * page.rect.height) or 1.0
    covered = 0.0
    try:
        for info in page.get_image_info():
            bbox = pymupdf.Rect(info.get("bbox", (0, 0, 0, 0))) & page.rect
            covered += max(0.0, bbox.width) * max(0.0, bbox.height)
    except Exception:  # pragma: no cover - malformed image dict
        return 0.0
    return min(1.0, covered / page_area)


def _has_tables(page: pymupdf.Page) -> bool:
    try:
        finder = page.find_tables()
        return bool(finder.tables)
    except Exception:  # pragma: no cover - old/broken PDF structures
        return False


def probe_page(page: pymupdf.Page, settings: Settings) -> tuple[PageAnalysis, list[str]]:
    warnings: list[str] = []
    text = page.get_text("text") or ""
    chars = len(text.strip())
    coverage = _image_coverage(page)
    image_count = len(page.get_images(full=True))
    legacy = detect_legacy_ansi_fonts([font[3] for font in page.get_fonts(full=True)])

    kind: PageKind
    if chars >= settings.min_digital_chars:
        # text + a real raster inset (>= 6 % of the page) is a *mixed* page: the
        # inset may hold scanned text that only OCR can recover
        kind = PageKind.MIXED if coverage >= 0.06 else PageKind.DIGITAL
    elif (image_count and coverage >= 0.05) or image_count:
        kind = PageKind.SCANNED
    elif chars:
        kind = PageKind.DIGITAL if chars >= 8 else PageKind.EMPTY
    else:
        kind = PageKind.EMPTY

    if legacy:
        warnings.append(
            f"Page {page.number + 1} uses a legacy ANSI font ({', '.join(legacy)}) — "
            "its Bengali text is probably not Unicode."
        )
    if page.rotation:
        warnings.append(f"Page {page.number + 1} is rotated by {page.rotation}°.")

    analysis = PageAnalysis(
        index=page.number + 1,
        kind=kind,
        text_chars=chars,
        image_coverage=round(coverage, 4),
        rotation=int(page.rotation or 0),
        width_pt=round(page.rect.width, 2),
        height_pt=round(page.rect.height, 2),
        # PyMuPDF's table finder costs ~165 MB resident the first time it runs, so
        # only ask pages that actually have a text layer (a scan has none).
        has_tables=(
            _has_tables(page) if kind in {PageKind.DIGITAL, PageKind.MIXED} else False
        ),
        legacy_fonts=legacy,
    )
    return analysis, warnings


def _page_size_label(width: float, height: float) -> str:
    for label, (w, h) in STANDARD_PAGE_SIZES.items():
        if abs(width - w) < 6 and abs(height - h) < 6:
            return label
        if abs(width - h) < 6 and abs(height - w) < 6:
            return f"{label} (landscape)"
    return "custom"


def detect_languages(pages: list[PageAnalysis], doc: pymupdf.Document, sample_pages: int = 5) -> list[str]:
    """Detect the scripts present in the digital text layer."""
    bengali = latin = 0
    for page in doc:
        if len(page.get_text("text")) < 20:
            continue
        text = page.get_text("text")
        bengali += sum(1 for char in text if "\u0980" <= char <= "\u09ff")
        latin += sum(1 for char in text if char.isascii() and char.isalpha())
        sample_pages -= 1
        if sample_pages <= 0:
            break
    detected: list[str] = []
    if bengali > 20:
        detected.append("ben")
    if latin > 20:
        detected.append("eng")
    return detected


def analyze_document(
    path,
    document_id: str,
    file_name: str,
    size_bytes: int,
    settings: Settings,
) -> DocumentAnalysis:
    doc = open_pdf(path)
    try:
        if doc.page_count > settings.max_pages:
            raise TooManyPagesError(
                f"This PDF has {doc.page_count} pages; the limit is {settings.max_pages}.",
                details={"page_count": doc.page_count, "max_pages": settings.max_pages},
            )
        pages: list[PageAnalysis] = []
        warnings: list[str] = []
        for page in doc:
            analysis, page_warnings = probe_page(page, settings)
            pages.append(analysis)
            warnings.extend(page_warnings)

        summary = DocumentSummary()
        for page in pages:
            if page.kind is PageKind.DIGITAL:
                summary.digital_pages += 1
            elif page.kind is PageKind.SCANNED:
                summary.scanned_pages += 1
            elif page.kind is PageKind.MIXED:
                summary.mixed_pages += 1
            else:
                summary.empty_pages += 1

        first = doc[0].rect
        detected = detect_languages(pages, doc)
        if summary.scanned_pages or summary.mixed_pages:
            warnings.append(
                f"{summary.scanned_pages + summary.mixed_pages} page(s) need OCR — "
                "results depend on scan quality. Review the preview before using the DOCX."
            )
        if not detected and summary.scanned_pages:
            warnings.append(
                "No text layer was detected; OCR will run with Bengali + English "
                "language models so mixed documents are not reduced to one script."
            )

        return DocumentAnalysis(
            document_id=document_id,
            file_name=file_name,
            size_bytes=size_bytes,
            page_count=doc.page_count,
            page_size={
                "width_pt": round(first.width, 2),
                "height_pt": round(first.height, 2),
                "label": _page_size_label(first.width, first.height),
            },
            detected_languages=detected,
            pages=pages,
            summary=summary,
            warnings=warnings,
        )
    finally:
        doc.close()
