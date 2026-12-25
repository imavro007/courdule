"""Rasterisation of PDF pages / regions (PyMuPDF → PNG)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pymupdf

logger = logging.getLogger(__name__)

MAX_PIXELS = 40_000_000  # ~40 MP hard ceiling: protects RAM on huge pages
# The *practical* budget comes from the container size (see app.core.resources):
# a 512 MB instance cannot afford a 300 DPI A3 bitmap plus a Tesseract model.


@dataclass(slots=True)
class RenderedImage:
    path: Path
    width_px: int
    height_px: int
    dpi: int


def _zoom(dpi: int) -> float:
    return max(0.1, dpi / 72.0)


def _guard_size(
    width_pt: float, height_pt: float, dpi: int, max_pixels: int | None = None
) -> int:
    """Clamp the DPI so a single page never allocates more than ``max_pixels``."""
    budget = max_pixels if max_pixels and max_pixels > 0 else MAX_PIXELS
    budget = min(budget, MAX_PIXELS)
    pixels = (width_pt * _zoom(dpi)) * (height_pt * _zoom(dpi))
    if pixels <= budget:
        return dpi
    scale = (budget / pixels) ** 0.5
    return max(120, int(dpi * scale))


def render_page(
    doc: pymupdf.Document,
    page_number: int,
    dpi: int,
    out_path: Path,
    clip: pymupdf.Rect | None = None,
    max_pixels: int | None = None,
) -> RenderedImage:
    """Render page ``page_number`` (1-based) or a ``clip`` region of it."""
    page = doc.load_page(page_number - 1)
    # budget the region that is actually rasterised (a clip is smaller than the page)
    region = clip if clip is not None else page.rect
    effective_dpi = _guard_size(region.width, region.height, dpi, max_pixels)
    matrix = pymupdf.Matrix(_zoom(effective_dpi), _zoom(effective_dpi))
    pixmap = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY, clip=clip, alpha=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(str(out_path))
    return RenderedImage(path=out_path, width_px=pixmap.width, height_px=pixmap.height, dpi=effective_dpi)


def render_thumbnail(
    doc: pymupdf.Document,
    page_number: int,
    width_px: int,
    out_path: Path,
) -> RenderedImage:
    """Small colour preview used by the UI (cached by the caller)."""
    page = doc.load_page(page_number - 1)
    zoom = max(0.1, width_px / max(1.0, page.rect.width))
    matrix = pymupdf.Matrix(zoom, zoom)
    pixmap = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB, alpha=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(str(out_path))
    return RenderedImage(path=out_path, width_px=pixmap.width, height_px=pixmap.height, dpi=int(zoom * 72))


def render_region_clip(page: pymupdf.Page, bbox: tuple[float, float, float, float], dpi: int, out_path: Path) -> RenderedImage:
    """Render an image block region so embedded bitmaps can be OCR'd."""
    clip = pymupdf.Rect(*bbox) & page.rect
    return render_page(page.parent, page.number + 1, dpi, out_path, clip=clip)
