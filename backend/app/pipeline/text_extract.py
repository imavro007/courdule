"""Digital text-layer extraction (PyMuPDF dict) → lines, tables, images."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pymupdf

from app.pipeline.model import LineInfo, Span
from app.pipeline.unicode_utils import detect_legacy_ansi_fonts

logger = logging.getLogger(__name__)

BOLD_HINTS = ("bold", "black", "heavy", "semibold", "demi", "extrabold")
ITALIC_HINTS = ("italic", "oblique")
# PyMuPDF span flag bits
FLAG_ITALIC = 1 << 1
FLAG_BOLD = 1 << 4


@dataclass(slots=True)
class TableData:
    bbox: tuple[float, float, float, float]
    rows: list[list[str]] = field(default_factory=list)
    header_row: bool = True


@dataclass(slots=True)
class ImageBlock:
    bbox: tuple[float, float, float, float]
    data: bytes | None = None
    ext: str = "png"
    width_px: int = 0
    height_px: int = 0


@dataclass(slots=True)
class RawPage:
    index: int
    width: float
    height: float
    lines: list[LineInfo] = field(default_factory=list)
    tables: list[TableData] = field(default_factory=list)
    images: list[ImageBlock] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    legacy_fonts: list[str] = field(default_factory=list)
    header_text: str | None = None
    footer_text: str | None = None

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


def _span_bold(font: str, flags: int) -> bool:
    if flags & FLAG_BOLD:
        return True
    lowered = font.lower()
    return any(hint in lowered for hint in BOLD_HINTS)


def _span_italic(font: str, flags: int) -> bool:
    if flags & FLAG_ITALIC:
        return True
    return any(hint in font.lower() for hint in ITALIC_HINTS)


def extract_tables(page: pymupdf.Page) -> list[TableData]:
    """Extract ruled/gridded tables. Conservative: 2x2 minimum, non-empty cells."""
    tables: list[TableData] = []
    try:
        finder = page.find_tables()
    except Exception as exc:  # pragma: no cover - malformed structures
        logger.debug("table detection failed on page %s: %s", page.number + 1, exc)
        return tables

    for table in finder.tables:
        try:
            raw_rows = table.extract()
        except Exception:  # pragma: no cover
            continue
        rows = [
            [(cell or "").strip().replace("\n", " ") for cell in row]
            for row in raw_rows
            if row and any((cell or "").strip() for cell in row)
        ]
        if len(rows) < 2:
            continue
        column_count = max(len(row) for row in rows)
        if column_count < 2:
            continue
        if sum(1 for row in rows for cell in row if cell) < 4:
            continue
        # pad ragged rows so the DOCX table is rectangular
        rows = [row + [""] * (column_count - len(row)) for row in rows]
        # drop columns that ended up entirely empty (a common detector artefact
        # when cell text is narrow relative to the detected grid)
        keep = [
            column
            for column in range(column_count)
            if any(row[column].strip() for row in rows)
        ]
        if len(keep) < 2:
            continue
        rows = [[row[column] for column in keep] for row in rows]
        tables.append(
            TableData(
                bbox=tuple(float(v) for v in table.bbox),  # type: ignore[arg-type]
                rows=rows,
                header_row=True,
            )
        )
    return tables


def _bbox_contains(bbox: tuple[float, float, float, float], x: float, y: float, pad: float = 2.0) -> bool:
    return bbox[0] - pad <= x <= bbox[2] + pad and bbox[1] - pad <= y <= bbox[3] + pad


def extract_page(
    page: pymupdf.Page,
    *,
    extract_images: bool = True,
    detect_tables: bool = True,
) -> RawPage:
    """Extract the text layer of one page with styling information."""
    raw = RawPage(index=page.number + 1, width=page.rect.width, height=page.rect.height)
    raw.legacy_fonts = detect_legacy_ansi_fonts([font[3] for font in page.get_fonts(full=True)])

    tables = extract_tables(page) if detect_tables else []
    raw.tables = tables

    try:
        page_dict = page.get_text("dict", sort=False)
    except Exception as exc:  # pragma: no cover - broken content streams
        raw.warnings.append(f"Text layer could not be read on page {raw.index}: {exc}")
        return raw

    for block in page_dict.get("blocks", []):
        block_type = block.get("type", 0)
        if block_type == 1:  # image block
            if not extract_images:
                continue
            bbox = tuple(float(v) for v in block.get("bbox", (0, 0, 0, 0)))
            width_pt = max(0.0, bbox[2] - bbox[0])
            height_pt = max(0.0, bbox[3] - bbox[1])
            if width_pt < 24 or height_pt < 24:  # decorative rule / bullet glyph
                continue
            data = block.get("image")
            raw.images.append(
                ImageBlock(
                    bbox=bbox,  # type: ignore[arg-type]
                    data=data if isinstance(data, (bytes, bytearray)) else None,
                    ext=str(block.get("ext") or "png"),
                    width_px=int(block.get("width") or 0),
                    height_px=int(block.get("height") or 0),
                )
            )
            continue

        for line in block.get("lines", []):
            spans: list[Span] = []
            sizes: list[float] = []
            bold_flags: list[bool] = []
            italic_flags: list[bool] = []
            text_parts: list[str] = []
            for span in line.get("spans", []):
                text = span.get("text", "")
                if text == "":
                    continue
                font = str(span.get("font", ""))
                flags = int(span.get("flags", 0))
                size = float(span.get("size", 0.0)) or 11.0
                bold = _span_bold(font, flags)
                italic = _span_italic(font, flags)
                spans.append(Span(text=text, bold=bold, italic=italic, size=size, font=font))
                text_parts.append(text)
                if text.strip():
                    sizes.append(size)
                    bold_flags.append(bold)
                    italic_flags.append(italic)
            text = "".join(text_parts).strip()
            if not text:
                continue
            bbox = tuple(float(v) for v in line.get("bbox", (0, 0, 0, 0)))
            # drop lines that belong to a detected table (cells are already extracted)
            center_x = (bbox[0] + bbox[2]) / 2
            center_y = (bbox[1] + bbox[3]) / 2
            if any(_bbox_contains(table.bbox, center_x, center_y) for table in tables):
                continue
            dominant_size = max(sizes) if sizes else 11.0
            raw.lines.append(
                LineInfo(
                    text=text,
                    bbox=bbox,  # type: ignore[arg-type]
                    spans=spans,
                    size=dominant_size,
                    bold=sum(bold_flags) > len(bold_flags) / 2 if bold_flags else False,
                    italic=sum(italic_flags) > len(italic_flags) / 2 if italic_flags else False,
                )
            )

    if raw.legacy_fonts:
        raw.warnings.append(
            "legacy ANSI font detected: " + ", ".join(raw.legacy_fonts)
        )
    return raw
