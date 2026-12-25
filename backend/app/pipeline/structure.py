"""Layout reconstruction: columns → reading order → headings, lists, paragraphs.

The same code path serves digital pages (Pt coordinates, real font sizes) and OCR
pages (pixel coordinates, estimated sizes), which is why font sizes are always
compared *relative to the page/document median* rather than in absolute points.
"""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass

from app.models.schemas import ConversionOptions
from app.pipeline.model import Alignment, Block, BlockKind, LineInfo, Span
from app.pipeline.text_extract import RawPage

# bullet glyphs, latin/arabic/bengali numbering, roman numerals
LIST_MARKER_RE = re.compile(
    r"^\s*(?P<marker>"
    r"[•▪◦‣·●○►▸\-\*\u2013\u2014]"
    r"|\(?(?:\d{1,3}|[\u09e6-\u09ef]{1,3})[.)।]"
    r"|\(?[a-zA-Z\u0995-\u0998][.)]"
    r"|\(?[ivxIVX]{1,5}[.)]"
    r")\s+"
)
NUMBERED_HEADING_RE = re.compile(r"^\s*(?:\d{1,2}(\.\d{1,2}){0,3}[.)]?\s+\S)")
SENTENCE_END_RE = re.compile(r"[.!?।॥:;]\s*$")

MIN_PARAGRAPH_LINES = 1
JUSTIFY_MIN_LINES = 3


@dataclass(slots=True)
class ColumnBand:
    index: int
    left: float
    right: float

    def contains(self, x: float) -> bool:
        return self.left <= x <= self.right


def median_line_size(lines: list[LineInfo], fallback: float = 11.0) -> float:
    sizes = [line.size for line in lines if line.size > 0]
    if not sizes:
        return fallback
    return float(statistics.median(sizes))


def detect_bands(lines: list[LineInfo], page_width: float) -> list[ColumnBand]:
    """Detect 1 or 2 text columns from the horizontal distribution of line centres."""
    single = [ColumnBand(0, 0.0, page_width)]
    if len(lines) < 8 or page_width <= 0:
        return single

    centers = sorted(line.center_x for line in lines)
    gaps = [(centers[i + 1] - centers[i], i) for i in range(len(centers) - 1)]
    if not gaps:
        return single
    gap, split_index = max(gaps)
    if gap < 0.10 * page_width:
        return single

    boundary = (centers[split_index] + centers[split_index + 1]) / 2
    left = [line for line in lines if line.center_x <= boundary]
    right = [line for line in lines if line.center_x > boundary]
    if len(left) < 2 or len(right) < 2:
        return single

    # True columns overlap vertically; a heading above body text does not.
    overlaps = 0
    for left_line in left:
        for right_line in right:
            if min(left_line.bbox[3], right_line.bbox[3]) - max(left_line.bbox[1], right_line.bbox[1]) > 0:
                overlaps += 1
                break
    if overlaps < 2:
        return single

    return [ColumnBand(0, 0.0, boundary), ColumnBand(1, boundary, page_width)]


def assign_band(line: LineInfo, bands: list[ColumnBand]) -> int:
    for band in bands:
        if band.contains(line.center_x):
            return band.index
    return bands[-1].index


def order_lines(lines: list[LineInfo], bands: list[ColumnBand]) -> list[LineInfo]:
    def sort_key(line: LineInfo):
        band = assign_band(line, bands)
        return (band, round(line.bbox[1], 1), line.bbox[0])

    return sorted(lines, key=sort_key)


def _horizontal_overlap(a: LineInfo, b: LineInfo) -> float:
    left = max(a.bbox[0], b.bbox[0])
    right = min(a.bbox[2], b.bbox[2])
    if right <= left:
        return 0.0
    return (right - left) / max(1.0, min(a.width, b.width))


def list_marker(text: str) -> str | None:
    match = LIST_MARKER_RE.match(text)
    if not match:
        return None
    marker = match.group("marker")
    # a lone "-" or "*" in prose is much more common than a list; require content
    if marker in {"-", "*", "\u2013", "\u2014"} and len(text.strip()) < len(marker) + 2:
        return None
    return marker


def is_heading_candidate(line: LineInfo, median_size: float) -> bool:
    if not line.text.strip():
        return False
    ratio = line.size / max(0.1, median_size)
    text = line.text.strip()
    if len(text) > 160:
        return False
    if ratio >= 1.18:
        return True
    if line.bold and ratio >= 0.98 and len(text) <= 90 and not SENTENCE_END_RE.search(text):
        return True
    return bool(NUMBERED_HEADING_RE.match(text) and len(text) <= 90 and ratio >= 0.95)


def heading_level(line: LineInfo, median_size: float) -> int:
    ratio = line.size / max(0.1, median_size)
    if ratio >= 1.55:
        return 1
    if ratio >= 1.25:
        return 2
    if ratio >= 1.05 or line.bold:
        return 3
    return 3


def _paragraph_break(previous: LineInfo, current: LineInfo, median_size: float) -> bool:
    gap = current.bbox[1] - previous.bbox[3]
    limit = max(1.8, 0.42 * max(previous.size, median_size))
    if gap > limit:
        return True
    if _horizontal_overlap(previous, current) < 0.30:
        return True
    if is_heading_candidate(previous, median_size) or is_heading_candidate(current, median_size):
        return True
    if list_marker(current.text):
        return True
    indent_shift = current.bbox[0] - previous.bbox[0]
    if abs(indent_shift) > 1.6 * median_size and not previous.text.rstrip().endswith((",", "-")):
        return True
    # a short previous line that ends a sentence usually ends the paragraph
    short_previous = previous.width < 1.44 * max(1.0, current.bbox[2] - current.bbox[0])
    return bool(
        SENTENCE_END_RE.search(previous.text.strip()) and short_previous and gap > limit * 0.55
    )


def _detect_alignment(
    lines: list[LineInfo],
    band: ColumnBand,
    page_width: float,
) -> Alignment:
    if not lines:
        return Alignment.LEFT
    band_width = max(1.0, band.right - band.left)
    lefts = [line.bbox[0] for line in lines]
    rights = [line.bbox[2] for line in lines]

    if len(lines) == 1:
        width = rights[0] - lefts[0]
        if width < 0.72 * band_width:
            left_gap = lefts[0] - band.left
            right_gap = band.right - rights[0]
            if left_gap > 0.08 * band_width and abs(left_gap - right_gap) < 0.14 * band_width:
                return Alignment.CENTER
            if right_gap < 0.05 * band_width and left_gap > 0.12 * band_width:
                return Alignment.RIGHT
        return Alignment.LEFT

    left_spread = max(lefts) - min(lefts)
    right_spread = max(rights) - min(rights)
    centers = [(left + right) / 2 for left, right in zip(lefts, rights, strict=True)]
    band_center = (band.left + band.right) / 2
    near_center = all(abs(center - band_center) < 0.05 * band_width for center in centers)

    if near_center and width_gap(lefts, rights, band_width):
        return Alignment.CENTER
    short_last_line = len(lines) > 1 and (rights[-1] - lefts[-1]) < 0.92 * band_width
    if (
        left_spread < 0.02 * band_width
        and right_spread < 0.03 * band_width
        and len(lines) >= JUSTIFY_MIN_LINES
        and short_last_line
    ):
        return Alignment.JUSTIFY
    if right_spread < 0.03 * band_width and left_spread > 0.06 * band_width:
        return Alignment.RIGHT
    return Alignment.LEFT


def width_gap(lefts: list[float], rights: list[float], band_width: float) -> bool:
    widths = [right - left for left, right in zip(lefts, rights, strict=True)]
    return max(widths) < 0.85 * band_width


def _spans_for_text(text: str, size: float, bold: bool, italic: bool) -> list[Span]:
    return [Span(text=text, size=size, bold=bold, italic=italic)]


def _merge_line_spans(lines: list[LineInfo]) -> list[Span]:
    """Concatenate the spans of several lines, inserting a space between them."""
    spans: list[Span] = []
    for index, line in enumerate(lines):
        if index:
            spans.append(Span(text=" ", size=line.size, bold=False, italic=False))
        if line.spans:
            for span in line.spans:
                spans.append(
                    Span(
                        text=span.text,
                        bold=span.bold,
                        italic=span.italic,
                        size=span.size or line.size,
                        font=span.font,
                        underline=span.underline,
                    )
                )
        else:
            spans.extend(_spans_for_text(line.text, line.size, line.bold, line.italic))
    return spans


def _strip_marker(text: str) -> tuple[str, str | None]:
    match = LIST_MARKER_RE.match(text)
    if not match:
        return text, None
    return text[match.end():].strip(), match.group("marker")


def _confidence(lines: list[LineInfo]) -> float | None:
    values = [line.confidence for line in lines if line.confidence is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 1)


def build_blocks(
    raw: RawPage,
    options: ConversionOptions,
    document_median_size: float | None = None,
) -> list[Block]:
    """Turn raw lines/tables/images into an ordered block list."""
    page_width = raw.width or 1.0
    median_size = document_median_size or median_line_size(raw.lines) or 11.0

    lines = list(raw.lines)
    if not options.preserve_layout:
        bands = [ColumnBand(0, 0.0, page_width)]
    else:
        bands = detect_bands(lines, page_width)
    lines = order_lines(lines, bands)

    # ---- paragraphs / headings / list items -----------------------------
    paragraphs: list[tuple[list[LineInfo], int]] = []
    current: list[LineInfo] = []
    current_band = -1
    for line in lines:
        band = assign_band(line, bands)
        if not current:
            current = [line]
            current_band = band
            continue
        if band != current_band or _paragraph_break(current[-1], line, median_size):
            paragraphs.append((current, current_band))
            current = [line]
            current_band = band
        else:
            current.append(line)
    if current:
        paragraphs.append((current, current_band))

    text_blocks: list[tuple[Block, float]] = []
    for para_lines, band_index in paragraphs:
        band = bands[band_index]
        first = para_lines[0]
        is_heading = (
            len(para_lines) <= 2
            and is_heading_candidate(first, median_size)
            and not list_marker(first.text)
        )
        text = " ".join(line.text.strip() for line in para_lines).strip()
        bbox = (
            min(line.bbox[0] for line in para_lines),
            min(line.bbox[1] for line in para_lines),
            max(line.bbox[2] for line in para_lines),
            max(line.bbox[3] for line in para_lines),
        )
        if is_heading:
            block = Block(
                kind=BlockKind.HEADING,
                spans=_merge_line_spans(para_lines),
                level=heading_level(first, median_size),
                alignment=Alignment.LEFT if not options.preserve_layout else _detect_alignment(para_lines, band, page_width),
                bbox=bbox,
                confidence=_confidence(para_lines),
            )
        else:
            marker = list_marker(first.text) if options.preserve_layout else None
            if marker:
                stripped_text, marker_text = _strip_marker(text)
                nested = max(0.0, (first.bbox[0] - band.left) / max(1.0, 0.06 * page_width))
                block = Block(
                    kind=BlockKind.LIST_ITEM,
                    spans=_spans_for_text(stripped_text, first.size, first.bold, first.italic),
                    alignment=Alignment.LEFT,
                    bullet=marker_text,
                    ordered=bool(re.match(r"[\d\u09e6-\u09efa-zA-ZivxIVX]", marker_text or "")),
                    level=min(3, int(nested)),
                    bbox=bbox,
                    confidence=_confidence(para_lines),
                )
            else:
                block = Block(
                    kind=BlockKind.PARAGRAPH,
                    spans=_merge_line_spans(para_lines),
                    alignment=Alignment.LEFT if not options.preserve_layout else _detect_alignment(para_lines, band, page_width),
                    bbox=bbox,
                    confidence=_confidence(para_lines),
                )
        if block.text.strip():
            text_blocks.append((block, bbox[1]))

    # ---- tables & images interleaved by vertical position ---------------
    elements: list[tuple[int, float, float, Block]] = []
    for block, top in text_blocks:
        center_x = ((block.bbox or (0, 0, 0, 0))[0] + (block.bbox or (0, 0, 0, 0))[2]) / 2
        elements.append((assign_band_at(center_x, bands), top, 0.0, block))

    for table in raw.tables:
        block = Block(
            kind=BlockKind.TABLE,
            table=table.rows,
            header_row=table.header_row,
            bbox=table.bbox,
        )
        center_x = (table.bbox[0] + table.bbox[2]) / 2
        elements.append((assign_band_at(center_x, bands), table.bbox[1], 1.0, block))

    for image in raw.images:
        if not options.extract_images or not image.data:
            continue
        block = Block(
            kind=BlockKind.IMAGE,
            image_bytes=bytes(image.data),
            image_ext=image.ext if image.ext in {"png", "jpeg", "jpg", "bmp", "tiff"} else "png",
            image_width_px=image.width_px,
            image_height_px=image.height_px,
            bbox=image.bbox,
        )
        center_x = (image.bbox[0] + image.bbox[2]) / 2
        elements.append((assign_band_at(center_x, bands), image.bbox[1], 0.5, block))

    elements.sort(key=lambda item: (item[0], item[1], item[2]))
    return [element[3] for element in elements]


def assign_band_at(x: float, bands: list[ColumnBand]) -> int:
    for band in bands:
        if band.contains(x):
            return band.index
    return bands[-1].index


# --------------------------------------------------------------------------- #
# Header / footer band detection (needs all pages at once)
# --------------------------------------------------------------------------- #
def _normalise_band_text(text: str) -> str:
    return re.sub(r"\d+", "#", text.strip().lower())[:70]


def split_header_footer(pages: list[RawPage]) -> None:
    """Move repeating top/bottom lines out of the body into header/footer text."""
    if len(pages) < 2:
        return
    threshold = max(2, math.ceil(0.55 * len(pages)))

    header_keys: dict[str, int] = {}
    footer_keys: dict[str, int] = {}
    for page in pages:
        for line in page.lines:
            if line.bbox[3] <= 0.09 * page.height:
                key = _normalise_band_text(line.text)
                if key:
                    header_keys[key] = header_keys.get(key, 0) + 1
            elif line.bbox[1] >= 0.91 * page.height:
                key = _normalise_band_text(line.text)
                if key:
                    footer_keys[key] = footer_keys.get(key, 0) + 1

    repeated_headers = {key for key, count in header_keys.items() if count >= threshold}
    repeated_footers = {key for key, count in footer_keys.items() if count >= threshold}
    if not repeated_headers and not repeated_footers:
        return

    for page in pages:
        if len(page.lines) <= 2:  # never gut a page that is only a header/footer
            continue
        kept: list[LineInfo] = []
        header_parts: list[str] = []
        footer_parts: list[str] = []
        for line in page.lines:
            key = _normalise_band_text(line.text)
            if key in repeated_headers and line.bbox[3] <= 0.09 * page.height:
                header_parts.append(line.text.strip())
                continue
            if key in repeated_footers and line.bbox[1] >= 0.91 * page.height:
                footer_parts.append(line.text.strip())
                continue
            kept.append(line)
        if len(kept) >= 1:
            page.lines = kept
        if header_parts:
            page.header_text = " ".join(header_parts)
        if footer_parts:
            page.footer_text = " ".join(footer_parts)
