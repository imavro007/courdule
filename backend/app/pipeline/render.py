"""Rasterisation of PDF pages / regions (PyMuPDF → PNG)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pymupdf

logger = logging.getLogger(__name__)

MAX_PIXELS = 40_000_000  # ~40 MP hard ceiling: protects RAM on huge pages


@dataclass(slots=True)
class RenderedImage:
    path: Path
    width_px: int
    height_px: int
    dpi: int


def _zoom(dpi: int) -> float:
    return max(0.1, dpi / 72.0)


def _guard_size(width_pt: float, height_pt: float, dpi: int) -> int:
    """Clamp the DPI so a single page never allocates an absurd bitmap."""
    pixels = (width_pt * _zoom(dpi)) * (height_pt * _zoom(dpi))
    if pixels <= MAX_PIXELS:
        return dpi
    scale = (MAX_PIXELS / pixels) ** 0.5
    return max(120, int(dpi * scale))


def render_page(
    doc: pymupdf.Document,
    page_number: int,
    dpi: int,
    out_path: Path,
    clip: pymupdf.Rect | None = None,
) -> RenderedImage:
    """Render page ``page_number`` (1-based) or a ``clip`` region of it."""
    page = doc.load_page(page_number - 1)
    rect = page.rect
    effective_dpi = _guard_size(rect.width, rect.height, dpi)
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
